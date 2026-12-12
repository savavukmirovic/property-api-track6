"""A synthetic, deed-like test document for the OCR path, with its exact transcription.

    python -m evals.synthetic_ocr OUT_DIR

This is not a deed. Every line is invented for this test, every page carries the banner
``SYNTHETIC TEST DOCUMENT``, and no party, lot or number in it is real. It exists so that
the OCR path (``pipelines.corpus.ocr_deeds``, then ``evals.ocr``) can be run end to end
and give a character error rate while no real deed is transcribed. Its CER says how the
pipeline reads typed text through simulated scan damage; it says nothing about how it
reads a real ACRIS deed (docs/track6/evaluation.md keeps the two apart).

It writes, under OUT_DIR:

- ``deeds/<DOCUMENT_ID>.pdf``: ten image-only pages (no text layer), each typed in
  Pillow's bundled font, then rotated, blurred, speckled and JPEG-compressed at its own
  resolution, as a scan would be;
- ``golden-ocr/<DOCUMENT_ID>/pNN.txt``: each page's text, exactly as typed, with
  ``[HW]`` where a scribble stands for a signature or initials, as
  docs/track6/golden-protocols.md asks of a hand transcription;
- ``ocr-manifest.json``: the OCR manifest with this one document, from
  ``evals.ocr_manifest.describe``.

The pages are the same on every run (fixed text, fixed seeds); the PDF's bytes are not,
so the manifest is written each time from the file it describes.
"""

import argparse
import io
import random
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from evals.ocr_manifest import OcrManifest, describe, dump_manifest

DOCUMENT_ID: Final = "FT_0000000000001"  # ACRIS's form, and no real document's
BBL: Final = "1008370012"  # the lot the throwaway database links it to
BANNER: Final = "SYNTHETIC TEST DOCUMENT - NOT A RECORDED INSTRUMENT"
HANDWRITING: Final = "[HW]"

PAGE_INCHES: Final = (8.5, 11.0)
MARGIN_INCHES: Final = 0.9


@dataclass(frozen=True, slots=True)
class Scan:
    """How one page is typed and damaged."""

    ppi: int
    points: float  # type size
    angle: float  # degrees, counter-clockwise
    blur: float  # Gaussian radius, in pixels at this resolution
    speckle: float  # share of pixels flipped to noise
    jpeg: int  # quality


@dataclass(frozen=True, slots=True)
class SyntheticPage:
    lines: tuple[str, ...]
    scan: Scan

    @property
    def transcription(self) -> str:
        return "\n".join(self.lines) + "\n"


def _page(scan: Scan, *lines: str) -> SyntheticPage:
    return SyntheticPage(lines=(BANNER, "", *lines), scan=scan)


CLEAN: Final = Scan(ppi=300, points=11, angle=0.2, blur=0.4, speckle=0.001, jpeg=90)
WORN: Final = Scan(ppi=200, points=11, angle=-0.9, blur=0.8, speckle=0.004, jpeg=70)
POOR: Final = Scan(ppi=150, points=10, angle=1.4, blur=1.0, speckle=0.008, jpeg=55)

