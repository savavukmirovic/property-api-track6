"""Retrieval and OCR scores, against docs/track6/golden-protocols.md."""

import itertools
import re
import time
from functools import cache

import pytest

from evals.metrics import (
    CerCount,
    first_hit,
    is_hit,
    normalise_ocr_text,
    page_cer,
    score_by_kind,
    score_ranks,
    total,
)


def test_a_hit_is_the_section_or_a_descendant() -> None:
    assert is_hit(["AC 28-301.1"], "AC 28-301.1")
    assert is_hit(["AC 28-301.1"], "AC 28-301.1.9")
    assert not is_hit(["AC 28-301.1"], "AC 28-301")  # a parent is not a hit
    assert not is_hit(["AC 28-301.1"], "AC 28-301.10")  # nor a sibling with a longer number
    assert is_hit(["AC 27-2005", "AC 27-2007"], "AC 27-2007")


def test_first_hit_counts_from_one() -> None:
    ranked = ["AC 27-2017", "AC 28-301", "AC 28-301.1.2", "AC 28-301.1"]
    assert first_hit(["AC 28-301.1"], ranked) == 3
    assert first_hit(["AC 27-2045"], ranked) is None
    assert first_hit(["AC 27-2045"], []) is None


def test_recall_and_mrr() -> None:
    score = score_ranks([1, 3, None, 7, 12])
    assert score.queries == 5
    assert score.recall == {1: 1 / 5, 5: 2 / 5, 10: 3 / 5}
    assert score.mrr == pytest.approx((1 + 1 / 3 + 1 / 7 + 1 / 12) / 5)
    with pytest.raises(ValueError, match="no queries"):
        score_ranks([])


def test_scores_per_kind_and_overall() -> None:
    scores = score_by_kind([("paraphrase", 1), ("number_variant", None), ("paraphrase", 2)])
    assert list(scores) == ["number_variant", "paraphrase", "all"]
    assert scores["paraphrase"].recall[1] == 1 / 2
    assert scores["number_variant"].mrr == 0
    assert scores["all"].queries == 3
    assert scores["all"].mrr == pytest.approx((1 + 1 / 2) / 3)


def test_both_sides_are_normalised_the_same_way() -> None:
    assert normalise_ocr_text("  Deed\u00a0of\n\nTRUST\t") == "deed of trust"
    assert normalise_ocr_text("\uff26\uff2f\uff2f") == "foo"  # full-width letters
    assert page_cer("DEED   of\ntrust", "Deed of Trust").edits == 0


def test_edits_are_characters_with_unit_costs() -> None:
    assert page_cer("abc", "abc").cer == 0
    assert page_cer("abd", "abc").cer == 1 / 3  # a substitution
    assert page_cer("ab", "abc").edits == 1  # a deletion
    assert page_cer("abxc", "abc").edits == 1  # an insertion
    assert page_cer("", "abc").cer == 1


def test_an_unreadable_word_matches_one_word_or_nothing() -> None:
    assert page_cer("the quick fox", "the [?] fox").edits == 0
    assert page_cer("the fox", "the [?] fox").edits == 0  # nothing, and its space is free
    # It cannot take two words: "brown " (6 characters) is inserted.
    assert page_cer("the quick brown fox", "the [?] fox").edits == 6
    counted = page_cer("the quick fox", "the [?] fox")
    assert counted.reference_chars == len("the fox")
    assert counted.unreadable_markers == 1


def test_handwriting_matches_any_span_and_is_counted_as_noise() -> None:
    signed = page_cer("By: J. Smith Title: President", "By: [HW] Title: President")
    assert signed.edits == 0
    assert signed.reference_chars == len("by: title: president")
    assert signed.handwriting_chars == len("j. smith")
    assert signed.cer == 0
    assert signed.cer_with_handwriting_noise == len("j. smith") / len("by: title: president")
    assert signed.handwriting_markers == 1
    blank = page_cer("By: Title: President", "By: [HW] Title: President")
    assert (blank.edits, blank.handwriting_chars) == (0, 0)


def test_a_free_space_is_free_only_when_its_marker_matches_nothing() -> None:
    # The space after "by:" is an ordinary character; the one after [HW] is free.
    assert page_cer("by:title: president", "by: [hw] title: president").edits == 1
    # A marker at the end frees the space before it.
    assert page_cer("x", "x [HW]").edits == 0
    assert page_cer("x y", "x [HW]").handwriting_chars == 1
    # Without a space next to it, a marker frees nothing.
    assert page_cer("xay", "x[?]y").edits == 0
    assert page_cer("xy", "x[?]y").reference_chars == 2


