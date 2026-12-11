"""Section keys: every citation in the recorded violations, and the forms around them."""

import itertools
import json
import re
from pathlib import Path
from typing import Final

import pytest

from agents.sections import (
    CORPUS_KEY_PATTERN,
    IN_CORPUS,
    Family,
    SectionRef,
    canonical_key,
    family,
    find_sections,
    is_key,
)

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "apps" / "api" / "tests" / "fixtures" / "socrata"

# The fields the API serves as a violation's description and, for ECB, its law texts.
TEXT_FIELDS: Final = {
    "3h2n-5cm9": re.compile(r"description"),  # DOB BIS
    "855j-jady": re.compile(r"violation_remarks"),  # DOB NOW
    "6bgk-3dad": re.compile(r"violation_description|section_law_description[0-9]+"),  # ECB
    "wvxf-dwi5": re.compile(r"novdescription"),  # HPD
}


def recorded_texts() -> dict[str, list[str]]:
    """Every distinct violation text in the recorded Socrata rows, as recorded, per dataset."""
    texts: dict[str, list[str]] = {}
    for dataset, fields in TEXT_FIELDS.items():
        found: set[str] = set()
        for path in FIXTURES.rglob(f"{dataset}.json"):
            for row in json.loads(path.read_text()):
                found.update(
                    value
                    for field, value in row.items()
                    if fields.fullmatch(field) and isinstance(value, str)
                )
        texts[dataset] = sorted(found)
    return texts


RECORDED: Final = recorded_texts()
ALL_RECORDED: Final = sorted({text for texts in RECORDED.values() for text in texts})


def squeeze(text: str) -> str:
    """The text as the API serves a description: runs of whitespace collapsed."""
    return " ".join(text.split())


def keys(text: str | None) -> list[str]:
    return [ref.key for ref in find_sections(text)]


# A piece of each recorded text that cites a law, and the keys it cites. A recorded text
# holds at most one of these pieces; one that holds none cites nothing.
CITING: Final = {
    # HPD: "§" or "SECTION", the numbers, the code's name.
    "SECTION 27-2018 ADM CODE": ["AC 27-2018"],
    "SECTION 27-2018 ADMIN. CODE:": ["AC 27-2018"],
    "§ 26-1103 ADMIN. CODE:": ["AC 26-1103"],
    "§ 27-2005 ADM CODE": ["AC 27-2005"],
    "§ 27-2005, 27-2007, 27-2041.1 HMC:": ["AC 27-2005", "AC 27-2007", "AC 27-2041.1"],
    "§ 27-2033 ADM CODE": ["AC 27-2033"],
    "§ 27-2045 ADM CODE": ["AC 27-2045"],
    "§ 27-2046.1 HMC:": ["AC 27-2046.1"],
    "§ 27-2053 ADM CODE": ["AC 27-2053"],
    "§ 27-2104 ADM CODE": ["AC 27-2104"],
    "§ 329, M/D LAW": ["MDL 329"],
    "SECTION 53, 187, 231 M/D LAW": ["MDL 53", "MDL 187", "MDL 231"],
    "D26-20.08,20.09 ADM CODE": ["AC D26-20.08", "AC D26-20.09"],
    # ECB law texts: the number first, then a run of spaces and a title.
    "27-127 FAILURE TO MAINTAIN": ["AC 27-127"],
    "27-129 FAILURE TO SUBMIT": ["AC 27-129"],
    "27-129(D)(1)(B&C) FAILURE TO FILE": ["AC 27-129"],
    "27-147 BOILER INSTALLED": ["AC 27-147"],
    "27-147 WORK WITHOUT A PERMIT": ["AC 27-147"],
    "27-987 FAILURE TO MAINTAIN ELEVATOR": ["AC 27-987"],
    "28-105.1 WORK WITHOUT A PERMIT": ["AC 28-105.1"],
    "28-116.2.4.2 FAIL TO CONDUCT": ["AC 28-116.2.4.2"],
    "28-201.1 UNLAWFUL ACTS": ["AC 28-201.1"],
    "28-301.1 FAILURE TO MAINTAIN": ["AC 28-301.1"],
    "28-317.5 FAILURE TO FILE": ["AC 28-317.5"],
    "BC 3314.1.1 & 27-1050.1": ["BC 3314.1.1", "AC 27-1050.1"],
    "27-/28-/BC-MISC": [],
    # ECB descriptions: a rule, or a section in the middle of a sentence.
    "PURSUANT TO RULE R.C.N.Y. 32-03B(5)": ["RCNY 32-03"],
    "PURSUANT TO RULE R.C.N.Y.32-03B(5)": ["RCNY 32-03"],
    "PURSUANT 28-207.2 &": ["AC 28-207.2"],
    "28-323.1 FAILURE TO MAINTAIN PARKING STRUCTURE": ["AC 28-323.1"],
}

