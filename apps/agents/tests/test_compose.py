"""compose.yaml keeps Track 6 on its networks, with what each service needs and no more.

These read the files as written. Whether the networks behave as declared is for
``make offline-check`` and ``make offline-drill``, on a running stack.
"""

import re
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]  # PyYAML comes with CrewAI, without stubs

from agents import local_only
from agents.llm import CONTEXT_LENGTH
from agents.settings import ModelSettings, WorkerSettings
from pipelines.corpus import manifest, ocr_deeds

REPO = Path(__file__).resolve().parents[3]
TRACK6 = ("ollama-pull", "ollama", "agents-setup", "corpus-load", "agents")
# Each init service that downloads, and the volumes it downloads into.
DOWNLOADERS = {
    "ollama-pull": {"ollama-models"},
    "agents-setup": {"corpus-files", "docling-artifacts"},
}
AIRGAPPED = ("ollama", "corpus-load", "agents")
V1 = ("migrate", "bff", "web")
DB_LOGIN = {"POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"}
SECRET = re.compile(r"POSTGRES|PASSWORD|SECRET|TOKEN|KEY|HASH")


def load(name: str) -> dict[str, Any]:
    loaded = yaml.safe_load((REPO / name).read_text())
    assert isinstance(loaded, dict)
    return loaded


COMPOSE = load("compose.yaml")
SERVICES: dict[str, dict[str, Any]] = COMPOSE["services"]


def networks(service: str) -> set[str]:
    return set(SERVICES[service].get("networks", ["default"]))


def environment(service: str) -> dict[str, str]:
    return {str(k): str(v) for k, v in SERVICES[service].get("environment", {}).items()}


def volumes(service: str) -> list[str]:
    found = SERVICES[service].get("volumes", [])
    assert all(isinstance(volume, str) for volume in found), "short syntax only"
    return list(found)


def depends(service: str, on: str) -> str:
    """The condition ``service`` waits for ``on`` with."""
    return str(SERVICES[service]["depends_on"][on]["condition"])


def default_of(value: str) -> str:
    """The default in ``${NAME:-default}`` or ``${NAME-default}`` (the default only when
    NAME is unset: an empty value stays empty), or the value itself."""
    match = re.fullmatch(r"\$\{\w+:?-(.*)\}", value)
    return match.group(1) if match else value


def test_airgap_has_no_route_out_and_egress_has_one() -> None:
    assert COMPOSE["networks"]["airgap"]["internal"] is True
    assert not (COMPOSE["networks"]["egress"] or {}).get("internal", False)


def test_only_the_downloaders_reach_the_internet_and_they_see_nothing_else() -> None:
    on_egress = {name for name in SERVICES if "egress" in networks(name)}
    assert on_egress == set(DOWNLOADERS)
    for name in DOWNLOADERS:
        assert networks(name) == {"egress"}


def test_the_downloaders_get_no_credentials_and_no_data() -> None:
    for name, own in DOWNLOADERS.items():
        assert not [key for key in environment(name) if SECRET.search(key)]
        for volume in volumes(name):
            source = volume.split(":")[0]
            assert source in own or volume.endswith(":ro"), volume
            # Not even read-only: ./data holds the deeds.
            assert source.removeprefix("./").split("/")[0] != "data", volume


def test_only_its_downloader_writes_a_download_volume() -> None:
    for name in SERVICES:
        for volume in volumes(name):
            for downloader, own in DOWNLOADERS.items():
                if volume.split(":")[0] in own and name != downloader:
                    assert volume.endswith(":ro"), (name, volume)


def test_track6_runs_on_airgap_only_and_publishes_nothing() -> None:
    for name in AIRGAPPED:
        assert networks(name) == {"airgap"}
        assert "ports" not in SERVICES[name]


def test_every_track6_service_has_a_memory_limit() -> None:
    for name in TRACK6:
        assert SERVICES[name].get("mem_limit"), name


def test_corpus_load_gets_the_database_login_and_no_other_secret() -> None:
    env = environment("corpus-load")
    assert set(env) == DB_LOGIN | {
        "AGENTS_LLM_MODEL",
        "AGENTS_EMBED_MODEL",
        "AGENTS_JUDGE_MODEL",
        "AGENTS_VISION_MODEL",
        "AGENTS_OLLAMA_URL",
        "AGENTS_OCR_ESCALATE_BELOW",
        "CORPUS_DIR",
        "DOCLING_ARTIFACTS_PATH",
        "DEEDS_DIR",
        "HF_HUB_OFFLINE",
    }
    assert env["HF_HUB_OFFLINE"] == "1"
    assert env["DEEDS_DIR"] == str(ocr_deeds.DEEDS_DIR)


