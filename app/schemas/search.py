from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.property import BIN_DESCRIPTION, Bbl, Bin

SearchQuery = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class SearchResult(BaseModel):
    bbl: Bbl = Field(
        description="Tax lot ID: borough (1 digit) + block (5 digits) + lot (4 digits).",
        examples=["1015590019"],
    )
    bin: Bin | None = Field(
        description=BIN_DESCRIPTION + " Null for vacant lots or when GeoSearch returns only "
        "a placeholder BIN.",
        examples=["1048300"],
    )
    label: str = Field(
        description="Display label for the matched address.",
        examples=["1 East 79 Street, Manhattan, New York, NY, USA"],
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
