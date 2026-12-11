"""Load the Track 1 data the demo lots need, on an empty database: compose's ``demo-seed``.

A fresh clone has an empty database. Rather than the whole city (``make ingest-all``, an
hour online), this loads only the demo lots (``DEMO_BBLS``), in order:

1. ACRIS document control codes, if the table is empty (a small reference table, loaded
   whole, so its date is recorded);
2. a ``--bbl`` slice of Building Footprints and PLUTO for the lots PLUTO lacks (a slice
   records no source date, so those panels say "not loaded" honestly, and every other lot
   answers 404, as after a ``--limit`` run);
3. every per-lot dataset (``fetch_bbl``) for the lots without a successful fetch of each.

What is already there is not fetched again: on a loaded database the seed reads the
database only and exits without touching the network. It never fails ``docker compose
up``: with no network, a Socrata outage or the overall timeout it says why and exits 0
(``--strict`` exits 1 instead, for a manual check). The profile fetches anything missing
the first time it is opened online.

    python -m pipelines.demo_seed                     # the lots in DEMO_BBLS, or the default
    python -m pipelines.demo_seed --bbl 1008370012 --strict
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass

import httpx
from sqlalchemy import text

from app.clients.socrata import SocrataClient
from app.db import create_engine, create_sessionmaker
from app.errors import AppError
from app.fetchers.catalog import all_fetchers
from app.repositories.fetches import FetchRepository
from app.settings import Settings, get_settings
from pipelines import ingest_acris_codes, ingest_footprints, ingest_pluto
from pipelines.fetch_bbl import run_fetch
from pipelines.ingest_common import parse_bbls, run_bulk_ingest

logger = logging.getLogger(__name__)

# The demo building (55 W 35 St), the canary and the fallback demo (440 W 45 St).
DEFAULT_BBLS = ("1008370012", "1015590019", "1010540054")
DEFAULT_TIMEOUT_SECONDS = 600.0


@dataclass(frozen=True, slots=True)
class Missing:
    """What the database lacks for the demo lots."""

    acris_codes: bool
    pluto: tuple[str, ...]  # lots without a PLUTO row: footprints and PLUTO slices
    fetches: tuple[str, ...]  # lots without a successful fetch of every per-lot dataset

    @property
    def nothing(self) -> bool:
        return not (self.acris_codes or self.pluto or self.fetches)

    def describe(self) -> str:
        if self.nothing:
            return "nothing"
        parts = []
        if self.acris_codes:
            parts.append("ACRIS codes")
        if self.pluto:
            parts.append(f"PLUTO and footprints for {', '.join(self.pluto)}")
        if self.fetches:
            parts.append(f"per-lot datasets for {', '.join(self.fetches)}")
        return "; ".join(parts)


async def find_missing(settings: Settings, bbls: Sequence[str]) -> Missing:
    """Read the database only."""
    keys = [fetcher.fetch_key for fetcher in all_fetchers()]
    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine)() as session:
            codes = await session.scalar(text("SELECT EXISTS (SELECT 1 FROM acris_codes)"))
            found = await session.execute(
                text("SELECT bbl FROM pluto WHERE bbl = ANY(CAST(:bbls AS text[]))"),
                {"bbls": list(bbls)},
            )
            in_pluto = {str(row.bbl) for row in found}
            repository = FetchRepository(session)
            unfetched = []
            for bbl in bbls:
                records = await repository.get_many(bbl, keys)
                if any(
                    records.get(key) is None or records[key].last_success_at is None for key in keys
                ):
                    unfetched.append(bbl)
    finally:
        await engine.dispose()
    return Missing(
        acris_codes=not codes,
        pluto=tuple(bbl for bbl in bbls if bbl not in in_pluto),
        fetches=tuple(unfetched),
    )


async def _load(missing: Missing, settings: Settings, http: httpx.AsyncClient) -> list[str]:
    """Fetch what is missing; returns the steps that failed."""
    failed: list[str] = []
    if missing.acris_codes:
        code = await run_bulk_ingest(
            ingest_acris_codes.SPEC, dry_run=False, limit=None, http=http, settings=settings
        )
        if code != 0:
            failed.append("ACRIS codes")
    if missing.pluto:
        # Footprints first: the per-lot fetches look the lot's buildings up by BIN.
        code = await run_bulk_ingest(
            ingest_footprints.SPEC,
            dry_run=False,
            limit=None,
            http=http,
            settings=settings,
            bbls=missing.pluto,
        )
        if code != 0:
            failed.append("footprints")
        code = await ingest_pluto.run_ingest(
            dry_run=False, limit=None, http=http, settings=settings, bbls=missing.pluto
        )
        if code != 0:
            failed.append("PLUTO")
    for bbl in dict.fromkeys(missing.pluto + missing.fetches):
        outcomes = await run_fetch(bbl, dry_run=False, only=None, settings=settings, http=http)
        down = sorted(k for k, o in outcomes.items() if o.status.value == "unavailable")
        if down:
            failed.append(f"{bbl}: {', '.join(down)}")
    return failed


async def seed(
    bbls: Sequence[str],
    *,
    settings: Settings | None = None,
    http: httpx.AsyncClient | None = None,
    budget_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> bool:
    """Load what the demo lots lack. True when nothing is missing afterwards."""
    settings = settings or get_settings()
    missing = await find_missing(settings, bbls)
    if missing.nothing:
        logger.info("demo-seed: %s lot(s) already loaded; no network used", len(bbls))
        return True
    logger.info("demo-seed: missing %s", missing.describe())
    owns_client = http is None
    http = http or httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    try:
        try:
            # One cheap request first: with no network, say so at once instead of retrying.
            await SocrataClient(http, settings).get_view_metadata(ingest_pluto.SOCRATA_DATASET_ID)
        except AppError as error:
            logger.warning(
                "demo-seed: NYC Open Data is not reachable (%s); skipped. The profile "
                "fetches a lot the first time it is opened online.",
                type(error.__cause__).__name__ if error.__cause__ else error.code.value,
            )
            return False
        try:
            async with asyncio.timeout(budget_seconds):
                failed = await _load(missing, settings, http)
        except TimeoutError:
            logger.warning("demo-seed: stopped after %.0f s; what loaded is kept", budget_seconds)
            failed = ["timeout"]
    finally:
        if owns_client:
            await http.aclose()
    left = await find_missing(settings, bbls)
    if failed:
        logger.warning("demo-seed: failed steps: %s", "; ".join(failed))
    logger.info("demo-seed: done; still missing: %s", left.describe())
    return left.nothing


def demo_bbls(raw: str | None) -> tuple[str, ...]:
    """``DEMO_BBLS`` (comma- or space-separated), or the default lots when unset or blank."""
    values = [v for v in (raw or "").replace(",", " ").split() if v]
    return parse_bbls(values) if values else DEFAULT_BBLS


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipelines.demo_seed",
        description="Load the Track 1 data the demo lots need, skipping what is there",
    )
    parser.add_argument(
        "--bbl",
        action="append",
        metavar="BBL",
        help="A lot to seed (repeatable); default: DEMO_BBLS, else the three demo lots",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=f"Stop fetching after this long (default: {DEFAULT_TIMEOUT_SECONDS:.0f})",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 when something is still missing (default: always exit 0)",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    args = _build_parser().parse_args(argv)
    try:
        bbls = parse_bbls(args.bbl) if args.bbl else demo_bbls(os.environ.get("DEMO_BBLS"))
    except ValueError as exc:
        print(f"demo-seed: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    if args.timeout <= 0:
        print("--timeout must be > 0", file=sys.stderr)
        raise SystemExit(2)
    complete = asyncio.run(seed(bbls, budget_seconds=args.timeout))
    raise SystemExit(1 if args.strict and not complete else 0)


if __name__ == "__main__":
    main()