def test_the_worker_gets_the_database_login_and_the_agents_token_only() -> None:
    env = environment("agents")
    assert set(env) == DB_LOGIN | {
        "AGENTS_LLM_MODEL",
        "AGENTS_EMBED_MODEL",
        "AGENTS_JUDGE_MODEL",
        "AGENTS_VISION_MODEL",
        "AGENTS_OLLAMA_URL",
        "AGENTS_API_URL",
        "AGENTS_API_TOKEN",
        "AGENTS_LLM_TIMEOUT",
    }
    assert env["AGENTS_API_URL"] == WorkerSettings.model_fields["agents_api_url"].default
    # Empty when .env has none: the worker then reports api_token_missing and waits.
    assert env["AGENTS_API_TOKEN"] == "${AGENTS_API_TOKEN:-}"
    secrets = {name for name in env if SECRET.search(name)}
    assert secrets == DB_LOGIN | {"AGENTS_API_TOKEN"}
    assert "INTERNAL_API_TOKEN" not in env


def test_the_worker_runs_until_stopped_and_reports_its_health() -> None:
    agents = SERVICES["agents"]
    assert agents["command"] == ["python", "-m", "agents.worker"]
    assert agents["restart"] == "unless-stopped"
    assert agents["healthcheck"]["test"] == ["CMD", "python", "-m", "agents.worker", "--health"]
    assert not volumes("agents")  # no corpus files and no deeds: it reads the database


def test_agents_setup_fills_the_corpus_volumes_and_corpus_load_only_reads_them() -> None:
    assert volumes("agents-setup") == [
        f"corpus-files:{manifest.CORPUS_DIR}",
        f"docling-artifacts:{manifest.ARTIFACTS_DIR}",
    ]
    assert volumes("corpus-load") == [
        f"corpus-files:{manifest.CORPUS_DIR}:ro",
        f"docling-artifacts:{manifest.ARTIFACTS_DIR}:ro",
        f"./data/deeds:{ocr_deeds.DEEDS_DIR}:ro",  # the deeds, read only
    ]
    for name in ("agents-setup", "corpus-load"):
        env = environment(name)
        assert env["CORPUS_DIR"] == str(manifest.CORPUS_DIR)
        assert env["DOCLING_ARTIFACTS_PATH"] == str(manifest.ARTIFACTS_DIR)


def test_up_downloads_then_loads_and_neither_stops_it() -> None:
    assert SERVICES["agents-setup"]["command"] == ["python", "-m", "pipelines.corpus.download"]
    command = SERVICES["corpus-load"]["command"]
    assert command[:3] == ["python", "-m", "pipelines.corpus.load_code"]
    # It writes, and an incomplete setup or a busy worker exits 0 (no --strict).
    assert "--no-dry-run" in command
    assert "--deeds" in command  # then the deed PDFs, under the same lock
    assert "--strict" not in command


def test_the_database_and_the_api_are_reachable_from_airgap() -> None:
    for name in ("db", "api"):
        assert networks(name) == {"default", "airgap"}
    for name in V1:
        assert networks(name) == {"default"}


def test_no_service_is_given_a_hosted_credential() -> None:
    for name in SERVICES:
        assert not set(environment(name)) & set(local_only.REFUSED_ENVIRONMENT), name


def test_the_server_context_is_the_one_the_client_budgets() -> None:
    assert environment("ollama")["OLLAMA_CONTEXT_LENGTH"] == str(CONTEXT_LENGTH)


def test_the_runners_prompt_cache_is_off() -> None:
    # llama-server's default, up to 8192 MiB, took gemma4's runner past the 16 GiB cap.
    assert environment("ollama")["LLAMA_ARG_CACHE_RAM"] == "0"


def test_both_ollama_services_share_one_pinned_image_and_never_prune_or_go_cloud() -> None:
    assert SERVICES["ollama"]["image"] == SERVICES["ollama-pull"]["image"]
    assert "@sha256:" in SERVICES["ollama"]["image"]
    for name in ("ollama", "ollama-pull"):
        assert environment(name)["OLLAMA_NOPRUNE"] == "1"
        assert environment(name)["OLLAMA_NO_CLOUD"] == "1"
        assert environment(name)["OLLAMA_MODELS"] == "/models"
    assert "ollama-models:/models:ro" in SERVICES["ollama"]["volumes"]
    assert "ollama-models:/models" in SERVICES["ollama-pull"]["volumes"]


def test_the_model_defaults_match_the_settings() -> None:
    fields = ModelSettings.model_fields
    for name in ("ollama-pull", "corpus-load", "agents"):
        env = environment(name)
        assert default_of(env["AGENTS_LLM_MODEL"]) == fields["agents_llm_model"].default
        assert default_of(env["AGENTS_EMBED_MODEL"]) == fields["agents_embed_model"].default
        assert default_of(env["AGENTS_JUDGE_MODEL"]) == fields["agents_judge_model"].default
        assert default_of(env["AGENTS_VISION_MODEL"]) == fields["agents_vision_model"].default
    escalate = environment("corpus-load")["AGENTS_OCR_ESCALATE_BELOW"]
    assert float(default_of(escalate)) == fields["agents_ocr_escalate_below"].default
    for name in ("corpus-load", "agents"):
        assert environment(name)["AGENTS_OLLAMA_URL"] == fields["agents_ollama_url"].default


