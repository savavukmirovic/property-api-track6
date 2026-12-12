"""The retrieval golden set (docs/track6/golden-protocols.md): its form, its guards against
leaking the answer, and the rule that picks its violation texts."""

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agents.sections import canonical_key, find_sections
from evals.golden import (
    ID_FIELDS,
    LEAK_RUN,
    MIN_GROUP,
    MIN_WORDS,
    RETRIEVAL,
    TEXT_FIELDS,
    QueryKind,
    RecordedViolation,
    RetrievalQuery,
    Source,
    ViolationRef,
    dump_line,
    leaks,
    load_retrieval,
    names_number,
    recorded_violations,
    shared_run,
    violation_text_queries,
    without_citation,
)

REPO = Path(__file__).resolve().parents[3]

# Changing the set changes this hash, so a change is always a deliberate, reviewed commit.
RETRIEVAL_SHA256 = "4e4ad09423353e0bd1aad46d9ba90478595d9ba46098768d53858e6cf8067a85"

QUERIES = load_retrieval()
VIOLATIONS = {violation.ref: violation for violation in recorded_violations()}
VIOLATION_TEXTS = [query for query in QUERIES if query.kind is QueryKind.VIOLATION_TEXT]
NUMBER_VARIANTS = [query for query in QUERIES if query.kind is QueryKind.NUMBER_VARIANT]
PARAPHRASES = [query for query in QUERIES if query.kind is QueryKind.PARAPHRASE]


def _source_text(query: RetrievalQuery) -> str:
    assert query.violation is not None
    return VIOLATIONS[query.violation].text


# The set as a whole


def test_the_set_is_pinned() -> None:
    assert hashlib.sha256(RETRIEVAL.read_bytes()).hexdigest() == RETRIEVAL_SHA256


def test_every_line_is_written_as_dump_line_writes_it() -> None:
    assert RETRIEVAL.read_text() == "".join(f"{dump_line(query)}\n" for query in QUERIES)


def test_the_set_holds_at_least_fifty_questions_of_each_kind_in_order() -> None:
    assert len(QUERIES) >= 50
    assert (len(VIOLATION_TEXTS), len(NUMBER_VARIANTS), len(PARAPHRASES)) == (24, 16, 18)
    for prefix, queries in (("vt", VIOLATION_TEXTS), ("nv", NUMBER_VARIANTS), ("pp", PARAPHRASES)):
        assert [query.id for query in queries] == [
            f"{prefix}-{n:02d}" for n in range(1, len(queries) + 1)
        ]
    assert QUERIES == VIOLATION_TEXTS + NUMBER_VARIANTS + PARAPHRASES


def test_the_violation_texts_are_what_the_rule_picks() -> None:
    assert violation_text_queries(VIOLATIONS.values()) == VIOLATION_TEXTS


def test_no_violation_is_the_source_of_two_questions() -> None:
    sources = [query.violation for query in QUERIES if query.violation is not None]
    assert len(sources) == len(set(sources)) == len(VIOLATION_TEXTS) + len(PARAPHRASES)


# Guards on each question


@pytest.mark.parametrize("query", VIOLATION_TEXTS + PARAPHRASES, ids=lambda query: query.id)
def test_a_question_does_not_give_its_answer_away(query: RetrievalQuery) -> None:
    assert find_sections(query.query) == []
    assert not any(names_number(query.query, key) for key in query.expected)


@pytest.mark.parametrize("query", VIOLATION_TEXTS + PARAPHRASES, ids=lambda query: query.id)
def test_the_expected_keys_are_those_the_record_declares(query: RetrievalQuery) -> None:
    assert query.violation is not None
    assert query.expected == VIOLATIONS[query.violation].expected


@pytest.mark.parametrize("query", VIOLATION_TEXTS, ids=lambda query: query.id)
def test_a_violation_text_is_its_record_without_the_citation(query: RetrievalQuery) -> None:
    text = _source_text(query)
    assert len(query.query.split()) >= MIN_WORDS
    if text.startswith(query.query):
        removed = text.removeprefix(query.query)
    else:
        assert text.endswith(query.query)
        removed = text.removesuffix(query.query)
    assert {ref.key for ref in find_sections(removed)} == {ref.key for ref in find_sections(text)}


