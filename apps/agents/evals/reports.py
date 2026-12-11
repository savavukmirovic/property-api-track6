"""``python -m evals.reports``: does every stored report still hold up (``make eval-reports``)?

For each report, from one read-only snapshot, it checks what the database cannot:

- every finding's evidence is at least eight words found verbatim in the report's own
  copy of the section text, as check 5 reads it;
- every section the corrective action names is its own, one its text names, or a key in
  the corpus (check 6);
- the report's own copy still matches the corpus: when the section's stored text is the
  same, the evidence lands on the page the finding gives. A section whose text changed
  since (a new edition) is counted, not a problem: the report keeps what it cited;
- its inputs are its findings and its violations left out, each once.

It prints one line per report and a total, then ``eval-json:`` lines; never a
violation's or a section's text. It exits 1 when any problem is found.
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import Connection, Row, create_engine, text

from agents import checks
from agents.checks import CheckError, StoredSection
from agents.settings import Settings

_REPORTS: Final = text(
    """
    SELECT r.id, r.bbl,
           (SELECT count(*) FROM corrective_action_inputs AS i WHERE i.report_id = r.id),
           (SELECT count(*) FROM corrective_action_inputs AS i
            WHERE i.report_id = r.id AND i.outcome = 'not_analysed')
    FROM corrective_action_reports AS r ORDER BY r.id
    """
)
_FINDINGS: Final = text(
    """
    SELECT f.id, f.report_id, f.code_section, f.section_title, f.section_text, f.edition,
           f.page, f.evidence, f.source_url, f.source_as_of, f.corrective_action
    FROM corrective_action_findings AS f ORDER BY f.report_id, f.id
    """
)


@dataclass
class ReportCheck:
    report_id: int
    bbl: str
    inputs: int
    not_analysed: int
    findings: int = 0
    problems: Counter[str] = field(default_factory=Counter)
    changed_since: int = 0

    def line(self) -> str:
        problems = ", ".join(f"{code} {n}" for code, n in sorted(self.problems.items()))
        return (
            f"eval-reports: report {self.report_id} ({self.bbl}): {self.findings} findings, "
            f"{self.not_analysed} not analysed, {self.changed_since} cited sections changed "
            f"since; problems: {problems or 'none'}"
        )


def check_finding(
    row: Row[Any],
    corpus: dict[str, StoredSection],
    known: Callable[[Iterable[str]], set[str]],
) -> tuple[list[str], bool]:
    """A finding's problems as codes, and whether its section changed since."""
    own = StoredSection(
        key=row.code_section,
        title=row.section_title,
        text=row.section_text,
        page_start=row.page,
        page_breaks=(),
        edition=row.edition,
        url=row.source_url,
        as_of=row.source_as_of,
        in_force=True,
    )
    problems: list[str] = []
    try:
        quoted = checks.quote(row.evidence, own)
        if quoted.text != row.evidence:
            problems.append(checks.Refusal.EVIDENCE_NOT_VERBATIM.value)
    except CheckError as error:
        problems.append(error.refusal.value)
    try:
        checks.references(row.corrective_action, own, known)
    except CheckError as error:
        problems.append(error.refusal.value)
    stored = corpus.get(own.key)
    if stored is None:
        problems.append(checks.Refusal.SECTION_NOT_IN_CORPUS.value)
        return problems, True
    if stored.text != own.text:
        return problems, True
    try:
        if checks.quote(row.evidence, stored).page != own.page_start:
            problems.append(checks.Refusal.WRONG_PAGE.value)
    except CheckError:
        pass  # counted above, against the report's own copy
    return problems, False


def evaluate(connection: Connection) -> list[ReportCheck]:
    reports = {
        report_id: ReportCheck(report_id, bbl, int(inputs), int(left))
        for report_id, bbl, inputs, left in connection.execute(_REPORTS)
    }
    rows = list(connection.execute(_FINDINGS))
    corpus = checks.read_sections(connection, {row.code_section for row in rows})
    known = checks.known_keys(connection)
    for row in rows:
        report = reports[row.report_id]
        report.findings += 1
        problems, changed = check_finding(row, corpus, known)
        report.problems.update(problems)
        report.changed_since += int(changed)
    for report in reports.values():
        if report.findings + report.not_analysed != report.inputs:
            report.problems["inputs_not_findings_and_not_analysed"] += 1
    return list(reports.values())


def json_lines(reports: Sequence[ReportCheck]) -> list[str]:
    return [
        json.dumps(
            {
                "report": r.report_id,
                "bbl": r.bbl,
                "findings": r.findings,
                "not_analysed": r.not_analysed,
                "changed_since": r.changed_since,
                "problems": dict(sorted(r.problems.items())),
            },
            sort_keys=True,
        )
        for r in reports
    ]


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="python -m evals.reports",
        description="Check every stored corrective-action report against its own citations.",
    ).parse_args(argv)
    settings = Settings()
    engine = create_engine(settings.database_url, hide_parameters=True)
    try:
        with engine.connect().execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        ) as connection:
            reports = evaluate(connection)
    finally:
        engine.dispose()
    if not reports:
        print("eval-reports: no reports stored yet: nothing to check")
        return 0
    for report in reports:
        print(report.line())
    total = sum(sum(r.problems.values()) for r in reports)
    findings = sum(r.findings for r in reports)
    print(f"eval-reports: {len(reports)} reports, {findings} findings, {total} problems")
    for line in json_lines(reports):
        print(f"eval-json: {line}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
