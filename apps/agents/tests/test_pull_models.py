"""docker/ollama/pull-models.sh, run under bash with a fake ``ollama`` on PATH.

The fake records each command. Its ``pull`` either fails as it does with no network, or
copies a model from a folder laid out like Ollama's own, so the script's digest checks
run on real files. Two layouts: the older one (manifests/ and blobs/), and Ollama 0.40's,
where manifests-v2/ links each tag to its manifest's blob and manifests/ holds a
rewritten copy whose bytes hash to something else.
"""

import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from agents.model_pins import PINS_FILE, load_pins

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "docker" / "ollama" / "pull-models.sh"

FAKE_OLLAMA = """#!/bin/bash
echo "$*" >>"$FAKE_OLLAMA_LOG"
case "$1" in
  serve) exec sleep 300 ;;
  list) exit 0 ;;
  pull)
    if [[ ${FAKE_PULL:-fail} == fail ]]; then
      echo "Error: pull model manifest: dial tcp: lookup registry.ollama.ai: no such host" >&2
      exit 1
    fi
    cp -r "$FAKE_REGISTRY"/. "$OLLAMA_MODELS"/ ;;
esac
"""


@dataclass
class Model:
    tag: str
    manifest: bytes
    blobs: dict[str, bytes]

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.manifest).hexdigest()

    def write(self, root: Path, *, skip_blob: bool = False, v2: bool = False) -> None:
        name, _, version = self.tag.partition(":")
        path = root / "manifests" / "registry.ollama.ai" / "library" / name / version
        path.parent.mkdir(parents=True, exist_ok=True)
        (root / "blobs").mkdir(exist_ok=True)
        if v2:
            # As Ollama 0.40 writes it: the manifest as a blob, a link to it, and a copy
            # in the older place with other bytes.
            (root / "blobs" / f"sha256-{self.digest}").write_bytes(self.manifest)
            link = root / "manifests-v2" / "ollama.com" / "library" / name / version
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(Path("../../../..") / "blobs" / f"sha256-{self.digest}")
            path.write_bytes(json.dumps(json.loads(self.manifest), indent=1).encode())
        else:
            path.write_bytes(self.manifest)
        for index, (digest, data) in enumerate(self.blobs.items()):
            if not (skip_blob and index == 0):
                (root / "blobs" / f"sha256-{digest}").write_bytes(data)


def model(tag: str) -> Model:
    layer, config = f"weights of {tag}".encode(), b'{"model_format":"gguf"}'
    blobs = {hashlib.sha256(data).hexdigest(): data for data in (layer, config)}
    digests = list(blobs)
    manifest = json.dumps(
        {
            "schemaVersion": 2,
            "config": {"digest": f"sha256:{digests[1]}", "size": len(config)},
            "layers": [{"digest": f"sha256:{digests[0]}", "size": len(layer)}],
        }
    ).encode()
    return Model(tag, manifest, blobs)


