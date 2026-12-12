"""corpus-repin pins the editions the URLs serve now, or writes nothing.

The HTTP answers come from httpx's MockTransport: no request leaves the process.
"""

from collections.abc import Mapping
from datetime import date
from pathlib import Path

import httpx
import pytest

from pipelines.corpus import repin
from pipelines.corpus.manifest import Manifest, dump_manifest, load_manifest
from tests.corpus_files import document_entry, manifest, pdf_bytes, sha256

TODAY = date(2026, 12, 11)
HMC = pdf_bytes([["one"], ["two"]], info={"ModDate": "D:20260417132357-04'00'"})
CH1 = pdf_bytes([["three"]], info={"ModDate": "D:20260921150255-04'00'"})
HMC_URL = "https://www.nyc.gov/assets/hmc.pdf"
CH1_URL = "https://www.nyc.gov/assets/ch1.pdf"

# The real one, the one repin.main uses: some tests put a stand-in in its place.
REPIN_CLIENT = repin.client


def pinned() -> Manifest:
    return manifest(
        document_entry(
            "hmc", HMC, pages=2, key_prefix="AC 27-2", url=HMC_URL, as_of=date(2026, 4, 17)
        ),
        document_entry(
            "ac28-ch1", CH1, pages=1, key_prefix="AC 28-1", url=CH1_URL, as_of=date(2026, 9, 21)
        ),
    )


def serving(
    files: Mapping[str, bytes],
    headers: Mapping[str, str] | None = None,
    moved: Mapping[str, str] | None = None,
) -> httpx.Client:
    """corpus-repin's own client, answered with ``files`` by URL, and a redirect for each
    URL in ``moved``."""

    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if moved and url in moved:
            return httpx.Response(302, headers={"Location": moved[url]})
        found = files.get(url)
        if found is None:
            return httpx.Response(404)
        return httpx.Response(200, content=found, headers=headers)

    return REPIN_CLIENT(transport=httpx.MockTransport(handle))


def run(
    files: Mapping[str, bytes],
    tmp_path: Path,
    headers: Mapping[str, str] | None = None,
    moved: Mapping[str, str] | None = None,
) -> tuple[Manifest, list[str]]:
    with serving(files, headers, moved) as http:
        return repin.repin(pinned(), http, tmp_path, today=TODAY)


def test_the_same_files_change_nothing(tmp_path: Path) -> None:
    repinned, report = run({HMC_URL: HMC, CH1_URL: CH1}, tmp_path)
    assert repinned == pinned()
    assert report == ["hmc: unchanged", "ac28-ch1: unchanged"]
    assert list(tmp_path.iterdir()) == []


def test_a_new_edition_is_pinned_and_the_corpus_version_goes_up(tmp_path: Path) -> None:
    amended = pdf_bytes([["one"], ["two"], ["three"]], info={"ModDate": "D:20261130090000Z"})
    repinned, report = run({HMC_URL: amended, CH1_URL: CH1}, tmp_path)
    assert repinned.corpus_version == 2
    hmc, ch1 = repinned.documents
    assert (hmc.sha256, hmc.pages, hmc.as_of) == (sha256(amended), 3, date(2026, 11, 30))
    assert (hmc.url, hmc.key_prefix, hmc.title) == (HMC_URL, "AC 27-2", pinned().documents[0].title)
    assert ch1 == pinned().documents[1]
    assert report[0] == (
        f"hmc: new edition: sha256 {sha256(HMC)[:12]} -> {sha256(amended)[:12]}, "
        "2 -> 3 pages, as of 2026-04-17 -> 2026-11-30 (from ModDate)"
    )
    assert report[1] == "ac28-ch1: unchanged"