@pytest.mark.parametrize("query", PARAPHRASES, ids=lambda query: query.id)
def test_a_paraphrase_is_not_a_copy_of_its_violation(query: RetrievalQuery) -> None:
    assert shared_run(query.query, _source_text(query)) < LEAK_RUN


@pytest.mark.parametrize("query", NUMBER_VARIANTS, ids=lambda query: query.id)
def test_a_number_variant_writes_its_key_and_reads_as_nothing_else(query: RetrievalQuery) -> None:
    (key,) = query.expected
    assert names_number(query.query, key)
    assert canonical_key(query.query) in (key, None)


def test_number_variants_hold_the_protocol_forms_and_forms_the_parser_does_not_read() -> None:
    queries = {query.query for query in NUMBER_VARIANTS}
    assert {"28-301.1", "§28-301.1", "AD. CODE SEC. 28-301.1"} <= queries
    read = [query for query in NUMBER_VARIANTS if canonical_key(query.query) is not None]
    assert len(read) >= 5
    assert len(NUMBER_VARIANTS) - len(read) >= 5


def test_the_set_reads_the_fields_the_api_serves() -> None:
    mapper = (REPO / "apps/api/app/fetchers/violations.py").read_text()
    for source in Source:
        assert f'_squeeze(row.get("{TEXT_FIELDS[source]}"))' in mapper
        assert f'parse_text(row.get("{ID_FIELDS[source]}"))' in mapper


# The schema

VALID = {
    "id": "pp-01",
    "kind": "paraphrase",
    "query": "The toilet does not flush.",
    "expected": ["AC 27-2026"],
    "violation": {"bbl": "1010540054", "source": "hpd", "id": "15382847"},
}


def test_a_valid_question_round_trips() -> None:
    query = RetrievalQuery.model_validate(VALID)
    assert RetrievalQuery.model_validate_json(dump_line(query)) == query


@pytest.mark.parametrize(
    "change",
    [
        {"expected": ["BC 1008.1"]},  # out of the corpus
        {"expected": ["AC 27-345"]},  # the 1968 code
        {"expected": []},
        {"expected": ["AC 27-2026", "AC 27-2005"]},  # not sorted
        {"expected": ["AC 27-2026", "AC 27-2026"]},
        {"id": "vt-01"},  # the prefix of another kind
        {"id": "pp-1"},
        {"violation": None},  # a paraphrase names its violation
        {"query": "The toilet  does not flush."},
        {"query": " The toilet does not flush."},
        {"query": ""},
        {"kind": "summary"},
        {"note": "an unknown field"},
        {"violation": {"bbl": "10105400", "source": "hpd", "id": "1"}},
        {"violation": {"bbl": "1010540054", "source": "bis", "id": "1"}},
    ],
)
def test_the_schema_refuses(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RetrievalQuery.model_validate(VALID | change)


@pytest.mark.parametrize(
    "change",
    [
        {"violation": VALID["violation"]},  # a number variant comes from no violation
        {"expected": ["AC 27-2005", "AC 27-2007"]},  # and names one key
    ],
)
def test_a_number_variant_has_one_key_and_no_violation(change: dict[str, object]) -> None:
    variant = {
        "id": "nv-01",
        "kind": "number_variant",
        "query": "27-2026",
        "expected": ["AC 27-2026"],
    }
    RetrievalQuery.model_validate(variant)
    with pytest.raises(ValidationError):
        RetrievalQuery.model_validate(variant | change)


@pytest.mark.parametrize(
    "lines",
    [
        [json.dumps(VALID), ""],  # a blank line
        [json.dumps(VALID), json.dumps(VALID)],  # an ID twice
    ],
)
def test_loading_refuses(tmp_path: Path, lines: list[str]) -> None:
    path = tmp_path / "retrieval.jsonl"
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match=r"validation error|repeat"):
        load_retrieval(path)


def test_dump_line_escapes_every_character_outside_ascii_but_the_section_sign() -> None:
    query = RetrievalQuery.model_validate(
        {
            "id": "nv-01",
            "kind": "number_variant",
            "query": "§ 28\u2013210.3",
            "expected": ["AC 28-210.3"],
        }
    )
    assert '"query": "§ 28\\u2013210.3"' in dump_line(query)


# The helpers


