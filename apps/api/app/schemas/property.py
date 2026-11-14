from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.canary import CANARY_ADDRESS, CANARY_BBL, CANARY_BIN

Bbl = Annotated[str, StringConstraints(pattern=r"^[1-5][0-9]{9}$")]
Bin = Annotated[str, StringConstraints(pattern=r"^[1-5][0-9]{6}$")]

BIN_DESCRIPTION = (
    "Building ID, 7 digits, first digit is the borough. "
    "Placeholder BINs (1000000 ... 5000000) are never returned."
)


class Borough(StrEnum):
    """Borough of the lot, derived from the first digit of the BBL (1 = manhattan ... 5 =
    staten_island)."""

    MANHATTAN = "manhattan"
    BRONX = "bronx"
    BROOKLYN = "brooklyn"
    QUEENS = "queens"
    STATEN_ISLAND = "staten_island"


_BOROUGH_BY_DIGIT = {
    "1": Borough.MANHATTAN,
    "2": Borough.BRONX,
    "3": Borough.BROOKLYN,
    "4": Borough.QUEENS,
    "5": Borough.STATEN_ISLAND,
}


class Dataset(StrEnum):
    """An upstream NYC Open Data dataset behind a profile. Every profile lists each member
    exactly once in sources[], in this order. dob_violations covers two Socrata datasets
    (DOB BIS and DOB NOW Safety)."""

    PLUTO = "pluto"
    BUILDING_FOOTPRINTS = "building_footprints"
    ACRIS_LEGALS = "acris_legals"
    ACRIS_MASTER = "acris_master"
    ACRIS_PARTIES = "acris_parties"
    ACRIS_CODES = "acris_codes"
    DOB_VIOLATIONS = "dob_violations"
    ECB_VIOLATIONS = "ecb_violations"
    HPD_VIOLATIONS = "hpd_violations"
    DOB_PERMITS_BIS = "dob_permits_bis"
    DOB_PERMITS_NOW = "dob_permits_now"


class SourceStatus(StrEnum):
    """Whether a dataset's data is in the profile: ok, unavailable (failed or not loaded) or
    not_covered (no data by design; reserved, the API does not emit it today)."""

    OK = "ok"
    UNAVAILABLE = "unavailable"
    NOT_COVERED = "not_covered"