@pytest.mark.parametrize(
    ("info", "headers", "expected", "source"),
    [
        ({"CreationDate": "D:20261101"}, {}, date(2026, 11, 1), "CreationDate"),
        (
            {"ModDate": "D:20261130", "CreationDate": "D:20261101"},
            {},
            date(2026, 11, 30),
            "ModDate",
        ),
        (
            {"ModDate": "not a date"},
            {"Last-Modified": "Tue, 01 Dec 2026 23:30:00 GMT"},
            date(2026, 12, 1),
            "Last-Modified",
        ),
        ({}, {"Last-Modified": "yesterday"}, TODAY, "today"),
        ({"ModDate": "D:20261341"}, {}, TODAY, "today"),
    ],
)
def test_the_date_comes_from_the_pdf_then_the_server_then_today(
    tmp_path: Path,
    info: dict[str, str],
    headers: dict[str, str],
    expected: date,
    source: str,
) -> None:
    amended = pdf_bytes([["one"], ["two"]], info=info)
    repinned, report = run({HMC_URL: amended, CH1_URL: CH1}, tmp_path, headers)
    assert repinned.documents[0].as_of == expected
    assert report[0].endswith(f"(from {source})")


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({CH1_URL: CH1}, f"hmc: {HMC_URL}: HTTP 404"),
        ({HMC_URL: b"<html>moved</html>", CH1_URL: CH1}, "not a PDF that PDFium can open"),
        ({HMC_URL: CH1, CH1_URL: CH1}, "share a sha256"),
    ],
)
def test_a_url_that_serves_no_new_pdf_stops_it(
    tmp_path: Path, files: dict[str, bytes], message: str
) -> None:
    with pytest.raises(repin.RepinError, match=message):
        run(files, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_url_that_answers_from_another_is_named(tmp_path: Path) -> None:
    mirror = "https://mirror.nyc.gov/hmc.pdf"
    amended = pdf_bytes([["one"], ["two"], ["three"]], info={"ModDate": "D:20261130"})
    _, report = run({mirror: HMC, CH1_URL: CH1}, tmp_path, moved={HMC_URL: mirror})
    assert report[0] == f"hmc: unchanged (served from {mirror})"
    _, report = run({mirror: amended, CH1_URL: CH1}, tmp_path, moved={HMC_URL: mirror})
    assert report[0].endswith(f"(from ModDate) (served from {mirror})")
    assert report[1] == "ac28-ch1: unchanged"


def test_an_http_hop_stops_it(tmp_path: Path) -> None:
    hop = "http://www.nyc.gov/hop/hmc.pdf"
    mirror = "https://mirror.example/hmc.pdf"
    with pytest.raises(repin.RepinError, match="redirected to http://, not https"):
        run({mirror: CH1, CH1_URL: CH1}, tmp_path, moved={HMC_URL: hop, hop: mirror})


def test_main_writes_the_manifest_only_when_something_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(dump_manifest(pinned()))
    files: dict[str, bytes] = {HMC_URL: HMC, CH1_URL: CH1}
    monkeypatch.setattr(repin, "client", lambda: serving(files))

    assert repin.main(["--manifest", str(path)]) == 0
    assert "nothing changed (corpus version 1)" in capsys.readouterr().out
    assert path.read_text() == dump_manifest(pinned())

    files[CH1_URL] = pdf_bytes([["three, amended"]], info={"ModDate": "D:20261201"})
    assert repin.main(["--manifest", str(path)]) == 0
    out = capsys.readouterr().out
    assert "manifest.json: corpus version 1 -> 2" in out
    assert "make corpus-verify" in out
    assert "make eval-retrieval" in out
    assert load_manifest(path).corpus_version == 2
    assert sorted(item.name for item in tmp_path.iterdir()) == ["manifest.json"]


def test_main_writes_nothing_when_a_url_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(dump_manifest(pinned()))
    monkeypatch.setattr(repin, "client", lambda: serving({HMC_URL: b"x" * 10, CH1_URL: CH1}))
    assert repin.main(["--manifest", str(path)]) == 1
    assert "nothing written" in capsys.readouterr().err
    assert path.read_text() == dump_manifest(pinned())


def test_the_manifest_is_replaced_whole_or_not_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(dump_manifest(pinned()))
    written = Path.write_text

    def half_then_fail(target: Path, data: str, *args: object, **kwargs: object) -> int:
        written(target, data[: len(data) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", half_then_fail)
    repinned = Manifest.model_validate({**pinned().model_dump(), "corpus_version": 2})
    with pytest.raises(OSError, match="disk full"):
        repin.write_manifest(path, repinned)
    monkeypatch.undo()
    assert path.read_text() == dump_manifest(pinned())


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("D:20260417132357-04'00'", date(2026, 4, 17)),
        ("D:20260417", date(2026, 4, 17)),
        (" D:20260417", date(2026, 4, 17)),
        ("D:2026", None),
        ("20260417", None),
        ("D:20260230", None),
        ("", None),
        (None, None),
    ],
)
def test_pdf_dates(value: object, expected: date | None) -> None:
    assert repin.pdf_date(value) == expected


def test_http_dates() -> None:
    assert repin.http_date("Tue, 01 Dec 2026 23:30:00 GMT") == date(2026, 12, 1)
    assert repin.http_date("Tue, 01 Dec 2026 23:30:00 -0500") == date(2026, 12, 2)
    assert repin.http_date("soon") is None
    assert repin.http_date(None) is None
