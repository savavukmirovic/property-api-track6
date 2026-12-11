"""models.json pins every model the stack may run, in a layout the pull script can read."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from agents.model_pins import PINS_FILE, load_pins
from agents.settings import ModelSettings


def test_every_pin_is_a_role_and_a_full_sha256() -> None:
    pins = load_pins()
    assert pins
    for pin in pins.values():
        assert pin.role in ("llm", "embedding")
        assert len(pin.hex) == 64


def test_the_default_models_are_pinned_for_their_roles() -> None:
    pins = load_pins()
    defaults = ModelSettings.model_fields
    assert pins[defaults["agents_llm_model"].default].role == "llm"
    assert pins[defaults["agents_embed_model"].default].role == "embedding"


def test_each_model_is_on_one_line_with_its_digest() -> None:
    # docker/ollama/pull-models.sh finds a digest with grep on the tag's line.
    lines = PINS_FILE.read_text().splitlines()
    for tag, pin in load_pins().items():
        [line] = [line for line in lines if f'"{tag}":' in line]
        assert pin.digest in line


def test_a_malformed_pin_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "models.json"
    bad.write_text('{"x:1b": {"role": "llm", "digest": "sha256:abc"}}')
    with pytest.raises(ValidationError):
        load_pins(bad)
    bad.write_text('{"x:1b": {"role": "vision", "digest": "sha256:' + "0" * 64 + '"}}')
    with pytest.raises(ValidationError):
        load_pins(bad)