class Rig:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.models = root / "models"
        self.registry = root / "registry"
        self.log = root / "ollama.log"
        self.pins = root / "models.json"
        for folder in (self.models, self.registry, root / "bin", root / "tmp"):
            folder.mkdir()
        fake = root / "bin" / "ollama"
        fake.write_text(FAKE_OLLAMA)
        fake.chmod(0o755)
        self.log.touch()

    def pin(self, *entries: tuple[str, str, str]) -> None:
        lines = [
            f'  "{tag}": {{"role": "{role}", "digest": "sha256:{digest}"}}'
            for tag, role, digest in entries
        ]
        self.pins.write_text("{\n" + ",\n".join(lines) + "\n}\n")

    def run(self, llm: str, embed: str, **env: str) -> subprocess.CompletedProcess[str]:
        environment = {
            "PATH": f"{self.root / 'bin'}:/usr/bin:/bin",
            "TMPDIR": str(self.root / "tmp"),
            "OLLAMA_MODELS": str(self.models),
            "PULL_MODELS_JSON": str(self.pins),
            "AGENTS_LLM_MODEL": llm,
            "AGENTS_EMBED_MODEL": embed,
            "FAKE_OLLAMA_LOG": str(self.log),
            "FAKE_REGISTRY": str(self.registry),
            **env,
        }
        return subprocess.run(  # noqa: S603 - the repository's own script
            ["/bin/bash", str(SCRIPT)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def commands(self) -> list[str]:
        return self.log.read_text().splitlines()

    def status(self) -> str:
        return (self.models / ".pull-status").read_text()


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


LLM, EMBED = model("chat:4b"), model("embed:0.6b")


def test_models_on_disk_as_pinned_need_no_server_and_no_network(rig: Rig) -> None:
    rig.pin((LLM.tag, "llm", LLM.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.models)
    EMBED.write(rig.models)
    result = rig.run(LLM.tag, EMBED.tag)
    assert result.returncode == 0, result.stderr
    assert f"ollama-pull: {LLM.tag} is present ({LLM.digest[:12]})" in result.stdout
    assert rig.commands() == []
    assert rig.status().startswith("complete ")


def test_the_judge_is_pulled_with_the_stacks_models_and_empty_is_off(rig: Rig) -> None:
    judge = model("judge:14b")
    rig.pin(
        (LLM.tag, "llm", LLM.digest),
        (EMBED.tag, "embedding", EMBED.digest),
        (judge.tag, "llm", judge.digest),
    )
    LLM.write(rig.models)
    EMBED.write(rig.models)
    judge.write(rig.registry)

    pulled = rig.run(LLM.tag, EMBED.tag, AGENTS_JUDGE_MODEL=judge.tag, FAKE_PULL="ok")
    assert f"{judge.tag} pulled and verified" in pulled.stdout

    off = rig.run(LLM.tag, EMBED.tag, AGENTS_JUDGE_MODEL="")
    assert off.returncode == 0, off.stderr
    assert judge.tag not in off.stdout


def test_the_vision_model_is_pulled_when_named(rig: Rig) -> None:
    vision = model("vision:4b")
    rig.pin(
        (LLM.tag, "llm", LLM.digest),
        (EMBED.tag, "embedding", EMBED.digest),
        (vision.tag, "vision", vision.digest),
    )
    LLM.write(rig.models)
    EMBED.write(rig.models)
    vision.write(rig.registry)

    pulled = rig.run(LLM.tag, EMBED.tag, AGENTS_VISION_MODEL=vision.tag, FAKE_PULL="ok")
    assert f"{vision.tag} pulled and verified" in pulled.stdout


def test_models_in_ollamas_v2_layout_are_found_as_pinned(rig: Rig) -> None:
    rig.pin((LLM.tag, "llm", LLM.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.models, v2=True)
    EMBED.write(rig.models, v2=True)
    result = rig.run(LLM.tag, EMBED.tag)
    assert result.returncode == 0, result.stderr
    assert f"ollama-pull: {LLM.tag} is present ({LLM.digest[:12]})" in result.stdout
    assert rig.commands() == []
    assert rig.status().startswith("complete ")


def test_a_pull_in_the_v2_layout_is_checked_against_the_pin(rig: Rig) -> None:
    rig.pin((LLM.tag, "llm", LLM.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.registry, v2=True)
    EMBED.write(rig.models, v2=True)
    result = rig.run(LLM.tag, EMBED.tag, FAKE_PULL="ok", PULL_STRICT="1")
    assert result.returncode == 0, result.stdout
    assert f"{LLM.tag} pulled and verified" in result.stdout
    assert rig.status().startswith("complete ")


def test_a_tag_that_moved_is_not_accepted_in_the_v2_layout(rig: Rig) -> None:
    moved = model("chat:4b-reuploaded")
    rig.pin((LLM.tag, "llm", moved.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.registry, v2=True)
    EMBED.write(rig.models, v2=True)
    result = rig.run(LLM.tag, EMBED.tag, FAKE_PULL="ok", PULL_STRICT="1")
    assert result.returncode == 1
    assert f"{LLM.tag} arrived as {LLM.digest[:12]}" in result.stdout


def test_offline_with_a_model_missing_still_exits_0_and_says_so(rig: Rig) -> None:
    rig.pin((LLM.tag, "llm", LLM.digest), (EMBED.tag, "embedding", EMBED.digest))
    EMBED.write(rig.models)
    result = rig.run(LLM.tag, EMBED.tag)
    assert result.returncode == 0
    assert f"setup incomplete: the pull of {LLM.tag} failed (no network?)" in result.stdout
    assert rig.status().startswith("incomplete ")
    assert f"pull {LLM.tag}" in rig.commands()
    strict = rig.run(LLM.tag, EMBED.tag, PULL_STRICT="1")
    assert strict.returncode == 1


def test_a_pull_is_checked_against_the_pin(rig: Rig) -> None:
    rig.pin((LLM.tag, "llm", LLM.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.registry)
    EMBED.write(rig.registry)
    result = rig.run(LLM.tag, EMBED.tag, FAKE_PULL="ok")
    assert result.returncode == 0, result.stdout
    assert f"{LLM.tag} pulled and verified" in result.stdout
    assert rig.commands()[0] == "serve"
    assert rig.status().startswith("complete ")


def test_a_tag_that_moved_is_not_accepted(rig: Rig) -> None:
    moved = model("chat:4b-reuploaded")
    rig.pin((LLM.tag, "llm", moved.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.registry)  # the registry now serves other bytes under the same tag
    EMBED.write(rig.models)
    result = rig.run(LLM.tag, EMBED.tag, FAKE_PULL="ok", PULL_STRICT="1")
    assert result.returncode == 1
    assert f"{LLM.tag} arrived as {LLM.digest[:12]}" in result.stdout
    assert "the tag moved" in result.stdout


def test_an_unpinned_tag_is_never_pulled(rig: Rig) -> None:
    rig.pin((LLM.tag, "llm", LLM.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.models)
    EMBED.write(rig.models)
    result = rig.run(LLM.tag, EMBED.tag, OLLAMA_PULL_EXTRA="llama3:8b-cloud")
    assert result.returncode == 0
    assert "llama3:8b-cloud is not pinned in models.json" in result.stdout
    assert rig.commands() == []


def test_a_missing_blob_means_the_model_is_pulled_again(rig: Rig) -> None:
    rig.pin((LLM.tag, "llm", LLM.digest), (EMBED.tag, "embedding", EMBED.digest))
    LLM.write(rig.models, skip_blob=True)
    LLM.write(rig.registry)
    EMBED.write(rig.models)
    result = rig.run(LLM.tag, EMBED.tag, FAKE_PULL="ok")
    assert f"pull {LLM.tag}" in rig.commands()
    assert f"{LLM.tag} pulled and verified" in result.stdout


def test_the_real_pins_are_all_found(rig: Rig) -> None:
    tags = list(load_pins())
    result = rig.run(
        tags[0], tags[1], PULL_MODELS_JSON=str(PINS_FILE), OLLAMA_PULL_EXTRA=" ".join(tags[2:])
    )
    assert "is not pinned" not in result.stdout
    for tag in tags:
        assert f"the pull of {tag} failed" in result.stdout