def test_a_page_with_nothing_to_score_is_refused() -> None:
    with pytest.raises(ValueError, match="no characters"):
        page_cer("anything", "[HW]")


def test_pages_are_summed_not_averaged() -> None:
    pages = [page_cer("abd", "abc"), page_cer("abcdefghij", "abcdefghij")]
    summed = total(pages)
    assert (summed.edits, summed.reference_chars, summed.pages) == (1, 13, 2)
    assert summed.cer == 1 / 13  # a mean of the pages' CERs would be 1/6
    with pytest.raises(ValueError, match="no pages"):
        total([])
    assert CerCount(1, 2, 3, 4, 5) + CerCount(1, 1, 1, 1, 1) == CerCount(2, 3, 4, 5, 6, pages=2)


# The protocol again, as a plain recursion: slow, but read straight from the rules.
_MARKERS = ("[?]", "[hw]")


def reference_alignment(ocr: str, transcription: str) -> tuple[int, int]:
    """(edits, OCR characters taken by [HW]) of the best alignment."""
    hypothesis = normalise_ocr_text(ocr)
    tokens = [
        piece
        for part in re.split(r"(\[\?\]|\[hw\])", normalise_ocr_text(transcription))
        for piece in ([part] if part in _MARKERS else list(part))
    ]
    # Each marker frees the space just after it, or else the one just before it.
    tied: dict[int, int] = {}
    for index, token in enumerate(tokens):
        if token not in _MARKERS:
            continue
        if index + 1 < len(tokens) and tokens[index + 1] == " " and index + 1 not in tied:
            tied[index + 1] = index
        elif index > 0 and tokens[index - 1] == " " and index - 1 not in tied:
            tied[index - 1] = index

    def plus(cost: tuple[int, int], rest: tuple[int, int]) -> tuple[int, int]:
        return (cost[0] + rest[0], cost[1] + rest[1])

    @cache
    def best(i: int, j: int) -> tuple[int, int]:
        if i == len(tokens):
            return (len(hypothesis) - j, 0)
        options = []
        if j < len(hypothesis):
            options.append(plus((1, 0), best(i, j + 1)))  # an OCR character inserted
        token = tokens[i]
        if tied.get(i) == i + 1:  # a free space before a marker that matches nothing
            options.append(best(i + 2, j))
        if token in _MARKERS:
            for k in range(j, len(hypothesis) + 1):
                if token == "[?]" and " " in hypothesis[j:k]:
                    break
                noise = k - j if token == "[hw]" else 0
                options.append(plus((0, noise), best(i + 1, k)))
                if k == j and tied.get(i + 1) == i:  # nothing, and the space after is free
                    options.append(best(i + 2, k))
        else:
            options.append(plus((1, 0), best(i + 1, j)))  # deleted
            if j < len(hypothesis):
                options.append(plus((int(token != hypothesis[j]), 0), best(i + 1, j + 1)))
        return min(options)

    return best(0, 0)


def small_texts(pieces: tuple[str, ...], longest: int) -> list[str]:
    texts = {
        normalise_ocr_text("".join(combination))
        for length in range(longest + 1)
        for combination in itertools.product(pieces, repeat=length)
    }
    return sorted(texts)


def test_the_alignment_agrees_with_the_rules_on_every_small_case() -> None:
    transcriptions = [
        text
        for text in small_texts(("a", " ", "[?]", "[HW]"), 4)
        if re.sub(r"\[\?\]|\[hw\]", "", text).strip()
    ]
    ocr_texts = small_texts(("a", "b", " "), 3)
    checked = 0
    for transcription in transcriptions:
        for ocr in ocr_texts:
            counted = page_cer(ocr, transcription)
            expected = reference_alignment(ocr, transcription)
            assert (counted.edits, counted.handwriting_chars) == expected, (ocr, transcription)
            checked += 1
    assert checked > 1000


def test_a_long_page_is_scored_in_seconds() -> None:
    words = [f"word{n % 97}" for n in range(500)]
    transcription = " ".join([*words[:200], "[HW]", *words[200:400], "[?]", *words[400:]])
    ocr = " ".join(words).replace("word1", "w0rd1")
    started = time.perf_counter()
    counted = page_cer(ocr, transcription)
    assert time.perf_counter() - started < 5
    assert counted.reference_chars > 3000
    assert counted.edits == sum(1 for word in words if word.startswith("word1"))
