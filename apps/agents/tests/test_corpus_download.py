"""agents-setup keeps what the manifest pins, fetches what is missing, reports what it
cannot get, and never puts another file in a pinned one's place.

The HTTP answers come from httpx's MockTransport: no request leaves the process.
"""

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from pipelines.corpus import download
from pipelines.corpus.manifest import SETUP_FILE, Artifact, Document, Manifest
from tests.corpus_files import document_entry, manifest, pdf_bytes, sha256

PDF = pdf_bytes([["\N{SECTION SIGN} 27-2005 Duties of owner."]])
NEW_EDITION = pdf_bytes([["\N{SECTION SIGN} 27-2005 Duties of owner, as amended."]])
URL = "https://www.nyc.gov/assets/hmc.pdf"

# The real one: some tests put a stand-in in its place.
AGENTS_SETUP_CLIENT = download.client

Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler) -> httpx.Client:
    """agents-setup's own client, answered by ``handler``."""
    return AGENTS_SETUP_CLIENT(transport=httpx.MockTransport(handler))


def serving(data: bytes, status: int = 200) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=data)

    return handle


def hmc() -> Document:
    return manifest(document_entry("hmc", PDF, pages=1, key_prefix="AC 27-2", url=URL)).documents[0]


def test_a_pinned_file_that_is_there_is_kept_without_a_request(tmp_path: Path) -> None:
    (tmp_path / "hmc.pdf").write_bytes(PDF)
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(500)

    with client(handle) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert (state.ready, state.detail) == (True, "present")
    assert requests == []


def test_a_missing_file_is_downloaded_and_checked(tmp_path: Path) -> None:
    with client(serving(PDF)) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert (state.ready, state.detail) == (True, "downloaded")
    assert (tmp_path / "hmc.pdf").read_bytes() == PDF
    assert list(tmp_path.iterdir()) == [tmp_path / "hmc.pdf"]


@pytest.mark.parametrize("status", [403, 404, 500])
def test_an_error_answer_leaves_the_file_that_is_there(tmp_path: Path, status: int) -> None:
    (tmp_path / "hmc.pdf").write_bytes(b"the edition downloaded before")
    with client(serving(b"<html>gone</html>", status)) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert not state.ready
    assert f"HTTP {status}" in state.detail
    assert "the file already here is kept" in state.detail
    assert (tmp_path / "hmc.pdf").read_bytes() == b"the edition downloaded before"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["hmc.pdf"]


