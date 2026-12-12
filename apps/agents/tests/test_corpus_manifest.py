"""manifest.json pins the corpus, and the manifest's rules keep two documents apart."""

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pipelines.corpus.manifest import (
    ARTIFACTS_DIR,
    CORPUS_DIR,
    MANIFEST_FILE,
    SETUP_FILE,
    Artifact,
    Readiness,
    SetupStatus,
    artifacts_volume,
    corpus_volume,
    dump_manifest,
    is_pinned,
    load_manifest,
    plain,
    read_setup_status,
)
from tests.conftest import AGENTS_DIR
from tests.corpus_files import ARTIFACTS, document_entry, manifest, sha256


def entry(**changes: Any) -> dict[str, Any]:
    return {**document_entry("hmc", b"pdf", pages=2, key_prefix="AC 27-2"), **changes}


def test_the_committed_manifest_pins_the_four_documents_and_three_artifacts() -> None:
    pinned = load_manifest()
    assert [document.id for document in pinned.documents] == [
        "hmc",
        "ac28-ch1",
        "ac28-ch2",
        "ac28-ch3",
    ]
    assert [document.key_prefix for document in pinned.documents] == [
        "AC 27-2",
        "AC 28-1",
        "AC 28-2",
        "AC 28-3",
    ]
    assert sum(document.pages for document in pinned.documents) == 375
    assert [name for name, _ in pinned.artifacts.items()] == ["layout", "tableformer", "tokenizer"]
    assert pinned.artifacts.tokenizer.folder == "Qwen--Qwen3-Embedding-0.6B"


def test_the_committed_manifest_is_written_as_dump_manifest_writes_it() -> None:
    """corpus-repin rewrites the file: its diff then shows only what changed."""
    assert MANIFEST_FILE.read_text() == dump_manifest(load_manifest())


def test_a_citation_names_the_code_and_its_date() -> None:
    hmc = load_manifest().document("hmc")
    assert hmc.file_name == "hmc.pdf"
    assert hmc.edition == (
        "NYC Housing Maintenance Code (Administrative Code, Title 27, Chapter 2), PDF of 2026-04-17"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "HMC"},
        {"id": "../hmc"},
        {"url": "http://www.nyc.gov/hmc.pdf"},
        {"url": "https://www.nyc.gov/a b.pdf"},
        {"sha256": "A" * 64},
        {"pages": 0},
        {"key_prefix": "AC 27-1"},
        {"key_prefix": "AC 28-4"},
        {"key_prefix": "BC 28-1"},
        {"title": ""},
        {"running_heads": [""]},
        {"extra": "field"},
    ],
)
def test_a_document_entry_keeps_its_shape(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        manifest(entry(**changes))


@pytest.mark.parametrize("field", ["id", "url", "sha256", "key_prefix"])
def test_two_documents_never_share_an_identity(field: str) -> None:
    first = entry()
    second = document_entry("other", b"other", pages=1, key_prefix="AC 28-1")
    second[field] = first[field]
    with pytest.raises(ValidationError, match=f"share a {field}"):
        manifest(first, second)


@pytest.mark.parametrize(
    "name",
    [
        "/etc/passwd",
        "../config.json",
        "model\\config.json",
        " ",
        "a/../../b",
        ".",
        "model/./config.json",
        "model//config.json",
        "model/",
    ],
)
def test_an_artifact_file_stays_inside_its_folder(name: str) -> None:
    with pytest.raises(ValidationError, match="not a path inside"):
        Artifact.model_validate({**ARTIFACTS["layout"], "files": {name: "1" * 64}})


@pytest.mark.parametrize("name", ["*.safetensors", "model/config.jso?", "[ab].json"])
def test_an_artifact_file_is_a_name_not_a_pattern(name: str) -> None:
    """The Hub reads each name as a pattern: "*.safetensors" would fetch every model."""
    with pytest.raises(ValidationError, match="a pattern, not a file"):
        Artifact.model_validate({**ARTIFACTS["layout"], "files": {name: "1" * 64}})


@pytest.mark.parametrize("revision", ["main", "a" * 39, "A" * 40])
def test_an_artifact_is_pinned_to_a_commit(revision: str) -> None:
    with pytest.raises(ValidationError):
        Artifact.model_validate({**ARTIFACTS["layout"], "revision": revision})


def test_missing_files_names_what_is_absent_or_different(tmp_path: Path) -> None:
    artifact = Artifact.model_validate(
        {
            "repo": "docling-project/docling-models",
            "revision": "b" * 40,
            "files": {"a.json": sha256(b"a"), "sub/b.json": sha256(b"b"), "c.json": sha256(b"c")},
        }
    )
    folder = tmp_path / "docling-project--docling-models"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.json").write_bytes(b"a")
    (folder / "sub/b.json").write_bytes(b"changed")
    assert artifact.missing_files(tmp_path) == ["sub/b.json", "c.json"]
    assert is_pinned(folder / "a.json", sha256(b"a"))
    assert not is_pinned(folder, sha256(b"a"))


def test_dump_and_load_round_trip(tmp_path: Path) -> None:
    original = manifest(entry(), corpus_version=3)
    path = tmp_path / "manifest.json"
    path.write_text(dump_manifest(original))
    assert load_manifest(path) == original
    assert json.loads(path.read_text())["documents"][0]["as_of"] == "2026-04-17"


def test_setup_status_reads_back_and_names_what_is_missing(tmp_path: Path) -> None:
    assert read_setup_status(tmp_path) is None
    (tmp_path / SETUP_FILE).write_text("{not json")
    assert read_setup_status(tmp_path) is None
    status = SetupStatus(
        corpus_version=1,
        complete=False,
        checked_at=datetime(2026, 12, 11, tzinfo=UTC),
        documents={"hmc": Readiness(ready=False, detail="HTTP 404")},
        artifacts={"layout": Readiness(ready=True, detail="present")},
    )
    (tmp_path / SETUP_FILE).write_text(status.model_dump_json())
    assert read_setup_status(tmp_path) == status
    assert status.problems() == ["hmc: HTTP 404"]


def test_a_reason_is_kept_short_and_printable() -> None:
    assert plain("a\nb\tc  d") == "a b c d"
    assert plain("caf\N{LATIN SMALL LETTER E WITH ACUTE}\x1b[31m") == "caf??[31m"
    assert len(plain("x" * 1000)) == 300


def test_the_volumes_are_where_compose_mounts_them_unless_the_environment_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CORPUS_DIR", raising=False)
    monkeypatch.setenv("DOCLING_ARTIFACTS_PATH", "")
    assert (corpus_volume(), artifacts_volume()) == (CORPUS_DIR, ARTIFACTS_DIR)
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path / "corpus"))
    monkeypatch.setenv("DOCLING_ARTIFACTS_PATH", str(tmp_path / "docling"))
    assert (corpus_volume(), artifacts_volume()) == (tmp_path / "corpus", tmp_path / "docling")


def test_the_download_modules_never_import_the_agents_package() -> None:
    """Its guard refuses the internet, which these reach for."""
    code = (
        "import sys\n"
        "import pipelines.corpus.download, pipelines.corpus.repin\n"
        "print(sorted(m for m in sys.modules if m == 'agents' or m.startswith('agents.')))\n"
    )
    result = subprocess.run(  # noqa: S603 - this interpreter, fixed code
        [sys.executable, "-c", code],
        cwd=AGENTS_DIR,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    assert result.stdout.strip() == "[]"
