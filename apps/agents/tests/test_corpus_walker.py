"""The section walker, on documents built the way Docling hands over the code PDFs.

Each case is one the four real PDFs have, or one a re-pin or a Docling upgrade could
bring: the two heading styles, amendment marks, headings Docling cut in two, structural
headings out of order, running heads and page numbers (as items, and joined to a
paragraph), notes, paragraphs and list items over a page break, list markers, and
tables with their captions and footnotes.
"""

import pytest
from docling_core.types.doc import DocItemLabel

from pipelines.corpus.walker import Section, WalkError, in_force, walk
from tests.corpus_files import Converted

HEAD = "TITLE 27 - CHAPTER 2 NEW YORK CITY HOUSING MAINTENANCE CODE"


def sections(converted: Converted, prefix: str = "AC 27-2") -> dict[str, Section]:
    found = walk(converted.document, key_prefix=prefix, running_heads=[HEAD]).sections
    return {section.key: section for section in found}


def holds_its_pages(section: Section) -> bool:
    """What the code_sections CHECK asks of page_breaks."""
    return len(section.page_breaks) == section.page_end - section.page_start and all(
        0 < offset < len(section.text) for offset in section.page_breaks
    )


def test_a_housing_maintenance_code_heading_is_a_line_of_its_own() -> None:
    found = sections(
        Converted()
        .heading("\N{SECTION SIGN} 27-2004 Definitions.")
        .text("a. When used in this chapter, the following terms mean:")
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.", page=2)
        .text("a. The owner of a multiple dwelling shall keep the premises in good repair.", 2)
    )
    assert list(found) == ["AC 27-2004", "AC 27-2005"]
    duties = found["AC 27-2005"]
    assert duties.title == "Duties of owner"
    assert duties.text == (
        "\N{SECTION SIGN} 27-2005 Duties of owner.\n"
        "a. The owner of a multiple dwelling shall keep the premises in good repair."
    )
    assert (duties.page_start, duties.page_end, duties.page_breaks) == (2, 2, ())
    assert duties.in_force


def test_a_title_28_heading_runs_on_into_its_text() -> None:
    found = sections(
        Converted().text(
            "\N{SECTION SIGN}28-301.1 Owner's responsibilities. All buildings and all parts "
            "thereof shall be maintained in a safe condition."
        ),
        prefix="AC 28-3",
    )
    section = found["AC 28-301.1"]
    assert section.title == "Owner's responsibilities"
    assert section.text.startswith("\N{SECTION SIGN}28-301.1 Owner's responsibilities. All")


@pytest.mark.parametrize(
    ("heading", "key"),
    [
        ("*\N{SECTION SIGN} 27-2005 Duties of owner.", "AC 27-2005"),
        (
            "\N{DOUBLE DAGGER}\N{DOUBLE DAGGER} \N{SECTION SIGN}27-2005 Duties of owner.",
            "AC 27-2005",
        ),
        ("\N{SECTION SIGN} 27- 2017.4 Violation for pests.", "AC 27-2017.4"),
        ("\N{SECTION SIGN} 27\N{EN DASH}2017.4 Violation for pests.", "AC 27-2017.4"),
        ("\N{SECTION SIGN}27-2017.4* Violation for pests.", "AC 27-2017.4"),
    ],
)
def test_marks_and_spacing_around_the_key_are_read_through(heading: str, key: str) -> None:
    found = sections(Converted().heading(heading).text("a. Text of the section."))
    assert list(found) == [key]
    assert found[key].text.startswith("\N{SECTION SIGN}")
    assert found[key].title.startswith("Duties") or found[key].title.startswith("Violation")


def test_a_heading_cut_in_two_is_joined_again() -> None:
    found = sections(
        Converted()
        .heading(
            "\N{SECTION SIGN} 27-2056.14 Inspections by Department of Health and Mental "
            "Hygiene and removal",
            page=1,
        )
        .text("of health code violations by Department of Housing Preservation and Development.", 2)
        .text("a. The department shall inspect.", 2),
    )
    section = found["AC 27-2056.14"]
    assert section.title == (
        "Inspections by Department of Health and Mental Hygiene and removal of health code "
        "violations by Department of Housing Preservation and Development"
    )
    assert (section.page_start, section.page_end) == (1, 2)


