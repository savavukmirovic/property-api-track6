"""scripts/init-env.sh (`make env`), run on temporary files, never on the repository's .env."""

import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "init-env.sh"
RANDOM = re.compile(r"^[0-9a-f]{64}$")
# The service tokens the script generates, in the order it appends them.
GENERATED = ("AGENTS_API_TOKEN", "INTERNAL_API_TOKEN", "AUTH_SECRET")
EXAMPLE = """\
# Copy to .env and fill in.
POSTGRES_PASSWORD=change-me-locally
SOCRATA_APP_TOKEN=

AGENTS_API_TOKEN=
INTERNAL_API_TOKEN=
AUTH_SECRET=
LOG_LEVEL=INFO
"""


@dataclass
class Run:
    returncode: int
    output: str


@dataclass
class Rig:
    root: Path

    @property
    def env(self) -> Path:
        return self.root / ".env"

    @property
    def example(self) -> Path:
        return self.root / ".env.example"

    def run(self) -> Run:
        environment = {
            "PATH": os.environ["PATH"],
            "ENV_FILE": str(self.env),
            "ENV_EXAMPLE": str(self.example),
            "DATA_DIR": str(self.root / "data"),
        }
        done = subprocess.run(  # noqa: S603 - our own script, fixed arguments
            ["/bin/bash", str(SCRIPT)],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        return Run(done.returncode, done.stdout + done.stderr)

    def values(self) -> dict[str, str]:
        lines = self.env.read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line and line[0] != "#")


def assert_only_filled(before: str, after: str, keys: set[str]) -> None:
    """``after`` is ``before`` line for line, but each of ``keys`` holds a random value."""
    old_lines, new_lines = before.splitlines(), after.splitlines()
    assert len(new_lines) == len(old_lines)
    for old, new in zip(old_lines, new_lines, strict=True):
        key = old.split("=", 1)[0]
        if key in keys:
            assert new.startswith(f"{key}=")
            assert RANDOM.match(new.removeprefix(f"{key}="))
        else:
            assert new == old


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    rig = Rig(tmp_path)
    rig.example.write_text(EXAMPLE)
    return rig


def test_a_new_env_gets_its_own_database_password_and_tokens(rig: Rig) -> None:
    run = rig.run()

    assert run.returncode == 0
    values = rig.values()
    secrets = ("POSTGRES_PASSWORD", *GENERATED)
    for key in secrets:
        assert RANDOM.match(values[key]), key
        assert values[key] not in run.output
        assert key in run.output
    assert len({values[key] for key in secrets}) == len(secrets)
    assert stat.S_IMODE(rig.env.stat().st_mode) == 0o600
    assert_only_filled(EXAMPLE, rig.env.read_text(), set(secrets))


def test_a_second_run_changes_nothing(rig: Rig) -> None:
    assert rig.run().returncode == 0
    first = rig.env.read_bytes()

    run = rig.run()

    assert run.returncode == 0
    assert rig.env.read_bytes() == first
    assert "no value changed" in run.output


def test_an_existing_env_keeps_every_value_and_gets_only_what_it_lacks(rig: Rig) -> None:
    before = EXAMPLE.replace("SOCRATA_APP_TOKEN=", "SOCRATA_APP_TOKEN=mine")
    rig.env.write_text(before)
    rig.env.chmod(0o644)

    run = rig.run()

    assert run.returncode == 0
    assert_only_filled(before, rig.env.read_text(), set(GENERATED))
    assert rig.values()["POSTGRES_PASSWORD"] == "change-me-locally"
    assert stat.S_IMODE(rig.env.stat().st_mode) == 0o600
    assert "POSTGRES_PASSWORD" not in run.output


@pytest.mark.parametrize(
    "line", ['AGENTS_API_TOKEN=""', "AGENTS_API_TOKEN=''", "AGENTS_API_TOKEN=   "]
)
def test_quotes_or_spaces_alone_are_no_value(rig: Rig, line: str) -> None:
    rig.env.write_text(f"POSTGRES_PASSWORD=kept\n{line}\n")

    assert rig.run().returncode == 0

    assert RANDOM.match(rig.values()["AGENTS_API_TOKEN"])
    assert rig.values()["POSTGRES_PASSWORD"] == "kept"


def test_a_set_token_is_never_replaced(rig: Rig) -> None:
    rig.env.write_text(
        'POSTGRES_PASSWORD=kept\nAGENTS_API_TOKEN="chosen by hand"\nINTERNAL_API_TOKEN=mine\n'
        "AUTH_SECRET=also-mine\n"
    )
    before = rig.env.read_bytes()

    assert rig.run().returncode == 0

    assert rig.env.read_bytes() == before


def test_a_missing_key_is_added_at_the_end(rig: Rig) -> None:
    rig.env.write_text("POSTGRES_PASSWORD=kept\nLOG_LEVEL=DEBUG")

    assert rig.run().returncode == 0

    lines = rig.env.read_text().splitlines()
    assert lines[:2] == ["POSTGRES_PASSWORD=kept", "LOG_LEVEL=DEBUG"]
    assert len(lines) == 2 + len(GENERATED)
    for line, key in zip(lines[2:], GENERATED, strict=True):
        assert RANDOM.match(line.removeprefix(f"{key}="))


def test_a_linked_env_is_written_through_its_link(rig: Rig) -> None:
    target = rig.root / "real.env"
    target.write_text("POSTGRES_PASSWORD=kept\nAGENTS_API_TOKEN=\n")
    rig.env.symlink_to(target)

    assert rig.run().returncode == 0

    assert rig.env.is_symlink()
    assert RANDOM.match(rig.values()["AGENTS_API_TOKEN"])
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_the_document_folders_are_created(rig: Rig) -> None:
    assert rig.run().returncode == 0

    assert (rig.root / "data" / "deeds").is_dir()
    assert (rig.root / "data" / "golden" / "ocr").is_dir()


def test_without_an_example_nothing_is_created(rig: Rig) -> None:
    rig.example.unlink()

    run = rig.run()

    assert run.returncode == 1
    assert not rig.env.exists()


def test_the_tests_know_every_token_the_script_generates() -> None:
    [line] = [x for x in SCRIPT.read_text().splitlines() if x.startswith("generated=(")]
    assert tuple(line.removeprefix("generated=(").removesuffix(")").split()) == GENERATED
