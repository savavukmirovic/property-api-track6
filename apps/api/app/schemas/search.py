from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.canary import CANARY_BBL, CANARY_BIN, CANARY_LABEL
from app.schemas.property import BIN_DESCRIPTION, Bbl, Bin

SearchQuery = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class SearchResult(BaseModel):
    bbl: Bbl = Field(
        description="Tax lot ID: borough (1 digit) + block (5 digits) + lot (4 digits).",
        examples=[CANARY_BBL],
    )
    bin: Bin | None = Field(
        description=BIN_DESCRIPTION + " Null for vacant lots or when GeoSearch returns only "
        "a placeholder BIN.",
        examples=[CANARY_BIN],
    )
    label: str = Field(
        description="Display label for the matched address.",
        examples=[CANARY_LABEL],
    )
    confidence: float = Field(
        ge=0,
        le=1,
        description="Match confidence from 0 to 1, as reported by NYC GeoSearch.",
        examples=[1.0],
    )


class SearchResponse(BaseModel):
    results: list[SearchResult] = Field(
        description="Matches, best first. Empty when nothing matched."
    )