def test_a_title_continued_by_a_year_is_joined_again() -> None:
    found = sections(
        Converted()
        .text(
            "\N{SECTION SIGN}28-320.3.1.1 Greenhouse gas coefficient for calendar years "
            "2024 through"
        )
        .text("2029. Covered buildings shall use these coefficients."),
        prefix="AC 28-3",
    )
    assert found["AC 28-320.3.1.1"].title == (
        "Greenhouse gas coefficient for calendar years 2024 through 2029"
    )


def test_a_title_is_not_continued_by_a_list_or_a_sentence() -> None:
    found = sections(
        Converted()
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner")
        .items("the premises shall be kept clean.", markers=["a."])
        .heading("\N{SECTION SIGN} 27-2006 Responsibilities of tenant")
        .text("The tenant shall keep the dwelling clean.")
    )
    assert found["AC 27-2005"].title == "Duties of owner"
    assert found["AC 27-2006"].title == "Responsibilities of tenant"


@pytest.mark.parametrize("first", ["a. When the department", "1. When the department"])
def test_an_open_title_is_not_continued_by_a_subdivision(first: str) -> None:
    """AC 27-2017.4's heading has no full stop; its first subdivision follows as text."""
    found = sections(
        Converted()
        .heading("§ 27- 2017.4. Violation for pests")
        .text(f"{first} makes the determination, it shall issue a violation.")
    )
    assert found["AC 27-2017.4"].title == "Violation for pests"


def test_structural_headings_and_notes_belong_to_no_section_and_end_none() -> None:
    """Docling reads some "Article" headings after the text of their page (HMC page 71)."""
    walked = walk(
        Converted()
        .heading("\N{SECTION SIGN} 27-2052 Janitorial services.")
        .text("a. An owner shall provide janitorial services.")
        .heading("Article 13: Janitorial Services")
        .heading("and Building Supplies")
        .text("b. The janitor shall reside in the building.")
        .label(DocItemLabel.TEXT, "SUBCHAPTER 3: PHYSICAL AND OCCUPANCY STANDARDS")
        .text("*Article 220 was added by Local Law 48 of 2025. This law has an effective date.")
        .text("c. Supplies shall be kept.")
        .document,
        key_prefix="AC 27-2",
    )
    [section] = walked.sections
    assert section.text.splitlines() == [
        "\N{SECTION SIGN} 27-2052 Janitorial services.",
        "a. An owner shall provide janitorial services.",
        "b. The janitor shall reside in the building.",
        "c. Supplies shall be kept.",
    ]
    assert [text for _, text in walked.unassigned] == [
        "Article 13: Janitorial Services",
        "and Building Supplies",
        "SUBCHAPTER 3: PHYSICAL AND OCCUPANCY STANDARDS",
        "*Article 220 was added by Local Law 48 of 2025. This law has an effective date.",
    ]


def test_text_before_the_first_section_is_left_out() -> None:
    walked = walk(
        Converted()
        .text("Table of contents")
        .heading("\N{SECTION SIGN} 27-2004 Definitions.")
        .document,
        key_prefix="AC 27-2",
    )
    assert [text for _, text in walked.unassigned] == ["Table of contents"]
    assert [section.key for section in walked.sections] == ["AC 27-2004"]


def test_running_heads_are_left_out_from_the_manifest_and_the_furniture() -> None:
    walked = walk(
        Converted()
        .page_header("ENFORCEMENT", page=1)
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.")
        .text(HEAD, 2)
        .text("Enforcement", 2)
        .text("a. The owner shall repair.", 2)
        .document,
        key_prefix="AC 27-2",
        running_heads=[HEAD],
    )
    [section] = walked.sections
    # Both heads in the body. The header itself is furniture, never in the body.
    assert walked.running_heads == 2
    assert section.text.splitlines()[1:] == ["a. The owner shall repair."]


def test_a_page_number_is_left_out_but_another_number_is_text() -> None:
    walked = walk(
        Converted()
        .heading("§ 27-2005 Duties of owner.")
        .text("a. The owner shall repair.")
        .text("1")
        .text("b. The owner shall paint.", 2)
        .text("7", 2)
        .document,
        key_prefix="AC 27-2",
    )
    [section] = walked.sections
    assert walked.page_numbers == 1
    assert section.text.splitlines()[1:] == [
        "a. The owner shall repair.",
        "b. The owner shall paint.",
        "7",
    ]


