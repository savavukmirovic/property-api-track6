"""Section references in violation text, as canonical keys.

Violations cite the law they break in their own words: HPD writes "§ 27-2005, 2007 ADM
CODE" or "SECTION 53, 187 M/D LAW", ECB writes "27-129(D)(1)(B&C)" then a run of spaces and
a title, DOB NOW writes "AD. CODE SEC. 28-309.4". ``find_sections`` turns each reference
into one canonical key:

    AC 27-2005       NYC Administrative Code, title 27, section 2005
    AC 28-301.1      NYC Administrative Code, title 28 (the Construction Codes)
    AC D26-20.08     the Administrative Code's numbering before 1985
    BC 1008.1        NYC Building Code
    MDL 309          New York State Multiple Dwelling Law
    RCNY 28 25-171   Rules of the City of New York, title 28 (no title when none is given)

A key is exact: a subdivision such as "(D)(1)" is dropped, a subsection is kept, and
nothing is ever shortened to a parent (AC 28-301.1.9 is not AC 28-301.1). Whether the
section exists is for ``code_sections`` to say, not this module.

``family`` says which body of law a key belongs to, and so whether the corpus holds it:
the Housing Maintenance Code (Admin Code title 27, chapter 2) and Admin Code title 28,
chapters 1 to 3. Everything else, the 1968 Building Code (title 27 outside chapter 2) among
it, is out of the corpus.

What counts as a reference. Every Admin Code title numbers its sections from 101, so a
number shaped like "27-2005" needs a section of three digits or more. It is a reference
after "§", "SECTION", "SEC." or a code's name, or before one ("ADM CODE", "HMC", "M/D LAW",
"RCNY"). Alone, it counts only for titles 26 to 28, as ECB writes them, so that "BETWEEN
48-62 INCHES" or a Queens house number ("28-15") is not one; a Queens number with a
three-digit house part ("27-125") would still read as a section. A bare number ("309",
"1008.1") needs a code's name: MDL or BC. In a list, a bare number takes the title of the
number before it, "27-2005, 2007" being AC 27-2005 and AC 27-2007, unless the list ends in
the Multiple Dwelling Law's name: then it is an MDL section. A list may repeat "§" between
its numbers, and the name at its end applies to all of them: "§238, § 309; § 107 (2) ( C)
MDL" is MDL 238, MDL 309 and MDL 107.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class Family(StrEnum):
    """The body of law a key belongs to."""

    HMC = "hmc"  # Admin Code 27-2001 to 27-2999: the Housing Maintenance Code
    AC28 = "ac28"  # Admin Code 28-101 to 28-399: title 28, chapters 1 to 3
    AC27_OTHER = "ac27_other"  # the rest of title 27: the 1968 Building Code and its kin
    AC28_OTHER = "ac28_other"  # title 28 from chapter 4 on
    AC_OTHER = "ac_other"  # every other Admin Code title
    AC_PRE1985 = "ac_pre1985"  # the numbering before the 1985 recodification ("D26-20.08")
    BC = "bc"
    MDL = "mdl"
    RCNY = "rcny"


IN_CORPUS: Final = frozenset({Family.HMC, Family.AC28})

_NUMBER = r"[0-9]+(?:\.[0-9]+)*"
# Every key find_sections can return. A key the corpus can hold also matches
# CORPUS_KEY_PATTERN; code_sections checks its keys against the same pattern.
KEY_PATTERN: Final = (
    r"AC (?:[0-9]{1,2}-[1-9][0-9]{2,}|[A-Z][0-9]{1,2}-[0-9]+)(?:\.[0-9]+)*"
    rf"|BC {_NUMBER}|MDL {_NUMBER}|RCNY (?:[0-9]{{1,2}} )?[0-9]+-{_NUMBER}"
)
CORPUS_KEY_PATTERN: Final = r"AC (?:27-2[0-9]{3}|28-[1-3][0-9]{2})(?:\.[0-9]+)*"

_KEY = re.compile(rf"(?:{KEY_PATTERN})")
_CORPUS_KEY = re.compile(CORPUS_KEY_PATTERN)

# Hyphens, en and em dashes, the minus sign: all become "-". NFKC has already turned
# no-break spaces into spaces, full-width characters into ASCII, and the no-break hyphen
# into U+2010.
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63"), "-")
# "SEC.28-301.1", "B.C.1008.1", "BC1018.1": a space before the number, so that it stands
# alone.
_GLUED = re.compile(r"\b(SECS?\.|A\.C\.|B\.C\.|M\.D\.L\.|BC|MDL|HMC)(?=[0-9§])")

_TITLED = r"[A-Z]?[0-9]{1,2}-[0-9]+(?:\.[0-9]+)*"
_BARE = r"[0-9]+(?:\.[0-9]+)*"
# A subdivision after a section: "(D)(1)(B&C)", "B(5)" as in "32-03B(5)", or "(2) ( C)" as
# HPD writes it. Dropped.
_SUBDIVISION = r"(?:[A-Z]?(?:\s*\(\s*[0-9A-Z&]{1,6}\s*\))+)?"
_ITEM = re.compile(rf"(?P<number>{_TITLED}|{_BARE}){_SUBDIVISION}")
# One or more numbers in a row: "27-2005, 27-2007", "53, 187, 231", "3314.1.1 & 27-1050.1",
# "§238, § 309; § 107 (2) ( C)". Not part of a longer token: "VIO23-01353", "#L088-042",
# "LL11/98", "12J", "5/10/2023". Nor a number cut short: "1008.1.8-27" is no BC 1008.1.
_SEPARATOR = r"\s*(?:,|;|&|\bAND\b)\s*(?:§+\s*)?"
_LIST = re.compile(
    rf"(?<![\w.\-/#])(?:{_TITLED}|{_BARE}){_SUBDIVISION}"
    rf"(?:{_SEPARATOR}(?:{_TITLED}|{_BARE}){_SUBDIVISION})*(?![\w\-]|\.[0-9])"
)
# What may stand just before a list: a code's name, then "§" or "SECTION".
_PREFIX = re.compile(
    r"(?:(?P<bc>\bBC|\bB\.C\.|\bBUILDING\s+CODE)"
    r"|(?P<mdl>\bMDL|\bM\.D\.L\.|\bM/D\s+LAW|\bMULTIPLE\s+DWELLING\s+LAW)"
    r"|(?P<ac>\bAC|\bA\.C\.|\bHMC|\bH\.M\.C\.|\bADM(?:IN(?:ISTRATIVE)?)?\.?\s*CODE|\bAD\.?\s*CODE))?"
    r"\s*(?P<marker>(?:\bSEC(?:TION)?S?\b\.?\s*)?§*)\s*\Z"
)
# What may stand just after one: a code's name, maybe after a comma ("§ 329, M/D LAW").
_SUFFIX = re.compile(
    r"\s*,?\s*(?:(?P<mdl>M/D\s+LAW|MDL\b|M\.D\.L\.|MULTIPLE\s+DWELLING\s+LAW)"
    r"|(?P<ac>HMC\b|H\.M\.C\.|ADM(?:IN(?:ISTRATIVE)?)?\.?\s*CODE|AD\.?\s*CODE|A\.C\.)"
    r"|(?P<rcny>RCNY\b|R\.C\.N\.Y\.))"
)
# A rule: "28 RCNY §25-171", "1 RCNY 101-07", "1RCNY 102-01", "RCNY 28 25-171",
# "R.C.N.Y. 32-03B(5)".
_RCNY = re.compile(
    r"(?:\b(?P<title>[0-9]{1,2})\s*)?(?<![A-Z])R\.?C\.?N\.?Y\.?\s*(?:(?P<title2>[0-9]{1,2})\s+)?"
    rf"(?:§+\s*)?(?P<section>[0-9]+-{_NUMBER}){_SUBDIVISION}"
)
# The titles whose sections ECB and DOB write with no "§" or code name in front.
_UNMARKED_TITLES = frozenset({"26", "27", "28"})
# Every Admin Code title numbers its sections from 101: three digits or more, as KEY_PATTERN.
_ADMIN_SECTION = re.compile(r"[1-9][0-9]{2,}(?:\.[0-9]+)*")
_PREFIX_WINDOW = 60


@dataclass(frozen=True, slots=True)
class SectionRef:
    key: str
    family: Family

    @property
    def in_corpus(self) -> bool:
        return self.family in IN_CORPUS


def normalise(text: str) -> str:
    """The text as the patterns read it: NFKC, every dash a hyphen, upper case."""
    return unicodedata.normalize("NFKC", text).translate(_DASHES).upper()


def is_key(text: str) -> bool:
    """Whether ``text`` is a canonical key, exactly."""
    return _KEY.fullmatch(text) is not None


def family(key: str) -> Family:
    """The body of law a canonical key belongs to. Raises ValueError for anything else."""
    if not is_key(key):
        msg = f"not a section key: {key!r}"
        raise ValueError(msg)
    code, _, rest = key.partition(" ")
    if code != "AC":
        return Family(code.lower())
    if _CORPUS_KEY.fullmatch(key):
        return Family.HMC if rest.startswith("27-") else Family.AC28
    title, _, _ = rest.partition("-")
    if not title.isdigit():
        return Family.AC_PRE1985
    return {"27": Family.AC27_OTHER, "28": Family.AC28_OTHER}.get(title, Family.AC_OTHER)


def _ref(key: str) -> SectionRef:
    return SectionRef(key, family(key))


def _surroundings(text: str, found: re.Match[str]) -> tuple[str | None, str | None, bool]:
    """The code named just before a list of numbers, the code named just after it, and
    whether "§" or "SECTION" marks it."""
    prefix = _PREFIX.search(text, max(0, found.start() - _PREFIX_WINDOW), found.start())
    suffix = _SUFFIX.match(text, found.end())
    before = next((name for name in ("bc", "mdl", "ac") if prefix and prefix.group(name)), None)
    after = next((name for name in ("mdl", "ac", "rcny") if suffix and suffix.group(name)), None)
    marked = bool(prefix and prefix.group("marker").strip())
    return before, after, marked


def _admin_section(title: str, section: str) -> bool:
    """Whether ``section`` can be a section of Admin Code ``title``: three digits or more,
    except in the numbering before 1985 ("D26-20.08")."""
    return not title.isdigit() or _ADMIN_SECTION.fullmatch(section) is not None


def _titled_key(number: str, after: str | None, strong: bool) -> tuple[str | None, str | None]:
    """The key for a number with a title ("27-2005"), and the title the bare numbers after
    it take: None when the number is not read as a section."""
    head, _, section = number.partition("-")
    if after == "rcny" and head.isdigit():
        return f"RCNY {number}", None
    if not _admin_section(head, section):
        return None, None
    if strong or head in _UNMARKED_TITLES:
        return f"AC {number}", head
    return None, None


def _bare_key(number: str, title: str | None, before: str | None, after: str | None) -> str | None:
    """The key for a number with no title ("2007", "309", "1008.1")."""
    if title is not None and after != "mdl":
        return f"AC {title}-{number}" if _admin_section(title, number) else None
    if before in ("bc", "mdl"):
        return f"{before.upper()} {number}"
    if after == "mdl":
        return f"MDL {number}"
    return None


def _list_refs(text: str, found: re.Match[str]) -> list[SectionRef]:
    """The references in one list of numbers, read with what stands around it."""
    before, after, marked = _surroundings(text, found)
    strong = marked or before is not None or after is not None
    refs: list[SectionRef] = []
    title: str | None = None  # the title of the last number in the list read as a section
    for item in _ITEM.finditer(found.group()):
        number = item.group("number")
        if "-" in number:
            key, title = _titled_key(number, after, strong)
        else:
            key = _bare_key(number, title, before, after)
        if key is not None:
            refs.append(_ref(key))
    return refs


def find_sections(text: str | None) -> list[SectionRef]:
    """Every section reference in ``text``, in order, each key once."""
    if not text:
        return []
    upper = _GLUED.sub(r"\1 ", normalise(text))
    found: list[tuple[int, SectionRef]] = []
    rules = list(_RCNY.finditer(upper))
    for rule in rules:
        title = rule.group("title") or rule.group("title2")
        section = rule.group("section")
        found.append(
            (rule.start(), _ref(f"RCNY {title} {section}" if title else f"RCNY {section}"))
        )
    # Blank the rules, so that their numbers are not read again as sections.
    for rule in rules:
        upper = upper[: rule.start()] + " " * (rule.end() - rule.start()) + upper[rule.end() :]
    for numbers in _LIST.finditer(upper):
        found.extend((numbers.start(), ref) for ref in _list_refs(upper, numbers))
    seen: set[str] = set()
    refs: list[SectionRef] = []
    for _, ref in sorted(found, key=lambda pair: pair[0]):
        if ref.key not in seen:
            seen.add(ref.key)
            refs.append(ref)
    return refs


def canonical_key(text: str) -> str | None:
    """The key of the one section ``text`` refers to; None for none or several.

    For a model's answer or a search query: "28-301.1", "§28-301.1" and "AC 28-301.1" are
    all AC 28-301.1.
    """
    refs = find_sections(text)
    return refs[0].key if len(refs) == 1 else None
