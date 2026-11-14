"""Fetch every per-lot dataset for one BBL: the ingestion job for per-lot sources.

Runs the same ``refresh_lot`` the API runs on a profile request, so a lot can be loaded
(or checked) ahead of time. Defaults to ``--dry-run``: fetch and map, print counts, write
nothing. ``--no-dry-run`` writes, always refetching (``--force`` is implied).

    python -m pipelines.fetch_bbl --bbl 1015590019
    python -m pipelines.fetch_bbl --bbl 1015590019 --no-dry-run --only hpd_violations
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

import httpx

from app.clients.socrata import SocrataClient
from app.db import create_engine, create_sessionmaker
from app.fetchers.base import Lot
from app.fetchers.catalog import all_fetchers
from app.identity import normalise_bbl_string
from app.repositories.identity import IdentityRepository
from app.services.lot_fetch import FetchOutcome, refresh_lot
from app.settings import Settings, get_settings

logger = logging.getLogger(__name__)


async def run_fetch(
    bbl: str,
    *,
    dry_run: bool,
    only: list[str] | None,
    settings: Settings | None = None,
    http: httpx.AsyncClient | None = None,
) -> dict[str, FetchOutcome]:
    settings = settings or get_settings()
    fetchers = all_fetchers()
    if only:
        unknown = set(only) - {f.fetch_key for f in fetchers}
        if unknown:
            msg = f"unknown fetch key(s): {', '.join(sorted(unknown))}"
            raise ValueError(msg)
        fetchers = [f for f in fetchers if f.fetch_key in only]
    if not dry_run:
        logger.info(
            "fetch_bbl will write to postgres db=%s host=%s port=%s",
            settings.postgres_db,
            settings.postgres_host,
            settings.postgres_port,
        )
    owns_client = http is None
    http = http or httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine)() as session:
            bins = tuple(await IdentityRepository(session).bins_for_bbl(bbl))
            await session.commit()
            return await refresh_lot(
                session,
                SocrataClient(http, settings),
                Lot(bbl=bbl, bins=bins),
                fetchers,
                force=True,
                dry_run=dry_run,
            )
    finally:
        await engine.dispose()
        if owns_client:
            await http.aclose()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch every per-lot dataset for one BBL")
    parser.add_argument("--bbl", required=True, help="10-digit BBL, e.g. 1015590019")
    parser.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Fetch and map without writing (default: true)",
    )
    parser.add_argument(
        "--only", action="append", metavar="FETCH_KEY", help="Limit to these fetch keys"
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    args = _build_parser().parse_args(argv)
    try:
        bbl = normalise_bbl_string(args.bbl)
    except ValueError as exc:
        print(f"--bbl: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    try:
        outcomes = asyncio.run(run_fetch(bbl, dry_run=args.dry_run, only=args.only))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc
    if not outcomes:
        logger.warning("no per-lot fetchers are registered yet")
    for outcome in outcomes.values():
        logger.info(
            "fetch_bbl bbl=%s fetch_key=%s status=%s rows=%s source_as_of=%s error=%s",
            bbl,
            outcome.fetch_key,
            outcome.status.value,
            outcome.row_count,
            outcome.source_as_of.isoformat() if outcome.source_as_of else "unknown",
            outcome.error or "-",
        )
    failed = any(o.status.value == "unavailable" for o in outcomes.values())
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