@pytest.mark.parametrize(
    ("left", "right", "run"),
    [
        ("a b c d", "x b c d y", 3),
        ("Mold in THE bathroom", "MOLD IN the BATHROOM", 4),
        ("REPAIR/REPLACE THE GUARD(S)", "repair replace the guard s", 5),
        ("one two", "three four", 0),
        ("", "anything", 0),
        ("a b a b c", "a b c", 3),
    ],
)
def test_shared_run(left: str, right: str, run: int) -> None:
    assert shared_run(left, right) == run == shared_run(right, left)


@pytest.mark.parametrize(
    ("text", "key", "named"),
    [
        ("27-2005", "AC 27-2005", True),
        ("27 2005", "AC 27-2005", True),
        ("272005", "AC 27-2005", True),
        ("27\u20132005", "AC 27-2005", True),
        ("SECTION 2005", "AC 27-2005", True),
        ("IN ROOM 301", "AC 28-301.1", True),  # the section alone: a question is not let off
        ("28-301", "AC 28-301.1", True),  # the parent's number gives the answer away too
        ("301.1", "AC 28-301.1", True),
        ("27-20051", "AC 27-2005", False),
        ("APT 12005", "AC 27-2005", False),
        ("1.301", "AC 28-301.1", False),
        ("THE ROOF LEAKS", "AC 27-2005", False),
    ],
)
def test_names_number(text: str, key: str, named: bool) -> None:
    assert names_number(text, key) is named


@pytest.mark.parametrize(
    ("query", "expected", "leaked"),
    [
        ("REPAIR THE ROOF SO THAT IT DOES NOT LEAK", ["AC 27-2005"], False),
        ("REPAIR THE ROOF PER § 27-2005", ["AC 27-2005"], True),
        ("REPAIR THE CEILING IN ROOM 2005", ["AC 27-2005"], True),
        ("NO FIRE-STOPPING PER BC 712.3", ["AC 28-301.1"], True),  # any section it names
    ],
)
def test_leaks(query: str, expected: list[str], leaked: bool) -> None:
    assert leaks(query, expected) is leaked


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("§ 27-2005 ADM CODE REPAIR THE ROOF", "REPAIR THE ROOF"),
        ("§ 27-2005, 2007 ADM CODE REMOVE THE BARS", "REMOVE THE BARS"),
        ("§27-2104(B) HMC POST A NOTICE", "POST A NOTICE"),
        ("§ 27-2045(B)(1)(A) HMC, § 12-01, § 12-03 RCNY REPAIR, REPLACE", "REPAIR, REPLACE"),
        ("HMC ADM CODE: § 27-2017.4 ABATE THE INFESTATION", "ABATE THE INFESTATION"),
        ("SECTION 27-2018 ADMIN. CODE: ABATE THE NUISANCE", "ABATE THE NUISANCE"),
        ("§ 27-2005 ADM CODE & 309 M/D LAW ABATE THE NUISANCE", "ABATE THE NUISANCE"),
        (
            "§ 27-2005, 27-2007, 27-2041.1 HMC, §238, § 309; § 107 (2) ( C) MDL AND 28 RCNY"
            " §25-171: REPLACE THE DOORS",
            "REPLACE THE DOORS",
        ),
        ("SEC. 27-3395;28-301 COMBUSTIBLE ROOF DECK", "COMBUSTIBLE ROOF DECK"),
        (
            "FAILURE TO FILE BENCHMARKING REPORT OF ENERGY USE AS PER AD. CODE SEC. 28-309.4",
            "FAILURE TO FILE BENCHMARKING REPORT OF ENERGY USE",
        ),
        ("DAILY PENALTY FOR CLASS 1 VIOLATION OF 28-210.3", "DAILY PENALTY FOR CLASS 1 VIOLATION"),
        ("FAILURE TO MAINTAIN BLDG WALLS", "FAILURE TO MAINTAIN BLDG WALLS"),  # names nothing
        # A citation in the middle, or a second one there, cannot be cut off.
        ("§27-2107 ADM CODE OWNER FAILED TO FILE AS REQUIRED BY ADM CODE §27-2097 AND", None),
        ("NO FIRE-STOPPING PER BC 712.3; 27-345. AT THE TIME OF INSPECTION", None),
        ("§ 27-2005 ADM CODE", None),  # nothing but the citation
    ],
)
def test_without_citation(text: str, question: str | None) -> None:
    assert without_citation(text) == question


# The rule, on rows made for it

