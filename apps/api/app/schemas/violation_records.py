"""A lot's cached violation records, as the Track 6 agents read them."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from app.canary import CANARY_BBL, CANARY_BIN
from app.schemas.property import BIN_DESCRIPTION, Bbl, Bin, SourceStatus, ViolationStatus


class ViolationSource(StrEnum):
    """The system a violation was issued in. A violation ID is unique only within its
    source: dob_bis (DOB BIS), dob_now (DOB NOW Safety), ecb (ECB/OATH), hpd (HPD)."""

    DOB_BIS = "dob_bis"
    DOB_NOW = "dob_now"
    ECB = "ecb"
    HPD = "hpd"


class ViolationRecord(BaseModel):
    source: ViolationSource = Field(description="The system the violation was issued in.")
    violation_id: str = Field(
        description="Violation number in its source: DOB BIS or DOB NOW Safety number, ECB "
        "violation number, or HPD violation ID. Unique only together with source.",
        examples=["39085947L"],
    )
    bin: Bin | None = Field(description=BIN_DESCRIPTION, examples=[CANARY_BIN])
    issued_date: date | None = Field(
        description="Date the violation was issued. Null when the source date is missing or "
        "malformed.",
        examples=["2024-03-18"],
    )
    status: ViolationStatus | None = Field(
        description="Normalised open/closed status. Null when the source cannot tell."
    )
    description: str | None = Field(
        description="The source's description, whitespace collapsed: HPD's NOV description, "
        "DOB NOW's remarks, ECB's violation description, DOB BIS's description."
    )
    violation_type: str | None = Field(
        description="DOB BIS and DOB NOW only: the violation type as DOB writes it. Null for "
        "other sources.",
        examples=["C-CONSTRUCTION"],
    )
    violation_class: Literal["A", "B", "C", "I"] | None = Field(
        description="HPD only: hazard class (A non-hazardous, B hazardous, C immediately "
        "hazardous, I information order). Null for other sources.",
        examples=["B"],
    )
    penalty_imposed: Decimal | None = Field(
        description="ECB only: penalty imposed, as a decimal string. Null for other sources.",
        examples=["2500.00"],
    )
    balance_due: Decimal | None = Field(
        description="ECB only: unpaid penalty balance, as a decimal string. Null for other "
        "sources.",
        examples=["0.00"],
    )
    law_texts: list[str] = Field(
        description="ECB only: each section_law_description field, in order, trimmed but "
        "otherwise as ECB writes it: the section of law, a run of spaces, then its title. "
        "Empty for other sources.",
        examples=[["27-127                    FAILURE TO MAINTAIN BOILER (B)"]],
    )
    ecb_violation_number: str | None = Field(
        description="DOB BIS only: the ECB violation that DOB filed for this one, when DOB "
        "names it. The same violation then appears twice, once per source. Null otherwise.",
        examples=["39085947L"],
    )


class SourceSnapshot(BaseModel):
    source: ViolationSource = Field(description="The source this entry describes.")
    status: SourceStatus = Field(
        description="ok: the last fetch of this lot from the source succeeded. unavailable: "
        "it failed, or the source was never fetched for this lot. Records from an older "
        "success are still returned."
    )
    as_of: datetime | None = Field(
        description="When this lot was last fetched from the source successfully "
        "(bbl_fetches.last_success_at). The records are what the source said then. Null "
        "when no fetch has succeeded.",
        examples=["2026-12-10T14:03:11Z"],
    )
    source_as_of: datetime | None = Field(
        description="When the source dataset itself was last updated, as Socrata reported "
        "at that fetch. Null when unknown.",
        examples=["2026-12-10T06:00:00Z"],
    )
    stale: bool = Field(
        description="True when the records may no longer match the source: the last fetch "
        "failed, none has succeeded, or the last success is older than the source's cache "
        "TTL (one day for violations). This endpoint never refetches."
    )


class ViolationRecords(BaseModel):
    bbl: Bbl = Field(description="10-digit BBL of the lot.", examples=[CANARY_BBL])
    read_at: datetime = Field(
        description="When the API read the snapshot; stale is computed against this time.",
        examples=["2026-12-11T09:30:00Z"],
    )
    sources: list[SourceSnapshot] = Field(
        description="One entry per source, in the order dob_bis, dob_now, ecb, hpd."
    )
    records: list[ViolationRecord] = Field(
        description="Every violation cached for the lot, open and closed, from one "
        "consistent snapshot: by source in the order of sources[], then newest first "
        "(undated last), then by ID. Not paginated, so that the list is one snapshot; a "
        "fetch stores at most 50,000 rows per lot and source."
    )
