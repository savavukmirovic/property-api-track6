from typing import Any

from app.canary import CANARY_BBL, CANARY_BIN, CANARY_LABEL
from app.schemas.search import SearchResult


def make_search_result(**overrides: Any) -> SearchResult:
    data: dict[str, Any] = {
        "bbl": CANARY_BBL,
        "bin": CANARY_BIN,
        "label": CANARY_LABEL,
        "confidence": 1.0,
    }
    return SearchResult.model_validate({**data, **overrides})