PAGES: Final[tuple[SyntheticPage, ...]] = (
    _page(
        CLEAN,
        "RECORDING AND ENDORSEMENT COVER PAGE",
        "Document ID: FT_0000000000001        Document Date: 03-14-2019",
        "Document Type: DEED                  Document Page Count: 10",
        "PRESENTER: EXAMPLE TITLE AGENCY INC., 100 SAMPLE PLAZA, SUITE 4",
        "RETURN TO: A. PLACEHOLDER, ESQ., 22 FICTION AVENUE",
        "PROPERTY DATA",
        "Borough: MANHATTAN   Block: 9999   Lot: 9999   Unit: NONE",
        "Address: 000 EXAMPLE STREET",
        "Property Type: COMMERCIAL REAL ESTATE",
        "CROSS REFERENCE DATA: NONE",
        "PARTIES",
        "GRANTOR/SELLER: SAMPLE REALTY HOLDINGS LLC",
        "GRANTEE/BUYER: TESTCASE PROPERTIES CORP.",
        "FEES AND TAXES",
        "Mortgage Amount: $0.00          Recording Fee: $52.00",
        "Affidavit Fee: $0.00            Filing Fee: $125.00",
        "NYC Real Property Transfer Tax: $47,250.00",
        "NYS Real Estate Transfer Tax: $7,200.00",
    ),
    _page(
        CLEAN,
        "BARGAIN AND SALE DEED WITH COVENANT AGAINST GRANTOR'S ACTS",
        "THIS INDENTURE, made as of the 14th day of March, 2019, between",
        "SAMPLE REALTY HOLDINGS LLC, a limited liability company organized",
        "under the laws of an imaginary state, having an office at",
        '1 Nowhere Lane (the "Grantor"), and TESTCASE PROPERTIES CORP.,',
        'a corporation with an office at 2 Nowhere Lane (the "Grantee").',
        "WITNESSETH, that the Grantor, in consideration of ten dollars",
        "and other valuable consideration paid by the Grantee, does hereby",
        "grant and release unto the Grantee, the heirs or successors and",
        "assigns of the Grantee forever, ALL that certain plot, piece or",
        "parcel of land, with the buildings and improvements thereon",
        "erected, more particularly described in Schedule A annexed hereto",
        'and made a part hereof (the "Premises").',
        "TOGETHER with all right, title and interest, if any, of the",
        "Grantor in and to any streets and roads abutting the Premises",
        "to the center lines thereof; TOGETHER with the appurtenances and",
        "all the estate and rights of the Grantor in and to the Premises.",
    ),
    _page(
        WORN,
        "TO HAVE AND TO HOLD the Premises herein granted unto the Grantee,",
        "the heirs or successors and assigns of the Grantee forever.",
        "AND the Grantor covenants that the Grantor has not done or",
        "suffered anything whereby the Premises have been encumbered in",
        "any way whatever, except as aforesaid and except as set forth",
        "in Schedule B annexed hereto.",
        "AND the Grantor, in compliance with Section 13 of the Lien Law",
        "of this imaginary state, covenants that the Grantor will receive",
        "the consideration for this conveyance and will hold the right to",
        "receive such consideration as a trust fund to be applied first",
        "for the purpose of paying the cost of the improvement and will",
        "apply the same first to the payment of the cost of the",
        "improvement before using any part of the total of the same for",
        "any other purpose.",
        'The word "Grantor" shall be construed as if it read "Grantors"',
        "whenever the sense of this indenture so requires.",
    ),
    _page(
        WORN,
        "SCHEDULE A - DESCRIPTION OF THE PREMISES",
        "ALL that certain plot, piece or parcel of land, situate, lying",
        "and being in the Borough of Manhattan, City of New York, bounded",
        "and described as follows:",
        "BEGINNING at a point on the northerly side of Example Street,",
        "distant 312 feet 6 inches westerly from the corner formed by the",
        "intersection of the northerly side of Example Street with the",
        "westerly side of Sample Avenue;",
        "RUNNING THENCE northerly parallel with Sample Avenue, 98 feet",
        "9 inches;",
        "THENCE westerly parallel with Example Street, 25 feet;",
        "THENCE southerly again parallel with Sample Avenue, 98 feet",
        "9 inches to the northerly side of Example Street;",
        "THENCE easterly along the northerly side of Example Street,",
        "25 feet to the point or place of BEGINNING.",
        "Said premises being known as 000 Example Street, Block 9999,",
        "Lot 9999 on the Tax Map of an imaginary city.",
    ),
    _page(
        POOR,
        "SCHEDULE B - PERMITTED ENCUMBRANCES",
        "1. Zoning regulations and ordinances of the municipality in",
        "which the Premises lie, provided they are not violated by the",
        "present structures or their present use.",
        "2. Consents by the Grantor or any former owner of the Premises",
        "for the erection of any structure on, under or above any street",
        "on which the Premises may abut.",
        "3. Encroachments of stoops, areas, cellar steps, trim and",
        "cornices, if any, upon any street or highway.",
        "4. Rights of tenants in possession, as tenants only, under the",
        "leases listed in Exhibit 1, none of which grants an option to",
        "purchase.",
        "5. Real estate taxes, water rates and sewer rents for the",
        "fiscal year 2018/2019, apportioned as of the date of closing.",
        "6. Covenants, restrictions and easements of record, if any,",
        "provided the same do not prohibit the present use.",
    ),
    _page(
        POOR,
        "EXHIBIT 1 - RENT ROLL AS OF 03/01/2019",
        "Unit    Tenant                      Monthly Rent   Lease End",
        "1A      FIRST EXAMPLE TENANT        $2,450.00      06/30/2020",
        "1B      SECOND EXAMPLE TENANT       $2,375.00      09/30/2019",
        "2A      THIRD EXAMPLE TENANT        $2,610.00      12/31/2020",
        "2B      VACANT                      -              -",
        "3A      FOURTH EXAMPLE TENANT       $2,890.00      03/31/2021",
        "3B      FIFTH EXAMPLE TENANT        $2,705.00      08/31/2019",
        "4A      SIXTH EXAMPLE TENANT        $3,120.00      05/31/2020",
        "4B      SEVENTH EXAMPLE TENANT      $3,045.00      11/30/2020",
        "STORE   SAMPLE CAFE LLC             $8,500.00      02/28/2027",
        "Total monthly rent: $29,695.00",
        "Security deposits held: $31,940.00",
    ),
    _page(
        CLEAN,
        "IN WITNESS WHEREOF, the Grantor has duly executed this deed as",
        "of the day and year first above written.",
        "",
        "SAMPLE REALTY HOLDINGS LLC",
        f"By: {HANDWRITING}",
        "Name: Alex Placeholder",
        "Title: Managing Member",
        "",
        "TESTCASE PROPERTIES CORP. (as to the acceptance only)",
        f"By: {HANDWRITING}",
        "Name: Jordan Example",
        "Title: President",
        "",
        "Initials of each party on every page of the Schedules:",
        f"Grantor {HANDWRITING}     Grantee {HANDWRITING}",
    ),
    _page(
        WORN,
        "ACKNOWLEDGMENT TAKEN IN AN IMAGINARY STATE",
        "State of Example )",
        "                 ) ss.:",
        "County of Sample )",
        "On the 14th day of March in the year 2019, before me, the",
        "undersigned, personally appeared Alex Placeholder, personally",
        "known to me or proved to me on the basis of satisfactory",
        "evidence to be the individual whose name is subscribed to the",
        "within instrument and acknowledged to me that he or she executed",
        "the same in his or her capacity, and that by his or her signature",
        "on the instrument, the individual, or the person upon behalf of",
        "which the individual acted, executed the instrument.",
        "",
        f"{HANDWRITING}",
        "Notary Public, No. 00-0000000 (not a real commission)",
    ),
    _page(
        POOR,
        "REAL PROPERTY TRANSFER REPORT - SAMPLE FORM",
        "1. Property location: 000 EXAMPLE STREET, MANHATTAN",
        "2. Tax map ID: Block 9999 Lot 9999",
        "3. Type of property: 4 - Commercial",
        "4. Sale contract date: 01/22/2019    Transfer date: 03/14/2019",
        "5. Full sale price: $1,800,000.00",
        "6. Personal property included: $0.00",
        "7. Assessed value: $612,450",
        "8. Condition of sale: none of the above",
        "9. Seller: SAMPLE REALTY HOLDINGS LLC",
        "10. Buyer: TESTCASE PROPERTIES CORP.",
        "11. Tax bill to: TESTCASE PROPERTIES CORP., 2 NOWHERE LANE",
        "12. Check one: [X] Arm's length  [ ] Related parties",
        "Certified as true by the buyer and the seller.",
    ),
    _page(
        CLEAN,
        "AFFIDAVIT OF COMPLIANCE WITH SMOKE AND CARBON MONOXIDE DETECTOR",
        "REQUIREMENTS (SAMPLE TEXT, NOT AN OFFICIAL FORM)",
        "The undersigned, being duly sworn, deposes and says that the",
        "Premises at 000 Example Street will be equipped, upon transfer,",
        "with approved and operational smoke detecting devices and carbon",
        "monoxide alarms installed in accordance with the provisions of",
        "an imaginary administrative code, and that the undersigned has",
        "made this affidavit to induce the recording of the deed.",
        "",
        "Name of grantee: TESTCASE PROPERTIES CORP.",
        f"Signature: {HANDWRITING}",
        "Sworn to before me this 14th day of March, 2019",
        f"{HANDWRITING}",
        "Notary Public",
    ),
)


