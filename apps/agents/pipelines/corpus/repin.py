"""``make corpus-repin``: accept a new edition of the code PDFs. Online, on this machine.

When the city amends a code, it replaces the PDF at the same URL. Nothing else notices:
agents-setup asks a URL only when its volume lacks the pinned file (a new volume, or a
manifest that pins another edition), so a machine that has the corpus keeps it, and on a
new volume the document stays missing, with "now serves another file" in setup.json
(download.py). This is the check, and how to move to the new edition:

1. ``make corpus-repin`` downloads every PDF of the manifest again, into a temporary
   folder. For each one it prints "unchanged", or writes into manifest.json what it
   found: the sha256, the page count, and ``as_of``, the date the PDF gives as its last
   modification (else its creation date, else the server's Last-Modified, else today).
   ``corpus_version`` goes up by one when any document changed. A URL that answers from
   another one (a redirect) is named. A URL that does not serve a PDF stops it, and
   nothing is written: fix what it names (the network, the server, or the URL in
   manifest.json), then run it again.
2. ``docker compose build agents-setup corpus-load``: the images carry the manifest.
3. ``make corpus-setup``, ``make corpus-load``, ``make corpus-verify``. A new edition can
   add, move or drop sections and change its running heads; corpus-verify says whether
   the walker still cuts it right.
4. Read the diff of manifest.json, and commit it.

It never imports the agents package: it reaches the internet, which the guard refuses.
"""

import argparse
import dataclasses
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, date
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Final

import httpx
import pypdfium2 as pdfium
from pydantic import ValidationError

# ``client`` as its own name: its tests build their client from this one.
from pipelines.corpus.download import NotServedError, download_to
from pipelines.corpus.download import client as client
from pipelines.corpus.manifest import (
    MANIFEST_FILE,
    Document,
    Manifest,
    dump_manifest,
    load_manifest,
)

# "D:YYYYMMDDHHmmSS+HH'mm'", of which the date is enough: the day as the PDF writes it.
_PDF_DATE: Final = re.compile(r"D:(?P<year>[0-9]{4})(?P<month>[0-9]{2})(?P<day>[0-9]{2})")

NEXT_STEPS: Final = """\
Next, online:
  docker compose build agents-setup corpus-load   (the images carry the manifest)
  make corpus-setup                               (downloads the new edition)
Then, offline or not:
  make corpus-load
  make corpus-verify
  make eval-retrieval                             (the search on the new edition)
  git diff apps/agents/pipelines/corpus/manifest.json, and commit it"""


class RepinError(Exception):
    """A URL of the manifest does not serve a PDF that can be pinned."""


@dataclass(frozen=True, slots=True)
class Edition:
    """What a URL serves now."""

    sha256: str
    pages: int
    as_of: date
    # Where ``as_of`` came from: "ModDate", "CreationDate", "Last-Modified" or "today".
    dated_by: str
    # The URL that answered, after redirects.
    served_from: str = ""


def pdf_date(value: object) -> date | None:
    """The date of a PDF date string ("D:20260417132357-04'00'"), if it holds one."""
    match = _PDF_DATE.match(value.strip()) if isinstance(value, str) else None
    if match is None:
        return None
    try:
        return date(int(match["year"]), int(match["month"]), int(match["day"]))
    except ValueError:
        return None


def http_date(value: str | None) -> date | None:
    """The UTC date of an HTTP date header, if it holds one."""
    if not value:
        return None
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).date()


def describe(path: Path, sha256: str, headers: httpx.Headers, today: date) -> Edition:
    """The edition in ``path``: its page count and date. ``RepinError`` if not a PDF."""
    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as error:
        raise RepinError("the file is not a PDF that PDFium can open") from error
    try:
        pages = len(pdf)
        metadata = pdf.get_metadata_dict()
    finally:
        pdf.close()
    if pages < 1:
        raise RepinError("the PDF has no pages")
    for name in ("ModDate", "CreationDate"):
        found = pdf_date(metadata.get(name))
        if found is not None:
            return Edition(sha256, pages, found, name)
    found = http_date(headers.get("last-modified"))
    if found is not None:
        return Edition(sha256, pages, found, "Last-Modified")
    return Edition(sha256, pages, today, "today")


