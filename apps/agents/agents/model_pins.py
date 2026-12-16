"""The Ollama models Track 6 may run, each pinned by its manifest digest.

``models.json``, beside this file, maps a tag to its role and the sha256 of the manifest
the Ollama registry served for it. A library tag can be re-pushed, so a tag alone does
not say which weights run: ``ollama-pull`` refuses to download a tag that is not pinned
here and checks the digest of what arrived, and ``agents.preflight`` refuses a model
whose local digest differs.

``docker/ollama/pull-models.sh`` reads the same file without a JSON parser, so it keeps
one model per line, the tag and its digest together. A test holds it to that.
"""

from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, TypeAdapter

PINS_FILE: Final = Path(__file__).with_name("models.json")

Role = Literal["llm", "embedding", "vision"]


class Pin(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Role
    digest: Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]

    @property
    def hex(self) -> str:
        """The digest as Ollama's API reports it: 64 hex characters, no prefix."""
        return self.digest.removeprefix("sha256:")


_PINS: Final = TypeAdapter(dict[str, Pin])


def load_pins(path: Path = PINS_FILE) -> dict[str, Pin]:
    """Every pinned tag, read and checked."""
    return _PINS.validate_json(path.read_bytes())


def pinned_embedding(tag: str, path: Path = PINS_FILE) -> str | None:
    """The embedding model as the corpus records it ("tag@sha256:..."), or ``None`` when
    ``tag`` is not pinned as an embedding model."""
    pin = load_pins(path).get(tag)
    if pin is None or pin.role != "embedding":
        return None
    return f"{tag}@{pin.digest}"