def _font(scan: Scan) -> ImageFont.FreeTypeFont:
    font = ImageFont.load_default(size=round(scan.points * scan.ppi / 72))
    if not isinstance(font, ImageFont.FreeTypeFont):  # Pillow without FreeType
        msg = "Pillow's bundled font needs FreeType"
        raise RuntimeError(msg)
    return font


def _scribble(
    draw: ImageDraw.ImageDraw, x: float, y: float, height: float, rng: random.Random
) -> float:
    """A pen stroke where a signature goes: its width, in pixels."""
    width = height * rng.uniform(3.0, 5.0)
    points = [
        (x + width * step / 24, y + height * (0.5 + 0.45 * rng.uniform(-1, 1)))
        for step in range(25)
    ]
    draw.line(points, fill=40, width=max(2, round(height / 9)), joint="curve")
    return width


def render(page: SyntheticPage, seed: int) -> Image.Image:
    """The page as a scan: typed, then rotated, blurred, speckled and compressed."""
    scan = page.scan
    rng = random.Random(seed)  # noqa: S311  # scan noise, not a secret
    size = (round(PAGE_INCHES[0] * scan.ppi), round(PAGE_INCHES[1] * scan.ppi))
    image = Image.new("L", size, 255)
    draw = ImageDraw.Draw(image)
    font = _font(scan)
    line_height = font.size * 1.55
    x0 = y = MARGIN_INCHES * scan.ppi
    for line in page.lines:
        x = x0
        for index, part in enumerate(line.split(HANDWRITING)):
            if index:
                x += _scribble(draw, x, y, font.size, rng) + font.size * 0.6
            draw.text((x, y), part, font=font, fill=20)
            x += draw.textlength(part, font=font)
        y += line_height
    image = image.rotate(scan.angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    image = image.filter(ImageFilter.GaussianBlur(scan.blur))
    pixels = image.load()
    if pixels is None:
        msg = "the page image has no pixels"
        raise RuntimeError(msg)
    for _ in range(round(size[0] * size[1] * scan.speckle)):
        pixels[rng.randrange(size[0]), rng.randrange(size[1])] = rng.choice((0, 90, 255))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=scan.jpeg)
    buffer.seek(0)
    return Image.open(buffer)