# Pieces of the recorded texts that look like sections and are not.
NOT_SECTIONS: Final = [
    "BETWEEN 48-62 INCHES",  # a measurement in an HPD order
    "VIO23-01353",  # a DOB violation number
    "DATED 5/10/2023",
    "CALL 212 312-8731",
    "CALL 212 - 566-5539",
    "75M07-05B01",  # elevator defect codes
    "16-T-07",
    "11(C), 46(B),",
    "LL11/98",  # a local law
    "JOB#120420482",
    "APT 12J",
    "COOLING TOWER 1000003928",
    "2022 Periodic Inspection",
]


def test_every_dataset_has_recorded_texts() -> None:
    assert all(RECORDED.values()), {dataset: len(texts) for dataset, texts in RECORDED.items()}


@pytest.mark.parametrize("text", ALL_RECORDED, ids=lambda text: squeeze(text)[:40])
def test_a_recorded_text_gives_the_sections_it_cites(text: str) -> None:
    pieces = [piece for piece in CITING if piece in squeeze(text)]
    assert len(pieces) <= 1, pieces
    expected = CITING[pieces[0]] if pieces else []
    # As recorded, for ECB law texts with their runs of spaces; collapsed, as descriptions.
    assert keys(text) == expected
    assert keys(squeeze(text)) == expected


def test_every_citing_piece_is_in_a_recorded_text() -> None:
    squeezed = [squeeze(text) for text in ALL_RECORDED]
    assert [piece for piece in CITING if not any(piece in text for text in squeezed)] == []


def test_dob_texts_cite_nothing() -> None:
    # DOB BIS and DOB NOW name no section in the recorded rows: the matcher finds one.
    for dataset in ("3h2n-5cm9", "855j-jady"):
        assert [text for text in RECORDED[dataset] if find_sections(text)] == []


@pytest.mark.parametrize("piece", NOT_SECTIONS)
def test_a_number_that_is_not_a_section_gives_nothing(piece: str) -> None:
    assert any(piece in squeeze(text) for text in ALL_RECORDED), "recorded, not invented"
    assert find_sections(piece) == []


