"""Every per-lot fetcher, in the order sections appear in the profile.

Both the API and ``pipelines/fetch_bbl.py`` take their fetchers from here, so they cannot
drift apart.
"""

from app.fetchers.acris import ACRIS_FETCHER
from app.fetchers.permits import PERMIT_FETCHERS
from app.fetchers.violations import VIOLATION_FETCHERS
from app.services.lot_fetch import LotFetcher


def all_fetchers() -> list[LotFetcher]:
    return [ACRIS_FETCHER, *PERMIT_FETCHERS, *VIOLATION_FETCHERS]
