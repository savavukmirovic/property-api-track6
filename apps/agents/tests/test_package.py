"""``agents`` is this project's own package, and importing it installs the guard."""

import importlib.metadata
import os
import signal
import subprocess
import sys
from pathlib import Path

import agents
from agents import local_only

AGENTS_DIR = Path(__file__).resolve().parents[1]


def test_agents_is_this_projects_package() -> None:
    assert Path(agents.__file__).resolve().parent == AGENTS_DIR / "agents"


def test_no_installed_distribution_provides_a_package_named_agents() -> None:
    assert importlib.metadata.packages_distributions().get("agents") is None


def test_importing_agents_installs_the_guard() -> None:
    assert local_only.installed()


def test_crewai_starts_with_telemetry_off_and_leaves_signal_handlers_alone() -> None:
    # Imported here, after agents, as everywhere in this project.
    import crewai  # noqa: F401
    from crewai.telemetry.telemetry import Telemetry

    assert Telemetry().ready is False
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_the_self_check_imports_the_whole_stack_without_reaching_out() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "agents"],
        cwd=AGENTS_DIR,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    assert "local-only guard installed" in result.stdout
    assert local_only.MARKER not in result.stderr
