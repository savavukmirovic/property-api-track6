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
from agents.settings import ModelSettings

REPO = Path(__file__).resolve().parents[3]
TRACK6 = ("ollama-pull", "ollama", "agents")
DOWNLOADERS = ("ollama-pull",)
V1 = ("migrate", "bff", "web")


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


def default_of(value: str) -> str:
    """The default in ``${NAME:-default}``, or the value itself."""
    match = re.fullmatch(r"\$\{\w+:-(.*)\}", value)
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
    secret = re.compile(r"POSTGRES|PASSWORD|SECRET|TOKEN|KEY|HASH")
    for name in DOWNLOADERS:
        assert not [key for key in environment(name) if secret.search(key)]
        for volume in SERVICES[name].get("volumes", []):
            assert volume.startswith("ollama-models:") or volume.endswith(":ro"), volume


def test_track6_runs_on_airgap_only_and_publishes_nothing() -> None:
    for name in ("ollama", "agents"):
        assert networks(name) == {"airgap"}
        assert "ports" not in SERVICES[name]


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
    for name in ("ollama-pull", "agents"):
        env = environment(name)
        assert default_of(env["AGENTS_LLM_MODEL"]) == fields["agents_llm_model"].default
        assert default_of(env["AGENTS_EMBED_MODEL"]) == fields["agents_embed_model"].default
    assert environment("agents")["AGENTS_OLLAMA_URL"] == fields["agents_ollama_url"].default


def test_the_order_is_pull_then_serve_then_agents() -> None:
    pull = SERVICES["ollama"]["depends_on"]["ollama-pull"]["condition"]
    assert pull == "service_completed_successfully"
    assert SERVICES["agents"]["depends_on"]["ollama"]["condition"] == "service_healthy"
    for name in ("api", "bff", "web"):
        assert not set(SERVICES[name].get("depends_on", {})) & set(TRACK6)


def test_the_offline_overlay_closes_every_other_network() -> None:
    overlay = load("compose.offline.yaml")["networks"]
    assert overlay["default"]["internal"] is True
    assert overlay["egress"]["internal"] is True
