"""``python -m app.tools.export_report BBL``: the lot's approved report as JSON
(``make export-report``).

It prints the public answer, exactly as ``GET /properties/{bbl}/corrective-actions``
serves it: the last approved report with its accepted findings, coverage, disclosure and
freshness. No reviewer's subject or comment, no rejected finding, run or worker. It is
the handover's evidence of an approved report. Exits 1 when nothing is approved.
"""

import argparse
import asyncio
import re
import sys
from collections.abc import Sequence

from app.db import create_engine, create_sessionmaker
from app.schemas.corrective_actions import CorrectiveActionsPublic
from app.services.corrective_actions import get_public
from app.settings import get_settings

BBL = re.compile(r"^[1-5]\d{9}$")


async def export(bbl: str) -> CorrectiveActionsPublic:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            return await get_public(session, bbl)
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.tools.export_report",
        description="Print a lot's approved corrective-action report, as the public API serves it.",
    )
    parser.add_argument("bbl", help="the lot's 10-digit BBL")
    args = parser.parse_args(argv)
    if not BBL.fullmatch(args.bbl):
        parser.error(f"not a BBL: {args.bbl!r}")
    answer = asyncio.run(export(args.bbl))
    if answer.report is None:
        print(f"export-report: no approved report for {args.bbl}", file=sys.stderr)
        return 1
    print(answer.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