def test_an_empty_judge_in_env_turns_the_judge_off() -> None:
    # ${NAME-default}: an empty AGENTS_JUDGE_MODEL in .env stays empty, so it is off.
    assert environment("agents")["AGENTS_JUDGE_MODEL"].startswith("${AGENTS_JUDGE_MODEL-")


def test_an_empty_vision_model_in_env_turns_the_ocr_escalation_off() -> None:
    # ${NAME-default}: an empty AGENTS_VISION_MODEL in .env stays empty, so it is off.
    assert environment("corpus-load")["AGENTS_VISION_MODEL"].startswith("${AGENTS_VISION_MODEL-")


def test_the_order_is_download_then_serve_then_load_then_agents() -> None:
    assert depends("ollama", "ollama-pull") == "service_completed_successfully"
    assert depends("corpus-load", "agents-setup") == "service_completed_successfully"
    assert depends("corpus-load", "migrate") == "service_completed_successfully"
    assert depends("corpus-load", "ollama") == "service_healthy"
    assert depends("agents", "migrate") == "service_completed_successfully"
    assert depends("agents", "ollama") == "service_healthy"
    assert depends("agents", "corpus-load") == "service_completed_successfully"
    for name in ("api", "bff", "web"):
        assert not set(SERVICES[name].get("depends_on", {})) & set(TRACK6)


def test_the_offline_overlay_closes_every_other_network() -> None:
    overlay = load("compose.offline.yaml")["networks"]
    assert overlay["default"]["internal"] is True
    assert overlay["egress"]["internal"] is True


def test_the_dev_override_runs_the_worker_on_this_machines_code_read_only() -> None:
    mounts = load("compose.override.yaml")["services"]["agents"]["volumes"]
    assert mounts == [
        f"./apps/agents/{folder}:/app/{folder}:ro" for folder in ("agents", "pipelines", "evals")
    ]


def test_only_the_api_and_the_bff_hold_the_reviewers_internal_token() -> None:
    holders = {name for name in SERVICES if "INTERNAL_API_TOKEN" in environment(name)}
    assert holders == {"api", "bff"}
    for name in holders:
        assert environment(name)["INTERNAL_API_TOKEN"] == "${INTERNAL_API_TOKEN:-}"


def test_only_the_bff_knows_the_session_secret_and_the_reviewer() -> None:
    keys = {"AUTH_SECRET", "REVIEWER_EMAIL", "REVIEWER_NAME", "REVIEWER_PASSWORD_HASH"}
    for name in SERVICES:
        held = keys & set(environment(name))
        assert held == (keys if name == "bff" else set()), name


def test_the_demo_seed_gets_the_database_login_only_and_the_api_waits_for_it() -> None:
    env = environment("demo-seed")
    assert {name for name in env if SECRET.search(name)} == DB_LOGIN
    assert set(env) == DB_LOGIN | {"LOG_LEVEL", "DEMO_BBLS"}
    assert env["DEMO_BBLS"] == "${DEMO_BBLS:-}"
    assert SERVICES["demo-seed"]["command"] == ["python", "-m", "pipelines.demo_seed"]
    # Online, on the default network only: it fetches public data and publishes nothing.
    assert networks("demo-seed") == {"default"}
    assert "ports" not in SERVICES["demo-seed"]
    assert SERVICES["demo-seed"]["restart"] == "no"
    assert depends("demo-seed", "migrate") == "service_completed_successfully"
    assert depends("api", "demo-seed") == "service_completed_successfully"


def test_the_dev_override_runs_the_seed_on_this_machines_code_read_only() -> None:
    mounts = load("compose.override.yaml")["services"]["demo-seed"]["volumes"]
    assert mounts == [f"./apps/api/{folder}:/app/{folder}:ro" for folder in ("app", "pipelines")]


def test_env_example_names_every_variable_compose_reads() -> None:
    """A fresh clone's `make env` starts from .env.example, so it names every variable
    compose reads: set, or commented out with its default."""
    read: set[str] = set()
    for name in ("compose.yaml", "compose.override.yaml", "compose.offline.yaml"):
        read |= set(re.findall(r"\$\{(\w+)", (REPO / name).read_text()))
    read |= set(re.findall(r"\$\{(\w+)", (REPO / "compose.gpu.yaml").read_text()))
    example = (REPO / ".env.example").read_text()
    named = set(re.findall(r"^#? ?(\w+)=", example, flags=re.MULTILINE))
    assert read - named == set()