VARIANTS: Final = [
    # A list: a bare number takes the title before it; a subdivision does not end the list.
    ("§ 27-2005, 2007 ADM CODE", ["AC 27-2005", "AC 27-2007"]),
    ("§ 27-2005(A), 2007 ADM CODE", ["AC 27-2005", "AC 27-2007"]),
    ("§§ 27-2005 AND 27-2007", ["AC 27-2005", "AC 27-2007"]),
    ("§ 27-2005, 12 ADM CODE", ["AC 27-2005"]),
    # Spaces and dashes as other systems write them.
    ("§\u00a027\u20112005 ADM CODE", ["AC 27-2005"]),
    ("§ 27\u20132005 ADM CODE", ["AC 27-2005"]),
    ("§ 27\u20142005 ADM CODE", ["AC 27-2005"]),
    ("§ 27\u22122005 ADM CODE", ["AC 27-2005"]),
    ("§ \uff12\uff17\uff0d\uff12\uff10\uff10\uff15 ADM CODE", ["AC 27-2005"]),
    ("sec. 27-2005 adm code", ["AC 27-2005"]),
    # Title 28, the way DOB NOW, a model or a search box writes it.
    ("AD. CODE SEC. 28-309.4", ["AC 28-309.4"]),
    ("AC 28-301.1", ["AC 28-301.1"]),
    ("§28-301.1", ["AC 28-301.1"]),
    ("28-301.1", ["AC 28-301.1"]),
    ("SEC.28-301.1", ["AC 28-301.1"]),
    ("ADMINISTRATIVE CODE § 28-301.1", ["AC 28-301.1"]),
    ("28-301.1.9", ["AC 28-301.1.9"]),
    ("27-129(d)(1)", ["AC 27-129"]),
    # Other titles need "§", "SECTION" or a code's name.
    ("§ 24-218 ADMIN. CODE", ["AC 24-218"]),
    ("§ 24-218", ["AC 24-218"]),
    ("SECTION 10-125", ["AC 10-125"]),
    # The Building Code.
    ("BC 1008.1", ["BC 1008.1"]),
    ("BC §1008.1", ["BC 1008.1"]),
    ("B.C. 1008.1", ["BC 1008.1"]),
    ("B.C.1008.1", ["BC 1008.1"]),
    ("BUILDING CODE SECTION 1008.1", ["BC 1008.1"]),
    ("2014 BC 1008.1", ["BC 1008.1"]),
    # The Multiple Dwelling Law, named before or after.
    ("MDL 309", ["MDL 309"]),
    ("MDL § 309", ["MDL 309"]),
    ("M.D.L. 309", ["MDL 309"]),
    ("MULTIPLE DWELLING LAW § 309", ["MDL 309"]),
    ("§ 309 MDL", ["MDL 309"]),
    ("SECTION 309 MULTIPLE DWELLING LAW", ["MDL 309"]),
    ("§ 27-2005 AND 309 MDL", ["AC 27-2005", "MDL 309"]),
    ("MDL 309, 27-2005, 2007 ADM CODE", ["MDL 309", "AC 27-2005", "AC 27-2007"]),
    # Rules of the City of New York.
    ("28 RCNY §25-171", ["RCNY 28 25-171"]),
    ("28 RCNY 25-171", ["RCNY 28 25-171"]),
    ("RCNY 28 25-171", ["RCNY 28 25-171"]),
    ("1 RCNY 101-07", ["RCNY 1 101-07"]),
    ("§ 25-171 RCNY", ["RCNY 25-171"]),
    # In order, each key once.
    ("§ 329, M/D LAW AND § 27-2005 ADM CODE", ["MDL 329", "AC 27-2005"]),
    ("28 RCNY §25-171 AND § 28-301.1", ["RCNY 28 25-171", "AC 28-301.1"]),
    ("§ 28-301.1 AND 28 RCNY §25-171", ["AC 28-301.1", "RCNY 28 25-171"]),
    ("§ 27-2005 ADM CODE: REPAIR. SEE § 27-2005 HMC", ["AC 27-2005"]),
    # Forms from other lots' rows: several codes in one citation, glued names, rule titles.
    (
        "§ 27-2005, 27-2007, 27-2041.1 HMC, §238, § 309; § 107 (2) ( C) MDL AND 28 RCNY §25-171:",
        [
            "AC 27-2005",
            "AC 27-2007",
            "AC 27-2041.1",
            "MDL 238",
            "MDL 309",
            "MDL 107",
            "RCNY 28 25-171",
        ],
    ),
    (
        "§ 27-2045(B)(1)(A) HMC, § 12-01, § 12-03 RCNY REPAIR",
        ["AC 27-2045", "RCNY 12-01", "RCNY 12-03"],
    ),
    ("§ 27-2005 ADM CODE & 309 M/D LAW ABATE", ["AC 27-2005", "MDL 309"]),
    ("HMC ADM CODE: § 27-2017.4 ABATE", ["AC 27-2017.4"]),
    ("§27-2104(B) HMC POST", ["AC 27-2104"]),
    ("PURSUANT TO 28-201.2;28-204.4;1RCNY 102-01", ["AC 28-201.2", "AC 28-204.4", "RCNY 1 102-01"]),
    ("(1ST FLOOR)BC1018.1(2008 CODE)PREVIOUS VIO", ["BC 1018.1"]),
    ("BC907.2.8/FAILURE TO PROVIDE FIRE ALARM", ["BC 907.2.8"]),
    ("NO FIRE-STOPPING PER BC 712.3; 27-345. AT", ["BC 712.3", "AC 27-345"]),
    (
        "27-371, BC 715.3.7 (2008 CODE) & BC 715.4.8 (2014 CODE)",
        ["AC 27-371", "BC 715.3.7", "BC 715.4.8"],
    ),
    ("ENERGY USE AS PER AD. CODE SEC. 28-309.4", ["AC 28-309.4"]),
    ("MDL309", ["MDL 309"]),
    ("HMC § 27-2005", ["AC 27-2005"]),
    # A garbled number gives no key rather than its parent (BC 1008.1).
    ("DOOR HARDWARE PER BC1008.1.8-27-37(J)NOTED", []),
    ("HEALTH CODE SECTION 24 RCNY CHAPTER 12.", []),
    # Not sections. Years: an inspection cycle, a DOB violation number from 2026 on.
    ("FAILURE TO FILE 2027-2028 BOILER INSPECTION", []),
    ("Violation Issued-Failure To File 2026-2027 Periodic Inspection", []),
    ("ORDER IN DOB VIOLATION VIO26-10353,DATED 5/10/2026", []),
    ("VIO28-20114", []),
    ("between 48-62 inches", []),
    ("28-15 41ST AVENUE", []),
    ("SCAFFOLD SECTION 2-4", []),
    ("SECTION 53, 187", []),
    ("§ 309", []),
    ("§28-0301", []),
    ("", []),
]