def test_a_running_head_joined_to_a_paragraph_is_cut_off() -> None:
    """HMC page 62: the paragraph's part on page 63 is that page's running head."""
    paragraph = "a. Every apartment door opening shall be kept closed. "
    walked = walk(
        Converted()
        .heading("§ 27-2005 Duties of owner.")
        .text(paragraph + HEAD, 1, then={2: len(paragraph)})
        .text("b. The owner shall paint.", 2)
        .document,
        key_prefix="AC 27-2",
        running_heads=[HEAD],
    )
    [section] = walked.sections
    assert walked.running_heads == 1
    assert section.text.splitlines()[1:] == [paragraph.strip(), "b. The owner shall paint."]
    assert section.page_breaks == (section.text.index("b. The owner"),)
    assert [piece.page for piece in section.pieces] == [1, 1, 2]
    assert holds_its_pages(section)


def test_a_running_head_joined_to_a_heading_is_not_in_its_title() -> None:
    heading = "\N{SECTION SIGN} 27-2017.4 Violation for pests "
    walked = walk(
        Converted(pages=2)
        .text(heading + HEAD, 1, then={2: len(heading)})
        .list_item("When the department finds pests.", "a.", 2)
        .document,
        key_prefix="AC 27-2",
        running_heads=[HEAD],
    )
    [section] = walked.sections
    assert walked.running_heads == 1
    assert section.title == "Violation for pests"
    assert HEAD not in section.text
    assert holds_its_pages(section)


def test_a_page_number_joined_to_a_paragraph_is_cut_off() -> None:
    before, number = "a. The owner shall keep ", "1 "
    paragraph = before + number + "the premises in good repair."
    walked = walk(
        Converted()
        .heading("§ 27-2005 Duties of owner.")
        .text(paragraph, 1, then={1: len(before), 2: len(before + number)})
        .document,
        key_prefix="AC 27-2",
    )
    [section] = walked.sections
    assert walked.page_numbers == 1
    assert section.text.splitlines()[1] == "a. The owner shall keep the premises in good repair."
    assert section.text[section.page_breaks[0] :] == "the premises in good repair."
    assert holds_its_pages(section)


@pytest.mark.parametrize("verb", ["was added", "were amended"])
def test_a_note_that_opens_with_a_key_is_text(verb: str) -> None:
    """ac28-ch3 page 38: a note on a section that the PDF does not hold."""
    walked = walk(
        Converted()
        .text("§28-320.3.6.1.1 Factors. The department shall consider:")
        .items("Any other relevant factor.", markers=["3."])
        .text(f"* §28-320.6.1.1 {verb} by Local Law 77 of 2023.")
        .document,
        key_prefix="AC 28-3",
    )
    [section] = walked.sections
    assert section.key == "AC 28-320.3.6.1.1"
    assert section.text.splitlines()[-1].endswith("by Local Law 77 of 2023.")
    assert walked.foreign_headings == ()


def test_a_reference_to_a_subdivision_is_text() -> None:
    walked = walk(
        Converted()
        .heading("§ 27-2004 Definitions.")
        .text("§ 27-2005(a) of this code shall apply.")
        .document,
        key_prefix="AC 27-2",
    )
    [section] = walked.sections
    assert section.text.splitlines()[1] == "§ 27-2005(a) of this code shall apply."
    assert walked.foreign_headings == ()


def test_a_cross_reference_that_reads_like_a_heading_is_kept_as_text() -> None:
    walked = walk(
        Converted()
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.")
        .text("\N{SECTION SIGN} 28-301.1 of the administrative code also applies.")
        .text("\N{SECTION SIGN} 27-101 Short title. As cited.")
        .document,
        key_prefix="AC 27-2",
    )
    [section] = walked.sections
    assert len(section.text.splitlines()) == 3
    assert walked.foreign_headings == ((1, "AC 28-301.1"), (1, "AC 27-101"))


def test_a_key_with_two_headings_needs_a_person() -> None:
    converted = (
        Converted()
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.")
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.", page=3)
    )
    with pytest.raises(WalkError, match="AC 27-2005 has two headings, on pages 1 and 3"):
        walk(converted.document, key_prefix="AC 27-2")