def fetch_edition(document: Document, http: httpx.Client, folder: Path, today: date) -> Edition:
    part = folder / document.file_name
    try:
        sha256, headers, served_from = download_to(http, document.url, part)
        edition = describe(part, sha256, headers, today)
        return dataclasses.replace(edition, served_from=served_from)
    except RepinError as error:
        raise RepinError(f"{document.id}: {document.url}: {error}") from error
    except (httpx.HTTPError, NotServedError, OSError) as error:
        reason = str(error) if isinstance(error, NotServedError) else type(error).__name__
        raise RepinError(f"{document.id}: {document.url}: {reason}") from error
    finally:
        part.unlink(missing_ok=True)


def repin(
    manifest: Manifest, http: httpx.Client, folder: Path, *, today: date
) -> tuple[Manifest, list[str]]:
    """The manifest with the edition each URL serves now, and a line for each document.

    A document whose file is the pinned one stays exactly as it is. When any changed,
    ``corpus_version`` goes up by one. ``RepinError`` when a URL does not serve a PDF.
    """
    documents: list[Document] = []
    report: list[str] = []
    for document in manifest.documents:
        edition = fetch_edition(document, http, folder, today)
        served = (
            f" (served from {edition.served_from})"
            if edition.served_from not in ("", document.url)
            else ""
        )
        if edition.sha256 == document.sha256:
            documents.append(document)
            report.append(f"{document.id}: unchanged{served}")
            continue
        updated = Document.model_validate(
            {
                **document.model_dump(),
                "sha256": edition.sha256,
                "pages": edition.pages,
                "as_of": edition.as_of,
            }
        )
        documents.append(updated)
        report.append(
            f"{document.id}: new edition: sha256 {document.sha256[:12]} -> "
            f"{updated.sha256[:12]}, {document.pages} -> {updated.pages} pages, as of "
            f"{document.as_of.isoformat()} -> {updated.as_of.isoformat()} "
            f"(from {edition.dated_by}){served}"
        )
    if documents == list(manifest.documents):
        return manifest, report
    try:
        repinned = Manifest.model_validate(
            {
                **manifest.model_dump(),
                "corpus_version": manifest.corpus_version + 1,
                "documents": [document.model_dump() for document in documents],
            }
        )
    except ValidationError as error:
        # Two URLs that now serve the same file, for one.
        problems = "; ".join(str(problem["msg"]) for problem in error.errors())
        raise RepinError(f"the new pins do not make a manifest: {problems}") from error
    return repinned, report


def write_manifest(path: Path, manifest: Manifest) -> None:
    """``path``, replaced in one step."""
    part = path.with_name(path.name + ".part")
    part.write_text(dump_manifest(manifest), encoding="utf-8")
    part.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pin the editions the code URLs serve now")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=MANIFEST_FILE,
        help="the manifest to update (default: the one in the repository)",
    )
    args = parser.parse_args(argv)
    manifest = load_manifest(args.manifest)
    with tempfile.TemporaryDirectory(prefix="corpus-repin-") as folder, client() as http:
        try:
            repinned, report = repin(manifest, http, Path(folder), today=date.today())
        except RepinError as error:
            print(f"corpus-repin: {error}", file=sys.stderr)
            print(
                "corpus-repin: nothing written. Fix what the line above names (the network, "
                "the server, or the URL in manifest.json), then run it again",
                file=sys.stderr,
            )
            return 1
    for line in report:
        print(f"corpus-repin: {line}")
    if repinned == manifest:
        print(f"corpus-repin: nothing changed (corpus version {manifest.corpus_version})")
        return 0
    write_manifest(args.manifest, repinned)
    print(
        f"corpus-repin: manifest.json: corpus version {manifest.corpus_version} -> "
        f"{repinned.corpus_version}"
    )
    print(NEXT_STEPS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