BBL = "1000010001"


def _hpd(violation_id: str, text: str) -> RecordedViolation:
    return RecordedViolation(ViolationRef(bbl=BBL, source=Source.HPD, id=violation_id), text, ())


def _ecb(violation_id: str, text: str) -> RecordedViolation:
    ref = ViolationRef(bbl=BBL, source=Source.ECB, id=violation_id)
    return RecordedViolation(ref, text, ("28-301.1 FAILURE TO MAINTAIN",))


def _by_hash(violations: list[RecordedViolation]) -> list[RecordedViolation]:
    return sorted(
        violations,
        key=lambda violation: hashlib.sha256(
            f"{violation.ref.bbl}/{violation.ref.source}/{violation.ref.id}".encode()
        ).hexdigest(),
    )


def test_the_rule_on_rows_made_for_it() -> None:
    letters = "ABCDE"
    largest = _by_hash(
        [
            _hpd(f"a{n}", f"§ 27-2005 ADM CODE REPAIR THE PLASTER AT WALL {letters[n]}")
            for n in range(5)
        ]
    )
    repeated = largest[0].text.removeprefix("§ 27-2005 ADM CODE ")
    pair = _by_hash(
        [
            _hpd(f"b{n}", f"§ 27-2005, 2007 ADM CODE REMOVE THE LOCK AT DOOR {letters[n]}")
            for n in range(4)
        ]
    )
    # The pair's first violation repeats the largest group's question, so it gives its second.
    pair[0] = _hpd(pair[0].ref.id, f"§ 27-2005, 2007 ADM CODE {repeated}")
    ties = [
        _ecb(f"d{n}", f"THE PARAPET WALL AT THE ROOF IS CRACKED {letters[n]}") for n in range(4)
    ]
    small = [
        _hpd(f"c{n}", f"§ 27-2045 ADM CODE REPLACE THE SMOKE DETECTOR {letters[n]}")
        for n in range(3)
    ]
    unqualified = [
        _hpd("c3", "§ 27-2045 ADM CODE REPLACE THE BROKEN DETECTOR"),  # four words: too short
        _hpd("c4", "§ 27-2045 ADM CODE REPLACE THE SMOKE DETECTOR IN APT 2045"),  # leaks
        _hpd("c5", "REPLACE THE SMOKE DETECTOR PER § 27-2045 IN THE HALL"),  # cited mid-text
        _hpd("e0", "§ 27-345 ADM CODE PROVIDE THE REQUIRED EXIT SIGNS HERE"),  # out of the corpus
    ]
    # In reverse hash order, ties before the pair: the order the rows come in decides nothing.
    rows = [*reversed(largest), *reversed(_by_hash(ties)), *reversed(pair), *small, *unqualified]
    queries = violation_text_queries(rows)
    assert [(query.id, query.expected, query.violation) for query in queries] == [
        ("vt-01", ("AC 27-2005",), largest[0].ref),
        ("vt-02", ("AC 27-2005", "AC 27-2007"), pair[1].ref),
        ("vt-03", ("AC 28-301.1",), _by_hash(ties)[0].ref),  # four, as the pair: by keys
    ]
    assert queries[0].query == repeated
    assert (MIN_GROUP, MIN_WORDS) == (4, 5)  # the group sizes and lengths above are built on them


def test_recorded_violations_read_a_lot_file(tmp_path: Path) -> None:
    lot = {
        "bbl": BBL,
        "rows": {
            "ecb": [
                {
                    "ecb_violation_number": "1",
                    "violation_description": "  NO  PERMIT \n FOR WORK ",
                    "section_law_description10": "28-301.1 TEN",
                    "section_law_description2": "  28-105.1  TWO ",
                    "section_law_description1": " ",
                },
            ],
            "hpd": [{"violationid": "7"}],
        },
    }
    (tmp_path / f"{BBL}.json").write_text(json.dumps(lot))
    ecb, hpd = recorded_violations(tmp_path)
    assert ecb == RecordedViolation(
        ViolationRef(bbl=BBL, source=Source.ECB, id="1"),
        "NO PERMIT FOR WORK",
        ("28-105.1  TWO", "28-301.1 TEN"),
    )
    assert ecb.expected == ("AC 28-105.1", "AC 28-301.1")
    assert hpd.text == ""
    assert hpd.expected == ()