def test_a_page_break_inside_a_paragraph_is_where_the_next_page_starts() -> None:
    paragraph = "a. The owner shall keep the premises in good repair. b. He shall also"
    split = paragraph.index("b. He")
    found = sections(
        Converted()
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.")
        .text(paragraph, 1, then={2: split})
        .text("c. comply with this code.", 2)
    )
    section = found["AC 27-2005"]
    heading_line = "\N{SECTION SIGN} 27-2005 Duties of owner.\n"
    assert section.page_breaks == (len(heading_line) + split,)
    assert section.text[section.page_breaks[0] :].startswith("b. He shall also")
    assert section.page_at(0) == 1
    assert section.page_at(section.page_breaks[0] - 1) == 1
    assert section.page_at(section.page_breaks[0]) == 2
    assert [(piece.page, piece.text[:5]) for piece in section.pieces] == [
        (1, "\N{SECTION SIGN} 27-"),
        (1, "a. Th"),
        (2, "b. He"),
        (2, "c. co"),
    ]
    assert holds_its_pages(section)


def test_a_run_on_heading_over_a_page_break_keeps_its_pages() -> None:
    paragraph = (
        "‡‡ §28-301.1 Owner's responsibilities. "
        "All buildings and all parts thereof shall be maintained in a safe condition."
    )
    split = paragraph.index("shall be maintained")
    found = sections(Converted().text(paragraph, 1, then={2: split}), prefix="AC 28-3")
    section = found["AC 28-301.1"]
    marks = len("‡‡ ")
    assert section.text == paragraph[marks:]
    assert (section.page_start, section.page_end) == (1, 2)
    assert section.page_breaks == (split - marks,)
    assert section.page_at(section.page_breaks[0]) == 2
    assert section.text[section.page_breaks[0] :].startswith("shall be maintained")
    assert holds_its_pages(section)


def test_a_list_item_over_a_page_break_keeps_its_marker_and_its_pages() -> None:
    text = "keep the premises clean and repair every defect."
    split = text.index("repair")
    found = sections(
        Converted().heading("§ 27-2005 Duties of owner.").list_item(text, "1.", 1, then={2: split})
    )
    section = found["AC 27-2005"]
    assert section.text.splitlines()[1] == f"1. {text}"
    assert section.text[section.page_breaks[0] :] == text[split:]
    assert [(piece.page, piece.text) for piece in section.pieces][1:] == [
        (1, "1. keep the premises clean and"),
        (2, "repair every defect."),
    ]
    assert holds_its_pages(section)


@pytest.mark.parametrize(
    ("heading", "then", "prefix"),
    [
        # A heading whose part on page 1 is empty.
        ("§ 27-2005 Duties of owner.", {2: 0}, "AC 27-2"),
        # Only the amendment marks before the "§" are on page 1.
        (
            "‡‡ §28-301.1 Owner's responsibilities. All buildings shall be maintained.",
            {2: 1},
            "AC 28-3",
        ),
    ],
)
def test_a_section_starts_on_the_page_of_its_first_text(
    heading: str, then: dict[int, int], prefix: str
) -> None:
    [section] = walk(Converted().text(heading, 1, then=then).document, key_prefix=prefix).sections
    assert (section.page_start, section.page_end, section.page_breaks) == (2, 2, ())
    assert [piece.page for piece in section.pieces] == [2]
    assert holds_its_pages(section)


def test_a_page_without_the_section_s_text_repeats_the_next_break() -> None:
    found = sections(
        Converted(pages=4)
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.")
        .text("a. The owner shall repair.", 3)
        .text("b. The owner shall paint.", 4)
    )
    section = found["AC 27-2005"]
    first = section.text.index("a. The owner")
    assert section.page_breaks == (first, first, section.text.index("b. The owner"))
    assert (section.page_start, section.page_end) == (1, 4)
    assert section.page_at(first) == 3
    assert holds_its_pages(section)


def test_a_list_item_gets_its_marker_back_and_a_table_is_markdown() -> None:
    found = sections(
        Converted()
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.")
        .items("keep the premises clean;", "repair defects.", markers=["1.", "2."])
        .table([["Fee", "Amount"], ["Permit", "$100"]], page=2)
    )
    lines = found["AC 27-2005"].text.splitlines()
    assert lines[1:3] == ["1. keep the premises clean;", "2. repair defects."]
    assert lines[3].startswith("| Fee")
    assert "| Permit | $100" in found["AC 27-2005"].text
    section = found["AC 27-2005"]
    assert section.text[section.page_breaks[0] :].startswith("| Fee")


