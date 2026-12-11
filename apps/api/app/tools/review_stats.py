"""``python -m app.tools.review_stats``: what reviewers decided (``make review-stats``).

Reports reviewed and their decisions, findings accepted and rejected, and the rejections
by the rubric's criteria (R1 to R4). Each count is split between first drafts (a report
that supersedes none) and drafts asked for again after a review (one that supersedes an
earlier report), to show whether a new draft fixes what the last one got wrong. It
prints counts only, never a reviewer, a comment or report text, then one ``eval-json:``
line.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import begin_snapshot, create_engine, create_sessionmaker
from app.schemas.corrective_actions import Criterion
from app.settings import get_settings

GENERATIONS = ("first", "again")

_REPORTS = text(
    """
    SELECT CASE WHEN r.supersedes_report_id IS NULL THEN 'first' ELSE 'again' END AS generation,
           coalesce(v.decision, 'awaiting_review') AS state, count(*) AS n
    FROM corrective_action_reports AS r
    LEFT JOIN corrective_action_reviews AS v ON v.report_id = r.id
    GROUP BY 1, 2
    """
)
_FINDINGS = text(
    """
    SELECT CASE WHEN r.supersedes_report_id IS NULL THEN 'first' ELSE 'again' END AS generation,
           f.decision, count(*) AS n
    FROM corrective_action_finding_reviews AS f
    JOIN corrective_action_reports AS r ON r.id = f.report_id
    GROUP BY 1, 2
    """
)
_CRITERIA = text(
    """
    SELECT CASE WHEN r.supersedes_report_id IS NULL THEN 'first' ELSE 'again' END AS generation,
           c.criterion, count(*) AS n
    FROM corrective_action_finding_reviews AS f
    JOIN corrective_action_reports AS r ON r.id = f.report_id
    CROSS JOIN LATERAL unnest(f.criteria) AS c(criterion)
    GROUP BY 1, 2
    """
)


def _empty() -> dict[str, dict[str, int]]:
    return {generation: {} for generation in GENERATIONS}


@dataclass
class ReviewStats:
    """Counts per generation (``first``, ``again``)."""

    reports: dict[str, dict[str, int]] = field(default_factory=_empty)
    findings: dict[str, dict[str, int]] = field(default_factory=_empty)
    criteria: dict[str, dict[str, int]] = field(default_factory=_empty)

    def lines(self) -> list[str]:
        said = []
        for generation in GENERATIONS:
            reports, findings = self.reports[generation], self.findings[generation]
            criteria = self.criteria[generation]
            said.append(
                f"review-stats: {generation} drafts: {sum(reports.values())} reports "
                f"(approved {reports.get('approved', 0)}, rejected {reports.get('rejected', 0)}, "
                f"awaiting review {reports.get('awaiting_review', 0)}); findings accepted "
                f"{findings.get('accepted', 0)}, rejected {findings.get('rejected', 0)}; "
                "rejections by criterion "
                + ", ".join(f"{c.value} {criteria.get(c.value, 0)}" for c in Criterion)
            )
        return said


async def review_stats(session: AsyncSession) -> ReviewStats:
    await begin_snapshot(session)
    stats = ReviewStats()
    for statement, into in (
        (_REPORTS, stats.reports),
        (_FINDINGS, stats.findings),
        (_CRITERIA, stats.criteria),
    ):
        for generation, key, count in await session.execute(statement):
            into[str(generation)][str(key)] = int(count)
    return stats


async def _main() -> ReviewStats:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            return await review_stats(session)
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="python -m app.tools.review_stats",
        description="Count reviewers' decisions, by criterion, for first and repeated drafts.",
    ).parse_args(argv)
    stats = asyncio.run(_main())
    for line in stats.lines():
        print(line)
    print("eval-json: " + json.dumps(asdict(stats), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
