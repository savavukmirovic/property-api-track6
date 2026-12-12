"""Shared setup for the agents tests.

The environment is set before ``agents`` is imported. CrewAI writes under HOME when it
is imported and into CREWAI_STORAGE_DIR when it runs, so both point into a temporary
folder that is removed at the end, and the tests never write into your home directory.
Importing ``agents`` then installs the local-only guard for the whole session: a test
that tries to reach beyond this machine fails.
"""

import atexit
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text

AGENTS_DIR = Path(__file__).resolve().parents[1]
API_DIR = AGENTS_DIR.parent / "api"

# The environment as the shell gave it. The API's migrations run with it, so uv finds
# its cache and its Python under the real home.
ORIGINAL_ENVIRONMENT = dict(os.environ)

_SANDBOX = Path(tempfile.mkdtemp(prefix="agents-tests-"))
atexit.register(shutil.rmtree, _SANDBOX, ignore_errors=True)
for _variable, _folder in {
    "HOME": "home",
    "XDG_CACHE_HOME": "home/.cache",
    "XDG_CONFIG_HOME": "home/.config",
    "XDG_DATA_HOME": "home/.local/share",
    "CREWAI_STORAGE_DIR": "crewai",
}.items():
    (_SANDBOX / _folder).mkdir(parents=True, exist_ok=True)
    os.environ[_variable] = str(_SANDBOX / _folder)

# The guard goes in only now, after the environment above is set.
import agents  # noqa: E402, F401
from agents.settings import ModelSettings, Settings  # noqa: E402
from tests.fake_ollama import FakeOllama  # noqa: E402


def uv_executable() -> str:
    """The uv running these tests, not the copy that crewai-cli puts into .venv/bin."""
    if found := ORIGINAL_ENVIRONMENT.get("UV"):
        return found
    venv_bin = (Path(sys.prefix) / "bin").resolve()
    for entry in ORIGINAL_ENVIRONMENT.get("PATH", "").split(os.pathsep):
        candidate = Path(entry) / "uv"
        if entry and Path(entry).resolve() != venv_bin and candidate.is_file():
            return str(candidate)
    raise RuntimeError("uv is not on PATH")


def api_alembic(*args: str, database: str | None = None) -> str:
    """Run Alembic in apps/api, the one migration history, and return its output."""
    environment = dict(ORIGINAL_ENVIRONMENT)
    if database is not None:
        environment["POSTGRES_DB"] = database
    command = [uv_executable(), "run", "--frozen", "--directory", str(API_DIR), "alembic"]
    result = subprocess.run(  # noqa: S603 - fixed command; arguments come from the tests
        [*command, *args],
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"alembic {' '.join(args)} failed in apps/api:\n{result.stderr[-4000:]}")
    return result.stdout


@pytest.fixture
def fake() -> Iterator[FakeOllama]:
    """A fake Ollama server on loopback (tests/fake_ollama.py)."""
    server = FakeOllama().start()
    yield server
    server.stop()


@pytest.fixture
def model_settings(fake: FakeOllama) -> ModelSettings:
    """The default models, served by ``fake``. Neither ``.env`` nor the shell changes them."""
    defaults = ModelSettings.model_fields
    return ModelSettings(
        _env_file=None,
        agents_ollama_url=fake.url,
        agents_llm_model=defaults["agents_llm_model"].default,
        agents_embed_model=defaults["agents_embed_model"].default,
    )


@contextlib.contextmanager
def throwaway_database(prefix: str) -> Iterator[Settings]:
    """A new database at the API's Alembic head, dropped at the end.

    The agents never migrate a database themselves: the schema has one history, in
    apps/api, and the agents tests run it the way the API tests do.
    """
    base = Settings()
    name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    admin = create_engine(base.for_database("postgres").database_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        api_alembic("upgrade", "head", database=name)
        yield base.for_database(name)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def migrated_db() -> Iterator[Settings]:
    """A throwaway database for this session. Tests that write roll their work back."""
    with throwaway_database("property_api_agents_test") as settings:
        yield settings


CORPUS_TABLES = (
    "corpus_documents",
    "corpus_pages",
    "corpus_page_readings",
    "code_sections",
    "code_chunks",
)
# A finding cites a code section, so these go with the corpus tables (migration 0013).
REPORT_TABLES = (
    "corrective_action_runs",
    "corrective_action_reports",
    "corrective_action_inputs",
    "corrective_action_findings",
    "corrective_action_run_steps",
    "corrective_action_reviews",
    "corrective_action_finding_reviews",
    "corrective_action_finding_judgements",
    "agents_worker_status",
    "bbl_fetches",
)


@pytest.fixture(scope="session")
def loader_db() -> Iterator[Settings]:
    """A second throwaway database, for the loaders, which commit their work. The tests
    on ``migrated_db`` find its corpus tables empty, whatever these leave."""
    with throwaway_database("property_api_agents_loader") as settings:
        yield settings


@pytest.fixture
def loader_engine(loader_db: Settings) -> Iterator[Engine]:
    """An engine on ``loader_db``, whose corpus and report tables are empty before and
    after."""
    engine = create_engine(loader_db.database_url)
    tables = ", ".join(CORPUS_TABLES + REPORT_TABLES)

    def empty() -> None:
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))

    empty()
    try:
        yield engine
    finally:
        empty()
        engine.dispose()
