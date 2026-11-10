"""Every per-lot fetcher, in the order sections appear in the profile.

Filled in as each source lands (violations, permits, then ACRIS). Both the API and
``pipelines/fetch_bbl.py`` take their fetchers from here, so they cannot drift apart.
"""

from app.fetchers.permits import PERMIT_FETCHERS
from app.fetchers.violations import VIOLATION_FETCHERS
from app.services.lot_fetch import LotFetcher


def all_fetchers() -> list[LotFetcher]:
    return [*PERMIT_FETCHERS, *VIOLATION_FETCHERS]