def test_no_network_is_not_ready_and_says_why(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with client(refuse) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert not state.ready
    assert state.detail == f"{URL}: ConnectError"
    assert list(tmp_path.iterdir()) == []


def test_a_new_edition_is_reported_and_never_taken(tmp_path: Path) -> None:
    (tmp_path / "hmc.pdf").write_bytes(b"the edition downloaded before")
    with client(serving(NEW_EDITION)) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert not state.ready
    assert f"now serves another file (sha256 {sha256(NEW_EDITION)[:12]}" in state.detail
    assert "make corpus-repin accepts it" in state.detail
    assert (tmp_path / "hmc.pdf").read_bytes() == b"the edition downloaded before"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["hmc.pdf"]


def test_an_answer_that_is_not_a_pdf_is_not_called_a_new_edition(tmp_path: Path) -> None:
    with client(serving(b"<html>Checking your browser</html>")) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert not state.ready
    assert "now serves another file" in state.detail
    assert state.detail.endswith("not a PDF (an error page?)")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("own_client", [True, False], ids=["agents-setup", "any-client"])
def test_a_redirect_to_plain_http_is_refused(tmp_path: Path, own_client: bool) -> None:
    """agents-setup's client never sends the http hop; with any other client, download_to
    still refuses what arrived over http."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"Location": "http://www.nyc.gov/assets/hmc.pdf"})
        return httpx.Response(200, content=PDF)

    transport = httpx.MockTransport(handle)
    plain = httpx.Client(transport=transport, follow_redirects=True)
    with client(handle) if own_client else plain as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert not state.ready
    assert "redirected to http://, not https" in state.detail
    assert list(tmp_path.iterdir()) == []


def test_an_http_hop_in_a_redirect_chain_is_never_sent(tmp_path: Path) -> None:
    """https, then http, then https on another host: the last hop alone looks fine."""
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        if request.url.host == "www.nyc.gov" and request.url.scheme == "https":
            return httpx.Response(302, headers={"Location": "http://www.nyc.gov/hop/hmc.pdf"})
        if request.url.scheme == "http":
            return httpx.Response(302, headers={"Location": "https://mirror.example/hmc.pdf"})
        return httpx.Response(200, content=PDF)

    with client(handle) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert not state.ready
    assert "redirected to http://, not https" in state.detail
    assert sent == [URL]
    assert list(tmp_path.iterdir()) == []


def test_an_answer_too_large_for_a_code_pdf_is_cut_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(download, "MAX_PDF_BYTES", 100)
    with client(serving(b"x" * 1000)) as http:
        state = download.fetch_document(hmc(), tmp_path, http)
    assert not state.ready
    assert "more than" in state.detail
    assert list(tmp_path.iterdir()) == []


def artifact(files: dict[str, bytes]) -> Artifact:
    return Artifact(
        repo="docling-project/docling-models",
        revision="b" * 40,
        files={name: sha256(data) for name, data in files.items()},
    )


FILES = {"config.json": b"{}", "model_artifacts/tableformer/accurate/tm_config.json": b"{1}"}


def writer(files: dict[str, bytes], calls: list[str]) -> download.FetchArtifact:
    def fetch(pinned: Artifact, folder: Path) -> None:
        calls.append(pinned.repo)
        for name, data in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)

    return fetch


def test_a_missing_artifact_is_fetched_and_checked(tmp_path: Path) -> None:
    calls: list[str] = []
    state = download.fetch_artifact(artifact(FILES), tmp_path, writer(FILES, calls))
    assert (state.ready, state.detail) == (True, "downloaded")
    assert calls == ["docling-project/docling-models"]
    again = download.fetch_artifact(artifact(FILES), tmp_path, writer(FILES, calls))
    assert (again.ready, again.detail) == (True, "present")
    assert len(calls) == 1


def test_a_changed_artifact_file_is_replaced(tmp_path: Path) -> None:
    folder = tmp_path / "docling-project--docling-models"
    folder.mkdir()
    (folder / "config.json").write_bytes(b"changed by hand")
    seen: list[bool] = []

    def fetch(pinned: Artifact, target: Path) -> None:
        seen.append((target / "config.json").exists())
        writer(FILES, [])(pinned, target)

    state = download.fetch_artifact(artifact(FILES), tmp_path, fetch)
    assert state.ready
    assert seen == [False], "the wrong file must be gone before the fetch"


def test_an_artifact_that_arrives_wrong_or_not_at_all_is_not_ready(tmp_path: Path) -> None:
    wrong = {**FILES, "config.json": b"another revision"}
    state = download.fetch_artifact(artifact(FILES), tmp_path, writer(wrong, []))
    assert not state.ready
    assert state.detail.endswith("not as pinned: config.json")

    def fail(pinned: Artifact, folder: Path) -> None:
        raise OSError("disk full")

    state = download.fetch_artifact(artifact(FILES), tmp_path / "other", fail)
    assert (state.ready, state.detail) == (False, "docling-project/docling-models: OSError")


def setup_manifest() -> Manifest:
    pinned = manifest(document_entry("hmc", PDF, pages=1, key_prefix="AC 27-2", url=URL))
    data = pinned.model_dump()
    data["artifacts"]["tableformer"]["files"] = {
        name: sha256(content) for name, content in FILES.items()
    }
    return Manifest.model_validate(data)


def test_setup_probes_an_unreachable_hub_once_and_fetches_nothing(tmp_path: Path) -> None:
    probes: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "huggingface.co":
            probes.append(request.method)
            raise httpx.ConnectError("no route", request=request)
        return httpx.Response(200, content=PDF)

    calls: list[str] = []
    (tmp_path / "corpus").mkdir()
    with client(handle) as http:
        status = download.setup(
            setup_manifest(), tmp_path / "corpus", tmp_path / "art", http, fetch=writer({}, calls)
        )
    assert probes == ["HEAD"]
    assert calls == []
    assert status.documents["hmc"].ready
    assert not status.complete
    assert status.problems() == [
        f"{name}: https://huggingface.co unreachable"
        for name in ("layout", "tableformer", "tokenizer")
    ]


def test_a_hub_that_redirects_to_http_is_unreachable(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "huggingface.co":
            return httpx.Response(301, headers={"Location": "http://huggingface.co/"})
        return httpx.Response(200, content=PDF)

    calls: list[str] = []
    (tmp_path / "corpus").mkdir()
    with client(handle) as http:
        status = download.setup(
            setup_manifest(), tmp_path / "corpus", tmp_path / "art", http, fetch=writer({}, calls)
        )
    assert calls == []
    assert status.documents["hmc"].ready
    assert status.problems() == [
        f"{name}: https://huggingface.co unreachable"
        for name in ("layout", "tableformer", "tokenizer")
    ]


def test_setup_json_is_replaced_whole_or_not_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = download.setup(
        setup_manifest(), tmp_path, tmp_path, client(serving(PDF)), fetch=writer({}, [])
    )
    download.write_status(tmp_path, status)
    before = (tmp_path / SETUP_FILE).read_text()
    written = Path.write_text

    def half_then_fail(path: Path, data: str, *args: object, **kwargs: object) -> int:
        written(path, data[: len(data) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", half_then_fail)
    later = status.model_copy(update={"corpus_version": 2})
    with pytest.raises(OSError, match="disk full"):
        download.write_status(tmp_path, later)
    monkeypatch.undo()
    assert (tmp_path / SETUP_FILE).read_text() == before


def test_main_writes_setup_json_and_exits_0_unless_strict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    monkeypatch.setattr(download, "load_manifest", setup_manifest)
    monkeypatch.setattr(download, "client", lambda: client(refuse))
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path / "corpus"))
    monkeypatch.setenv("DOCLING_ARTIFACTS_PATH", str(tmp_path / "art"))

    assert download.main([]) == 0
    out = capsys.readouterr().out
    assert f"agents-setup: hmc: {URL}: ConnectError" in out
    assert "agents-setup: setup incomplete: hmc: " in out
    written = json.loads((tmp_path / "corpus" / SETUP_FILE).read_text())
    assert written["complete"] is False
    assert written["corpus_version"] == 1
    assert written["documents"]["hmc"] == {"ready": False, "detail": f"{URL}: ConnectError"}

    assert download.main(["--strict"]) == 1


def test_main_says_ready_when_everything_is_pinned_and_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = setup_manifest().model_dump()
    for item in data["artifacts"].values():
        item["files"] = {"config.json": sha256(b"{}")}
    pinned = Manifest.model_validate(data)
    (tmp_path / "corpus").mkdir()
    (tmp_path / "corpus" / "hmc.pdf").write_bytes(PDF)
    for _name, item in pinned.artifacts.items():
        (tmp_path / "art" / item.folder).mkdir(parents=True)
        (tmp_path / "art" / item.folder / "config.json").write_bytes(b"{}")

    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"no request expected: {request.url}")

    monkeypatch.setattr(download, "load_manifest", lambda: pinned)
    monkeypatch.setattr(download, "client", lambda: client(refuse))
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path / "corpus"))
    monkeypatch.setenv("DOCLING_ARTIFACTS_PATH", str(tmp_path / "art"))

    assert download.main(["--strict"]) == 0
    assert "agents-setup: ready (corpus version 1)" in capsys.readouterr().out
