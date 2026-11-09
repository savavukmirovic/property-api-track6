"""Socrata PLUTO source rows for tests.

The base row is the recorded ``64uk-42ks`` fixture. Overrides build a second
row without hand-writing a fixture dict.
"""

import json
from pathlib import Path
from typing import Any

_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "socrata" / "64uk-42ks.json"


def pluto_socrata_row(**overrides: Any) -> dict[str, Any]:
    """Return a copy of the recorded PLUTO row, with ``overrides`` applied."""
    recorded: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))[0]
    return {**recorded, **overrides}
