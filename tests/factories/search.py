from typing import Any

from app.schemas.search import SearchResult

CANARY_BBL = "1015590019"
CANARY_BIN = "1048300"


def make_search_result(**overrides: Any) -> SearchResult:
    data: dict[str, Any] = {
        "bbl": CANARY_BBL,
        "bin": CANARY_BIN,
        "label": "1 East 79 Street, Manhattan, New York, NY, USA",
        "confidence": 1.0,
    }
    return SearchResult.model_validate({**data, **overrides})
