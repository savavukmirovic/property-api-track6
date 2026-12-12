"""``agents-setup``: download what the corpus manifest pins. Online, once.

It runs as a compose init service on the ``egress`` network, which reaches the internet
and nothing of this stack: no database, no credentials, no deeds. It fills two volumes:

- ``CORPUS_DIR``: ``<id>.pdf`` for each document of the manifest;
- ``DOCLING_ARTIFACTS_PATH``: the Docling models and the embedding tokenizer, each in the
  folder Docling looks in, at the pinned commit, and only the files the manifest lists.

A file that is already there with its pinned sha256 is kept and nothing is fetched, so a
second run is quick and needs no network, and a machine that has the pinned files never
asks a URL again: it does not notice a new edition (``make corpus-repin`` does). A PDF
is downloaded to ``<id>.pdf.part`` and takes the place of ``<id>.pdf`` only once its
sha256 is the pinned one. When that cannot happen (no network, HTTP 403 or 404, or the
URL now serves another file: a new edition, or no PDF at all), whatever ``<id>.pdf``
was there stays as it was, unused, and the document is not ready, with the reason.
``make corpus-repin`` accepts a new edition.

Every request this module makes, for a PDF or to probe the Hub, goes over https, each hop
of a redirect included. The Hub's own client fetches the artifacts; every file of them is
checked against its pinned sha256.

It leaves ``setup.json`` in ``CORPUS_DIR``: for each document and artifact, whether it is
ready and why not. corpus-load reads it to say what is missing. It exits 0 even when
something is, so that ``docker compose up`` goes on without the network; ``--strict``
exits 1 instead.

It never imports the agents package: the guard in it refuses the internet.
"""

import argparse
import hashlib
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import httpx

from pipelines.corpus.manifest import (
    SETUP_FILE,
    Artifact,
    Document,
    Manifest,
    Readiness,
    SetupStatus,
    artifacts_volume,
    corpus_volume,
    is_pinned,
    load_manifest,
    plain,
)

HUB_URL: Final = "https://huggingface.co"
# The four PDFs are under 1 MB each. A response far beyond that is not one of them.
MAX_PDF_BYTES: Final = 64 * 1024 * 1024
USER_AGENT: Final = "property-api-corpus-setup/1"

# Puts an artifact's pinned files into a folder: the Hugging Face Hub, or a test's fake.
FetchArtifact = Callable[[Artifact, Path], None]


class NotServedError(Exception):
    """The URL answered, but not with a file to keep."""


def _https_only(request: httpx.Request) -> None:
    """Refuse a request that is not over https: the manifest's URLs are, so it is a
    redirect's next hop, and it is never sent."""
    if request.url.scheme != "https":
        raise NotServedError(f"redirected to {request.url.scheme}://, not https")


def client(timeout: float = 60.0, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """The client for the manifest's URLs. ``transport`` is a test's."""
    return httpx.Client(
        follow_redirects=True,
        timeout=httpx.Timeout(timeout, connect=10.0),
        headers={"User-Agent": USER_AGENT},
        event_hooks={"request": [_https_only]},
        transport=transport,
    )


def fetch_document(document: Document, corpus_dir: Path, http: httpx.Client) -> Readiness:
    """``<id>.pdf`` with the pinned sha256, kept or downloaded."""
    target = corpus_dir / document.file_name
    if is_pinned(target, document.sha256):
        return Readiness(ready=True, detail="present")
    part = target.with_name(target.name + ".part")
    try:
        digest, _headers, _served_from = download_to(http, document.url, part)
    except (httpx.HTTPError, NotServedError, OSError) as error:
        part.unlink(missing_ok=True)
        reason = str(error) if isinstance(error, NotServedError) else type(error).__name__
        return Readiness(ready=False, detail=plain(f"{document.url}: {reason}{_kept(target)}"))
    if digest != document.sha256:
        with part.open("rb") as stream:
            is_pdf = stream.read(5) == b"%PDF-"
        part.unlink(missing_ok=True)
        what = (
            "a new edition? make corpus-repin accepts it"
            if is_pdf
            else "not a PDF (an error page?)"
        )
        return Readiness(
            ready=False,
            detail=plain(
                f"{document.url} now serves another file (sha256 {digest[:12]}, pinned "
                f"{document.sha256[:12]}): {what}{_kept(target)}"
            ),
        )
    part.replace(target)
    return Readiness(ready=True, detail="downloaded")


def _kept(target: Path) -> str:
    return "; the file already here is kept" if target.exists() else ""


def download_to(http: httpx.Client, url: str, part: Path) -> tuple[str, httpx.Headers, str]:
    """Stream ``url`` into ``part``: the sha256 of what arrived, the answer's headers, and
    the URL that answered (after redirects).

    Anything but a 200 over https, or a body larger than ``MAX_PDF_BYTES``, raises
    ``NotServedError``; with ``client()``, so does an http hop of a redirect.
    """
    digest = hashlib.sha256()
    size = 0
    with http.stream("GET", url) as response:
        if response.status_code != 200:
            raise NotServedError(f"HTTP {response.status_code}")
        if response.url.scheme != "https":
            raise NotServedError(f"redirected to {response.url.scheme}://, not https")
        with part.open("wb") as stream:
            for block in response.iter_bytes():
                size += len(block)
                if size > MAX_PDF_BYTES:
                    raise NotServedError(f"more than {MAX_PDF_BYTES >> 20} MiB")
                digest.update(block)
                stream.write(block)
        return digest.hexdigest(), response.headers, str(response.url)


def hub_download(artifact: Artifact, folder: Path) -> None:
    """The pinned files of ``artifact``, from the Hugging Face Hub at the pinned commit."""
    # Imported here: only agents-setup downloads artifacts.
    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id=artifact.repo,
        revision=artifact.revision,
        local_dir=folder,
        allow_patterns=sorted(artifact.files),
    )


