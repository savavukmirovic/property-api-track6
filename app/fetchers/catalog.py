"""Every per-lot fetcher, in the order sections appear in the profile.

Filled in as each source lands (violations, permits, ACRIS). Both the API and
``pipelines/fetch_bbl.py`` take their fetchers from here, so they cannot drift apart.
"""

from app.services.lot_fetch import LotFetcher


def all_fetchers() -> list[LotFetcher]:
    return []