def test_a_table_keeps_its_caption_and_footnotes_once_and_no_padding() -> None:
    """AC 28-104.7.11's tables: Docling pads the columns, and the caption and footnote
    are items of their own as well as lines of the table's markdown."""
    found = sections(
        Converted()
        .heading("§ 27-2005 Duties of owner.")
        .table(
            [["Fee", "Amount"], ["Permit for a new building", "$100"]],
            caption="TABLE 27-2005.1",
            footnotes=["a. A footnote of the table."],
        )
        .text("b. After the table.")
    )
    assert found["AC 27-2005"].text.splitlines()[1:] == [
        "TABLE 27-2005.1",
        "",
        "| Fee | Amount |",
        "|---|---|",
        "| Permit for a new building | $100 |",
        "",
        "a. A footnote of the table.",
        "b. After the table.",
    ]


@pytest.mark.parametrize(
    ("number", "rest", "title", "in_force_"),
    [
        (
            "27-2018",
            "Rodent and insect eradication. [Repealed]",
            "Rodent and insect eradication [Repealed]",
            False,
        ),
        ("27-2126", "[Repealed]", "[Repealed]", False),
        ("27-2102", "Reserved.", "Reserved", False),
        ("27-2102", "[Reserved]", "[Reserved]", False),
        ("27-2005", "Duties of owner.", "Duties of owner", True),
        ("27-2005", "Reserved parking spaces.", "Reserved parking spaces", True),
        ("27-2005", "", "(untitled)", True),
    ],
)
def test_a_repealed_or_reserved_section_is_not_in_force(
    number: str, rest: str, title: str, in_force_: bool
) -> None:
    heading = f"\N{SECTION SIGN} {number} {rest}".strip()
    section = sections(Converted().heading(heading))[f"AC {number}"]
    assert (section.title, section.in_force) == (title, in_force_)
    assert in_force(section.title) is in_force_


@pytest.mark.parametrize(
    ("rest", "title", "in_force_"),
    [
        # ac28-ch1 and ac28-ch3: the repeal follows the title.
        (
            "Outreach on security grille visibility requirements. REPEALED.",
            "Outreach on security grille visibility requirements [Repealed]",
            False,
        ),
        ("Security grilles. [Repealed]", "Security grilles [Repealed]", False),
        ("Repealed provisions. The following apply.", "Repealed provisions", True),
        ("Fees. Repealed sections are listed below.", "Fees", True),
    ],
)
def test_a_title_28_repeal_after_the_title_is_read(rest: str, title: str, in_force_: bool) -> None:
    found = sections(Converted().text(f"§28-103.22 {rest}"), prefix="AC 28-1")
    section = found["AC 28-103.22"]
    assert (section.title, section.in_force) == (title, in_force_)


def test_a_long_title_is_clipped_and_still_says_repealed() -> None:
    words = " ".join(["word"] * 60)
    section = sections(Converted().heading(f"\N{SECTION SIGN} 27-2050 {words}. [Repealed]"))[
        "AC 27-2050"
    ]
    assert len(section.title) <= 240 + len("\N{HORIZONTAL ELLIPSIS} [Repealed]")
    assert section.title.endswith("word\N{HORIZONTAL ELLIPSIS} [Repealed]")
    assert not section.in_force


def test_a_title_keeps_its_words_and_loses_its_marks() -> None:
    """AC 28-104.7.14's title has 217 characters; AC 28-315.12.1's has a mark inside."""
    long_title = " ".join(["word"] * 43) + " end"
    found = sections(
        Converted()
        .text(f"§28-104.7.14 {long_title}. The owner shall comply.")
        .text("§28-104.7.15 EVSE requirements for consumer ‡ licensed parking garages. Text."),
        prefix="AC 28-1",
    )
    assert 200 < len(long_title) <= 240
    assert found["AC 28-104.7.14"].title == long_title
    assert found["AC 28-104.7.15"].title == (
        "EVSE requirements for consumer licensed parking garages"
    )


def test_the_key_prefix_must_be_a_corpus_code() -> None:
    with pytest.raises(ValueError, match="not the start of a corpus key"):
        walk(Converted().document, key_prefix="27-2")