@pytest.mark.parametrize(("text", "expected"), VARIANTS)
def test_a_written_form_gives_its_keys(text: str, expected: list[str]) -> None:
    assert keys(text) == expected


def test_no_text_gives_nothing() -> None:
    assert find_sections(None) == []


FAMILIES: Final = {
    "AC 27-2005": Family.HMC,
    "AC 27-2041.1": Family.HMC,
    "AC 27-2154": Family.HMC,
    "AC 27-127": Family.AC27_OTHER,
    "AC 27-1050.1": Family.AC27_OTHER,
    "AC 27-3001": Family.AC27_OTHER,
    "AC 28-101.1": Family.AC28,
    "AC 28-116.2.4.2": Family.AC28,
    "AC 28-201.1": Family.AC28,
    "AC 28-301.1": Family.AC28,
    "AC 28-301.1.9": Family.AC28,
    "AC 28-317.5": Family.AC28,
    "AC 28-399": Family.AC28,
    "AC 28-401.1": Family.AC28_OTHER,
    "AC 28-1001.1": Family.AC28_OTHER,
    "AC 26-1103": Family.AC_OTHER,
    "AC 24-218": Family.AC_OTHER,
    "AC D26-20.08": Family.AC_PRE1985,
    "BC 1008.1": Family.BC,
    "MDL 309": Family.MDL,
    "RCNY 28 25-171": Family.RCNY,
    "RCNY 32-03": Family.RCNY,
}


@pytest.mark.parametrize(("key", "expected"), FAMILIES.items())
def test_family(key: str, expected: Family) -> None:
    assert family(key) is expected


EVERY_KEY: Final = sorted(
    {key for cited in CITING.values() for key in cited}
    | {key for _, expected in VARIANTS for key in expected}
    | set(FAMILIES)
)


@pytest.mark.parametrize("key", EVERY_KEY)
def test_a_key_reads_back_as_itself(key: str) -> None:
    assert is_key(key)
    assert find_sections(key) == [SectionRef(key, family(key))]
    assert canonical_key(key) == key


@pytest.mark.parametrize("key", EVERY_KEY)
def test_the_corpus_pattern_holds_exactly_the_corpus_families(key: str) -> None:
    # code_sections checks its keys against CORPUS_KEY_PATTERN.
    in_corpus = family(key) in IN_CORPUS
    assert (re.fullmatch(CORPUS_KEY_PATTERN, key) is not None) == in_corpus
    assert SectionRef(key, family(key)).in_corpus == in_corpus


NOT_KEYS: Final = [
    "",
    "27-2005",
    "AC 27",
    "AC 2-4",
    "AC 28-0301",
    "AC 27-2005 ",
    "ac 27-2005",
    "HMC 27-2005",
    "AC 27-2005(D)",
    "BC",
    "RCNY",
    "RCNY 28",
    "MDL",
]


@pytest.mark.parametrize("text", NOT_KEYS)
def test_family_refuses_what_is_not_a_key(text: str) -> None:
    assert not is_key(text)
    with pytest.raises(ValueError, match="not a section key"):
        family(text)


def test_canonical_key_is_the_one_section_or_none() -> None:
    assert canonical_key("Admin. Code § 28-301.1") == "AC 28-301.1"
    assert canonical_key("§ 27-2005 ADM CODE: REPAIR. SEE § 27-2005 HMC") == "AC 27-2005"
    assert canonical_key("FAILURE TO MAINTAIN") is None
    assert canonical_key("§ 27-2005, 2007 ADM CODE") is None


# Pieces of references, for texts no one wrote but a parser may meet.
FRAGMENTS: Final = (
    "§",
    "SEC.",
    "SECTION ",
    " ADM CODE",
    " M/D LAW",
    "MDL ",
    "BC ",
    "28 RCNY ",
    "27-",
    "D26-",
    "2005",
    "0301",
    "15",
    "20.08",
    ", ",
    "; ",
    " & ",
    "(D)",
    " ( C)",
    "B(5)",
    "#",
    "-",
)


def test_whatever_the_text_every_key_is_a_key() -> None:
    for pieces in itertools.product(FRAGMENTS, repeat=3):
        text = "".join(pieces)
        for ref in find_sections(text):
            assert is_key(ref.key), text
            assert ref.family is family(ref.key)