class RiskBand(StrEnum):
    """Risk band: low (score 0-24), medium (25-59), high (60-100), or unknown when a
    violation source is unavailable and no score can be given (score is then 0)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class ViolationStatus(StrEnum):
    """Normalised violation state. A violation whose source state is ambiguous is null, not
    open or closed."""

    OPEN = "open"
    CLOSED = "closed"


class PermitSource(StrEnum):
    """DOB permit system: bis (legacy, until about 2016-2019) or dob_now (DOB NOW: Build)."""

    BIS = "bis"
    DOB_NOW = "dob_now"


class Zoning(BaseModel):
    district: str | None = Field(
        description="Base zoning district (PLUTO zonedist1). May be a non-district value "
        "such as PARK.",
        examples=["R10A"],
    )
    overlay: str | None = Field(
        description="Commercial overlay on a residential district (PLUTO overlay1). "
        "Null when the lot has no overlay.",
        examples=["C1-5"],
    )
    far_built: float | None = Field(
        ge=0,
        description="Floor area ratio actually built (PLUTO builtfar), a JSON number "
        "(floating point; a ratio, not money).",
        examples=[8.92],
    )
    far_max: float | None = Field(
        ge=0,
        description="Maximum floor area ratio zoning allows. Derived from PLUTO's "
        "residential, commercial and community facility FAR columns (the largest non-null "
        "one), not read directly. A JSON number (floating point).",
        examples=[10.0],
    )


class Ownership(BaseModel):
    source: Dataset = Field(
        description="Dataset the owner name came from: PLUTO ownername, or the grantee "
        "of the latest ACRIS conveyance.",
        examples=["acris_parties"],
    )
    name: str = Field(description="Owner of record.", examples=["NEW IG 79TH LLC"])
    as_of: date = Field(
        description="Date this ownership fact is valid from: the document date of the deed "
        "(ACRIS), or the as-of date of the PLUTO load (PLUTO), which can be months old.",
        examples=["2024-04-10"],
    )


class Party(BaseModel):
    name: str = Field(description="Party name as recorded in ACRIS.", examples=["OLD OWNER LLC"])


class Sale(BaseModel):
    document_id: str = Field(
        description="ACRIS document ID. One deed can cover many lots.",
        examples=["2024041500123001"],
    )
    doc_type: str = Field(
        description="ACRIS document type, resolved through the ACRIS Codes table.",
        examples=["DEED"],
    )
    class_code_description: str = Field(
        description="ACRIS document class. Sales are documents of class DEEDS AND OTHER "
        "CONVEYANCES, plus entire-lot transfer-tax returns (doc_type RPTT, RETT or RPTT&RET, "
        "class OTHER DOCUMENTS) with an amount and no deed recorded the same day, such as an "
        "entity-interest transfer. Mortgages are never sales.",
        examples=["DEEDS AND OTHER CONVEYANCES"],
    )
    document_date: date | None = Field(
        description="Document date. Null when the source date is malformed or outside "
        "1900 to one year from today.",
        examples=["2024-04-10"],
    )
    amount: Decimal | None = Field(
        description="Consideration paid, serialised as a decimal string. 0 is a real value "
        "(nominal transfer); null means the source omitted it.",
        examples=["18500000.00"],
    )
    percent_trans: float | None = Field(
        ge=0,
        le=100,
        description="Percentage of the property transferred, 0 to 100. Null when the source "
        "omitted it or sent a value outside that range.",
        examples=[100],
    )
    grantors: list[Party] = Field(description="Sellers. May be empty.")
    grantees: list[Party] = Field(description="Buyers. May be empty.")


class Permit(BaseModel):
    source: PermitSource = Field(
        description="Permit system the record came from.", examples=["dob_now"]
    )
    permit_id: str = Field(
        description="Permit number in the source system. BIS: the permit_si_no. DOB NOW: "
        "work_permit and sequence_number joined with a slash, because a renewal keeps the "
        "work permit number and gets a new sequence number.",
        examples=["M00622248-I1-GC-CX/2"],
    )
    bin: Bin | None = Field(description=BIN_DESCRIPTION, examples=[CANARY_BIN])
    work_type: str | None = Field(
        description="Work type as written by the source (free text; BIS falls back to its "
        "permit_type code when work_type is missing).",
        examples=["Sidewalk Shed"],
    )
    status: str | None = Field(
        description="Permit status as written by the source (free text). BIS and DOB NOW use "
        "different vocabularies.",
        examples=["Signed-off"],
    )
    issued_date: date | None = Field(
        description="Date the permit was issued. Null when the source date is missing or "
        "malformed.",
        examples=["2023-05-17"],
    )
    description: str | None = Field(
        description="Job description from the source. Always null for BIS, which publishes none."
    )


class ViolationBase(BaseModel):
    violation_id: str = Field(
        description="Violation number in the source system: DOB BIS or DOB NOW Safety number, "
        "ECB violation number, or HPD violation ID.",
        examples=["10007921"],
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
        description="Violation description from the source, whitespace collapsed."
    )


class DobViolation(ViolationBase):
    violation_type: str | None = Field(
        description="DOB violation type as written by DOB (free text, whitespace collapsed). "
        "BIS and DOB NOW Safety use different vocabularies.",
        examples=["C-CONSTRUCTION"],
    )


class EcbViolation(ViolationBase):
    penalty_imposed: Decimal | None = Field(
        description="Penalty imposed, serialised as a decimal string.", examples=["2500.00"]
    )
    balance_due: Decimal | None = Field(
        description="Unpaid penalty balance, serialised as a decimal string.",
        examples=["0.00"],
    )


class HpdViolation(ViolationBase):
    violation_class: Literal["A", "B", "C", "I"] | None = Field(
        description="HPD hazard class: A non-hazardous, B hazardous, C immediately "
        "hazardous, I information order. Null when the source gives no recognised class.",
        examples=["B"],
    )


class Violations(BaseModel):
    dob: list[DobViolation] | None = Field(
        description="DOB violations. Null when the source is unavailable; empty when none "
        "were found."
    )
    ecb: list[EcbViolation] | None = Field(
        description="ECB violations. Null when the source is unavailable; empty when none "
        "were found."
    )
    hpd: list[HpdViolation] | None = Field(
        description="HPD violations. Null when the source is unavailable; empty when none "
        "were found."
    )


class RiskDriver(BaseModel):
    """One reason behind the risk score.

    A driver that reports an unavailable source uses source = that dataset and
    contribution = 0.
    """

    label: str = Field(
        description="What this driver is.", examples=["3 open HPD class C violations"]
    )
    evidence: str = Field(description="Record IDs or counts behind the label.")
    source: Dataset = Field(description="Dataset the evidence came from.")
    contribution: int = Field(description="Points this driver adds to the score.")


class Risk(BaseModel):
    score: int = Field(ge=0, le=100, description="Risk score from 0 (lowest) to 100.")
    band: RiskBand = Field(
        description="Band for the score: low 0-24, medium 25-59, high 60-100. unknown (score "
        "0) when a violation source is unavailable."
    )
    drivers: list[RiskDriver] = Field(
        min_length=1, description="Why the score is what it is. Never empty."
    )

    @model_validator(mode="after")
    def check_band_is_consistent_with_score(self) -> Self:
        if self.band is RiskBand.UNKNOWN:
            if self.score != 0:
                raise ValueError(f"band 'unknown' requires score 0, got {self.score}")
            scored = [d.label for d in self.drivers if d.contribution != 0]
            if scored:
                raise ValueError(
                    f"band 'unknown' requires every driver contribution to be 0, got {scored}"
                )
        elif self.score == 0 and self.band is not RiskBand.LOW:
            raise ValueError(f"score 0 cannot have band {self.band.value!r}")
        return self


class SourceInfo(BaseModel):
    dataset: Dataset = Field(description="The dataset this entry describes.")
    as_of: date | None = Field(
        description="Payload as-of date captured at ingest or per-BBL fetch time "
        "(ingest_runs.source_as_of or bbl_fetches.source_as_of). For ACRIS, "
        "the dataset-wide max(good_through_date), about six weeks behind today. An "
        "unavailable source keeps the as-of of its last good capture. Null when the source "
        "is unavailable and no capture exists.",
        examples=["2026-11-03"],
    )
    status: SourceStatus = Field(
        description="ok: data loaded. unavailable: the source failed or its bulk load is "
        "missing, so its section is null. not_covered: the source has no data for this lot "
        "by design, so its section is null; the API does not emit this value today (Staten "
        "Island and condo billing lots report ok)."
    )


class PropertyProfile(BaseModel):
    bbl: Bbl = Field(
        description="Tax lot ID: borough (1 digit) + block (5 digits) + lot (4 digits). "
        "Lots 7501+ are condo billing lots; 1001-6999 are condo unit lots.",
        examples=[CANARY_BBL],
    )
    bin_list: list[Bin] = Field(
        description="Buildings on this lot, as 7-digit BINs. Empty for a vacant lot; several "
        "for a multi-building lot. Placeholder BINs are never returned.",
        examples=[[CANARY_BIN]],
    )
    address: str | None = Field(
        description="PLUTO primary address, for display. Null when PLUTO has none.",
        examples=[CANARY_ADDRESS],
    )
    borough: Borough = Field(description="Borough, always consistent with the first BBL digit.")
    zoning: Zoning | None = Field(description="Null when PLUTO has no row for this lot.")
    ownership: Ownership | None = Field(description="Null when no owner is known.")
    sales: list[Sale] | None = Field(
        description="ACRIS conveyances, newest first. Null when ACRIS is unavailable: the "
        "fetch failed or the ACRIS control codes are not loaded (see sources[].status); "
        "empty when none were found."
    )
    permits: list[Permit] | None = Field(
        description="DOB permits, newest first. Null when the source is unavailable; "
        "empty when none were found."
    )
    violations: Violations
    risk: Risk = Field(
        description="Always present. Band unknown (score 0) when the score cannot be "
        "computed; the drivers then name the unavailable sources."
    )
    sources: list[SourceInfo] = Field(
        description="Freshness and status of every dataset behind this profile."
    )

    @model_validator(mode="after")
    def check_borough_matches_bbl(self) -> Self:
        expected = _BOROUGH_BY_DIGIT[self.bbl[0]]
        if self.borough is not expected:
            raise ValueError(
                f"borough {self.borough.value!r} does not match BBL {self.bbl} "
                f"(expected {expected.value!r})"
            )
        return self