def write_pdf(path: Path, pages: Sequence[SyntheticPage]) -> None:
    """Image-only pages, each at its own resolution, as one PDF."""
    merged = pdfium.PdfDocument.new()
    try:
        for number, page in enumerate(pages, start=1):
            buffer = io.BytesIO()
            render(page, seed=number).save(buffer, "PDF", resolution=float(page.scan.ppi))
            single = pdfium.PdfDocument(buffer.getvalue())
            try:
                merged.import_pages(single)
            finally:
                single.close()
        merged.save(path)
    finally:
        merged.close()


def generate(out: Path) -> OcrManifest:
    """The document, its transcriptions and its manifest, under ``out``."""
    deeds = out / "deeds"
    golden = out / "golden-ocr" / DOCUMENT_ID
    deeds.mkdir(parents=True, exist_ok=True)
    golden.mkdir(parents=True, exist_ok=True)
    pdf = deeds / f"{DOCUMENT_ID}.pdf"
    write_pdf(pdf, PAGES)
    for number, page in enumerate(PAGES, start=1):
        (golden / f"p{number:02d}.txt").write_text(page.transcription)
    manifest = OcrManifest().with_document(describe(pdf, BBL))
    (out / "ocr-manifest.json").write_text(dump_manifest(manifest))
    return manifest


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Write the synthetic OCR test document.")
    parser.add_argument("out", type=Path, help="the folder to write into")
    args = parser.parse_args(argv)
    document = generate(args.out).documents[0]
    resolutions = sorted({page.ppi for page in document.pages if page.ppi is not None})
    chars = sum(len(page.transcription) for page in PAGES)
    print(
        f"synthetic-ocr: {document.document_id}: {len(document.pages)} pages, "
        f"ppi {resolutions}, {chars} characters typed, sha256 {document.sha256[:12]}"
    )


if __name__ == "__main__":
    main()