def fetch_artifact(artifact: Artifact, artifacts_dir: Path, fetch: FetchArtifact) -> Readiness:
    wrong = artifact.missing_files(artifacts_dir)
    if not wrong:
        return Readiness(ready=True, detail="present")
    folder = artifacts_dir / artifact.folder
    for name in wrong:
        # A file that is there but differs would be kept by the Hub's own check.
        (folder / name).unlink(missing_ok=True)
    try:
        fetch(artifact, folder)
    except Exception as error:  # the Hub raises many kinds; each one means "not ready"
        return Readiness(ready=False, detail=plain(f"{artifact.repo}: {type(error).__name__}"))
    wrong = artifact.missing_files(artifacts_dir)
    if wrong:
        return Readiness(
            ready=False, detail=plain(f"{artifact.repo}: not as pinned: {', '.join(wrong)}")
        )
    return Readiness(ready=True, detail="downloaded")


def _reachable(http: httpx.Client, url: str) -> bool:
    try:
        http.head(url, timeout=10.0)
    except (httpx.HTTPError, NotServedError):  # NotServedError: redirected to http
        return False
    return True


def setup(
    manifest: Manifest,
    corpus_dir: Path,
    artifacts_dir: Path,
    http: httpx.Client,
    *,
    fetch: FetchArtifact = hub_download,
    hub_url: str = HUB_URL,
) -> SetupStatus:
    """Every document and artifact of ``manifest``: kept, fetched, or why not."""
    documents = {doc.id: fetch_document(doc, corpus_dir, http) for doc in manifest.documents}
    artifacts: dict[str, Readiness] = {}
    hub_up: bool | None = None
    for name, artifact in manifest.artifacts.items():
        if not artifact.missing_files(artifacts_dir):
            artifacts[name] = Readiness(ready=True, detail="present")
            continue
        # Offline, the Hub client retries each file for minutes. One probe answers first.
        if hub_up is None:
            hub_up = _reachable(http, hub_url)
        if not hub_up:
            artifacts[name] = Readiness(ready=False, detail=plain(f"{hub_url} unreachable"))
            continue
        artifacts[name] = fetch_artifact(artifact, artifacts_dir, fetch)
    states = [*documents.values(), *artifacts.values()]
    return SetupStatus(
        corpus_version=manifest.corpus_version,
        complete=all(state.ready for state in states),
        checked_at=datetime.now(UTC),
        documents=documents,
        artifacts=artifacts,
    )


def write_status(corpus_dir: Path, status: SetupStatus) -> None:
    """``setup.json``, replaced in one step so that a reader never sees half of it."""
    target = corpus_dir / SETUP_FILE
    part = target.with_name(target.name + ".part")
    part.write_text(status.model_dump_json(indent=2) + "\n", encoding="utf-8")
    part.replace(target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download the code PDFs and Docling artifacts")
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 when anything is missing (default: 0)"
    )
    args = parser.parse_args(argv)
    corpus = corpus_volume()
    artifacts = artifacts_volume()
    corpus.mkdir(parents=True, exist_ok=True)
    artifacts.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    with client() as http:
        status = setup(manifest, corpus, artifacts, http)
    write_status(corpus, status)
    for name, state in [*status.documents.items(), *status.artifacts.items()]:
        print(f"agents-setup: {name}: {state.detail}")
    if status.complete:
        print(f"agents-setup: ready (corpus version {manifest.corpus_version})")
        return 0
    print(f"agents-setup: setup incomplete: {'; '.join(status.problems())}")
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
