"""Chunks stay inside their section, name it, fit the token limit, and keep their page.

``WordTokenizer`` counts words, so a limit of 40 "tokens" is easy to see in a test. The
test marked ``models`` loads the pinned tokenizer from DOCLING_ARTIFACTS_PATH.
"""

import os
from pathlib import Path
from typing import Any

import pytest
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer

from agents import local_only
from pipelines.corpus.chunks import MAX_TOKENS, SectionChunker, load_tokenizer, section_document
from pipelines.corpus.manifest import load_manifest
from pipelines.corpus.walker import Piece, Section
from tests.corpus_files import WordTokenizer


def section(
    pieces: list[Piece], *, in_force: bool = True, title: str = "Duties of owner"
) -> Section:
    text = "\n".join(piece.text for piece in pieces)
    pages = sorted({piece.page for piece in pieces})
    breaks = tuple(text.index(next(p.text for p in pieces if p.page == page)) for page in pages[1:])
    return Section(
        key="AC 27-2005",
        title=title,
        text=text,
        page_start=pages[0],
        page_end=pages[-1],
        page_breaks=breaks,
        pieces=tuple(pieces),
        in_force=in_force,
    )


def sentence(number: int, words: int = 12) -> str:
    return f"Paragraph {number}: " + " ".join(f"word{number}x{i}" for i in range(words)) + "."


def test_a_short_section_is_one_chunk_that_names_its_section() -> None:
    found = SectionChunker(WordTokenizer()).chunks(
        section([Piece("\N{SECTION SIGN} 27-2005 Duties of owner.", 7), Piece("a. Repair.", 7)])
    )
    [chunk] = found
    assert (chunk.index, chunk.page) == (0, 7)
    assert chunk.content.startswith("AC 27-2005 Duties of owner\n")
    assert "a. Repair." in chunk.content


def test_a_long_section_is_cut_within_the_limit_and_keeps_its_pages() -> None:
    tokenizer = WordTokenizer(max_tokens=40)
    pieces = [Piece(sentence(n), 7 + n // 4) for n in range(16)]
    found = SectionChunker(tokenizer).chunks(section(pieces))
    assert len(found) > 4
    assert [chunk.index for chunk in found] == list(range(len(found)))
    assert all(tokenizer.count_tokens(chunk.content) <= 40 for chunk in found)
    assert all(chunk.content.startswith("AC 27-2005 Duties of owner") for chunk in found)
    pages = [chunk.page for chunk in found]
    assert pages == sorted(pages)
    assert set(pages) <= {7, 8, 9, 10}
    # Every word of the section is in some chunk.
    words = {word for piece in pieces for word in piece.text.split()}
    assert words <= {word for chunk in found for word in chunk.content.split()}


def test_a_chunk_over_a_page_break_takes_the_page_of_its_first_piece() -> None:
    """A paragraph that runs over a page break is two pieces, and both fit one chunk."""
    found = SectionChunker(WordTokenizer()).chunks(
        section(
            [
                Piece("\N{SECTION SIGN} 27-2005 Duties of owner.", 7),
                Piece("a. The owner shall keep the premises", 7),
                Piece("in good repair.", 8),
            ]
        )
    )
    [chunk] = found
    assert chunk.page == 7
    assert "the premises\nin good repair." in chunk.content


def test_a_piece_longer_than_the_limit_is_split() -> None:
    tokenizer = WordTokenizer(max_tokens=30)
    found = SectionChunker(tokenizer).chunks(section([Piece(sentence(1, words=100), 3)]))
    assert len(found) >= 4
    assert all(tokenizer.count_tokens(chunk.content) <= 30 for chunk in found)
    assert {chunk.page for chunk in found} == {3}


def test_a_section_not_in_force_has_no_chunks() -> None:
    repealed = section([Piece("\N{SECTION SIGN} 27-2018 [Repealed]", 4)], in_force=False)
    assert SectionChunker(WordTokenizer()).chunks(repealed) == []


def test_each_piece_is_a_paragraph_on_its_page() -> None:
    document = section_document(section([Piece("one", 2), Piece("two", 3)]))
    found = [(item.text, [p.page_no for p in item.prov]) for item in document.texts]
    assert found == [("AC 27-2005 Duties of owner", []), ("one", [2]), ("two", [3])]


def test_the_tokenizer_loads_from_its_folder_only(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def from_pretrained(**kwargs: Any) -> WordTokenizer:
        seen.update(kwargs)
        return WordTokenizer()

    monkeypatch.setattr(HuggingFaceTokenizer, "from_pretrained", from_pretrained)
    load_tokenizer(Path("/artifacts/Qwen--Qwen3-Embedding-0.6B"))
    assert seen == {
        "model_name": Path("/artifacts/Qwen--Qwen3-Embedding-0.6B"),
        "max_tokens": MAX_TOKENS,
        "local_files_only": True,
    }


def test_an_empty_tokenizer_folder_fails_without_reaching_out(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises((OSError, ValueError)):
        load_tokenizer(tmp_path)
    assert local_only.MARKER not in capfd.readouterr().err


@pytest.mark.models
def test_the_pinned_tokenizer_keeps_chunks_within_512_tokens() -> None:
    folder = os.environ.get("DOCLING_ARTIFACTS_PATH")
    if not folder:
        pytest.skip("DOCLING_ARTIFACTS_PATH names no artifacts folder")
    tokenizer = load_tokenizer(Path(folder) / load_manifest().artifacts.tokenizer.folder)
    assert tokenizer.get_max_tokens() == MAX_TOKENS
    pieces = [Piece(sentence(n, words=60), 1 + n // 10) for n in range(40)]
    found = SectionChunker(tokenizer).chunks(section(pieces))
    assert len(found) > 1
    assert max(tokenizer.count_tokens(chunk.content) for chunk in found) <= MAX_TOKENS
