"""Assemble a property profile from PLUTO, the per-lot caches and the risk score.

A section is ``None`` when its source is unavailable (or does not cover the lot) and ``[]``
when the source answered with nothing. A section is only read when every fetch behind it
reported ``ok``; otherwise it is served as ``None`` even if stale rows are still stored.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import SocrataClient
from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY
from app.errors import AppError
from app.fetchers.base import Lot
from app.fetchers.catalog import all_fetchers
from app.identity import is_condo_billing_lot
from app.profile.sources import build_sources, bulk_payload_as_of
from app.repositories.acris import AcrisRepository
from app.repositories.identity import IdentityRepository
from app.repositories.permits import PermitsRepository
from app.repositories.property import PlutoLot, PropertyRepository
from app.repositories.violations import ViolationsRepository
from app.schemas.errors import ErrorCode
from app.schemas.property import (
    Borough,
    Dataset,
    Ownership,
    PropertyProfile,
    Sale,
    SourceStatus,
    Violations,
    Zoning,
)
from app.services.lot_fetch import FetchOutcome, refresh_lot
from app.services.risk import compute_risk

_BOROUGH_BY_DIGIT = {
    "1": Borough.MANHATTAN,
    "2": Borough.BRONX,
    "3": Borough.BROOKLYN,
    "4": Borough.QUEENS,
    "5": Borough.STATEN_ISLAND,
}

_ACRIS_KEY = Dataset.ACRIS_LEGALS.value
_PERMIT_KEYS = (Dataset.DOB_PERMITS_BIS.value, Dataset.DOB_PERMITS_NOW.value)
_DOB_VIOLATION_KEYS = (Dataset.DOB_VIOLATIONS.value, DOB_SAFETY_VIOLATIONS_KEY)
_ECB_KEY = Dataset.ECB_VIOLATIONS.value
_HPD_KEY = Dataset.HPD_VIOLATIONS.value


def _all_ok(outcomes: Mapping[str, FetchOutcome], *keys: str) -> bool:
    """True when every fetch key has an outcome and each one is ``ok``."""
    for key in keys:
        outcome = outcomes.get(key)
        if outcome is None or outcome.status is not SourceStatus.OK:
            return False
    return True


def _zoning(lot: PlutoLot) -> Zoning:
    far_limits = [v for v in (lot.residfar, lot.commfar, lot.facilfar) if v is not None]
    return Zoning(
        district=lot.zonedist1,
        overlay=lot.overlay1,
        far_built=lot.builtfar,
        far_max=max(far_limits) if far_limits else None,
    )


def _ownership(
    bbl: str, lot: PlutoLot, sales: Sequence[Sale] | None, pluto_as_of: date | None
) -> Ownership | None:
    """ACRIS grantees of the newest whole-lot sale, else PLUTO's owner, else None.

    ACRIS is only trusted off a condo billing lot (its sales there are unit sales) and for
    a sale that is dated, names a grantee and transferred the whole lot (``percent_trans``
    null or 100).
    """
    if sales and not is_condo_billing_lot(bbl, condono=lot.condono):
        eligible = [
            (sale.document_date, sale)
            for sale in sales
            if sale.document_date is not None
            and sale.grantees
            and (sale.percent_trans is None or sale.percent_trans == 100)
        ]
        if eligible:
            as_of, sale = max(eligible, key=lambda pair: pair[0])
            return Ownership(
                source=Dataset.ACRIS_PARTIES,
                name="; ".join(grantee.name for grantee in sale.grantees),
                as_of=as_of,
            )
    owner = (lot.ownername or "").strip()
    if owner and pluto_as_of is not None:
        return Ownership(source=Dataset.PLUTO, name=owner, as_of=pluto_as_of)
    return None


async def _build_profile(
    session: AsyncSession, socrata: SocrataClient, bbl: str
) -> PropertyProfile:
    property_repo = PropertyRepository(session)
    # An empty table makes every BBL look absent; say "not loaded" rather than "not found".
    if not await property_repo.pluto_loaded():
        raise AppError(
            ErrorCode.DATA_NOT_LOADED,
            "PLUTO has not been loaded. Run `make ingest-pluto` to load it.",
        )
    lot = await property_repo.get_lot(bbl)
    if lot is None:
        raise AppError(ErrorCode.NOT_FOUND, f"No property found for BBL {bbl}")

    bins = await IdentityRepository(session).bins_for_bbl(bbl)
    bulk_as_of = await property_repo.bulk_as_of()
    acris = AcrisRepository(session)
    codes_loaded = await acris.codes_loaded()
    # refresh_lot opens its own writes on this session; end the read transaction first.
    await session.commit()

    outcomes = await refresh_lot(
        session, socrata, Lot(bbl, tuple(bins), lot.condono), all_fetchers()
    )

    sales = await acris.sales(bbl) if codes_loaded and _all_ok(outcomes, _ACRIS_KEY) else None
    permits = (
        await PermitsRepository(session).for_lot(bbl) if _all_ok(outcomes, *_PERMIT_KEYS) else None
    )
    violations_repo = ViolationsRepository(session)
    violations = Violations(
        dob=await violations_repo.dob(bbl) if _all_ok(outcomes, *_DOB_VIOLATION_KEYS) else None,
        ecb=await violations_repo.ecb(bbl) if _all_ok(outcomes, _ECB_KEY) else None,
        hpd=await violations_repo.hpd(bbl) if _all_ok(outcomes, _HPD_KEY) else None,
    )

    pluto_as_of = bulk_payload_as_of(bulk_as_of.get(Dataset.PLUTO.value))
    return PropertyProfile(
        bbl=bbl,
        bin_list=bins,
        address=lot.address,
        borough=_BOROUGH_BY_DIGIT[bbl[0]],
        zoning=_zoning(lot),
        ownership=_ownership(bbl, lot, sales, pluto_as_of),
        sales=sales,
        permits=permits,
        violations=violations,
        risk=compute_risk(violations, datetime.now(UTC).date()),
        sources=build_sources(bulk_as_of, outcomes, codes_loaded),
    )


async def get_property_profile(
    session: AsyncSession, socrata: SocrataClient, bbl: str
) -> PropertyProfile:
    try:
        return await _build_profile(session, socrata, bbl)
    except SQLAlchemyError as exc:
        raise AppError(ErrorCode.DB_UNAVAILABLE, "Database is not reachable or not ready") from exc
