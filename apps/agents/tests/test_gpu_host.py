"""The shared GPU host (deploy/gpu-host) and the stack's proxy to it
(compose.remote-ollama.yaml), as the files are written.

Whether they behave so is for the CPU simulation docs/track6/evaluation.md records; no
test here needs a GPU, Docker or the network.
"""

import re
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]  # PyYAML comes with CrewAI, without stubs

REPO = Path(__file__).resolve().parents[3]
HOST = REPO / "deploy" / "gpu-host"
PINNED = re.compile(r"^[a-z0-9./-]+:[\w.-]+@sha256:[0-9a-f]{64}$")
# What a stack may ask the host, and what it must never.
INFERENCE = {
    "/api/version",
    "/api/tags",
    "/api/ps",
    "/api/show",
    "/api/embed",
    "/api/chat",
    "/api/generate",
    "/v1/chat/completions",
    "/v1/models",
}
NEVER = {"/api/pull", "/api/push", "/api/create", "/api/copy", "/api/delete", "/api/blobs"}


class _ComposeLoader(yaml.SafeLoader):  # type: ignore[misc]
    """Compose's merge tags (!reset, !override) read as the value they carry."""


def _tagged(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_scalar(node)


for _tag in ("!reset", "!override"):
    _ComposeLoader.add_constructor(_tag, _tagged)


def load(path: Path) -> dict[str, Any]:
    loaded = yaml.load(path.read_text(), Loader=_ComposeLoader)  # noqa: S506  # SafeLoader
    assert isinstance(loaded, dict)
    return loaded


STACK = load(REPO / "compose.yaml")["services"]
OVERLAY = load(REPO / "compose.remote-ollama.yaml")
PROXY = OVERLAY["services"]["ollama"]
GPU = load(HOST / "compose.yaml")
GPU_SERVICES = GPU["services"]
GATEWAY_CADDY = (HOST / "Caddyfile").read_text()
PROXY_CADDY = (REPO / "docker" / "remote-ollama" / "Caddyfile").read_text()


def test_the_proxy_takes_ollamas_place_on_the_airgap_with_no_port() -> None:
    assert set(PROXY["networks"]) == {"airgap", "gpu-lan"}
    assert "ports" not in PROXY
    assert PINNED.match(PROXY["image"])
    assert PROXY["depends_on"] == {}
    assert ":11434 {" in PROXY_CADDY


def test_the_proxy_holds_the_hosts_address_and_token_and_nothing_else() -> None:
    assert set(PROXY["environment"]) == {"OLLAMA_REMOTE_URL", "OLLAMA_REMOTE_TOKEN"}
    assert all(":?" in value for value in PROXY["environment"].values())
    caddyfile, ca = PROXY["volumes"]
    assert caddyfile == "./docker/remote-ollama/Caddyfile:/etc/caddy/Caddyfile:ro"
    # A missing CA file stops `up`; it never becomes an empty directory in its place.
    assert ca == {
        "type": "bind",
        "source": "${OLLAMA_REMOTE_CA:?set OLLAMA_REMOTE_CA, the GPU host's CA certificate}",
        "target": "/etc/caddy/remote-ca.pem",
        "read_only": True,
        "bind": {"create_host_path": False},
    }


def test_the_proxy_trusts_only_the_hosts_ca_and_adds_the_token() -> None:
    assert "tls_trust_pool file /etc/caddy/remote-ca.pem" in PROXY_CADDY
    assert 'header_up Authorization "Bearer {$OLLAMA_REMOTE_TOKEN}"' in PROXY_CADDY
    assert "tls_insecure_skip_verify" not in PROXY_CADDY + GATEWAY_CADDY
    assert "admin off" in PROXY_CADDY


def test_nothing_is_downloaded_by_a_stack_on_the_host() -> None:
    assert OVERLAY["services"]["ollama-pull"]["profiles"] == ["local-ollama"]
    assert set(OVERLAY["networks"]) == {"gpu-lan"}
    assert OVERLAY["networks"]["gpu-lan"] in ({}, None)


def test_the_hosts_ollama_has_no_port_and_no_route_out() -> None:
    ollama = GPU_SERVICES["ollama"]
    assert ollama["networks"] == ["backend"]
    assert GPU["networks"]["backend"] == {"internal": True}
    assert "ports" not in ollama
    assert ollama["gpus"] == "all"
    assert ollama["image"] == STACK["ollama"]["image"]
    assert ollama["environment"]["OLLAMA_NO_CLOUD"] == "1"
    assert (
        ollama["environment"]["LLAMA_ARG_CACHE_RAM"]
        == STACK["ollama"]["environment"]["LLAMA_ARG_CACHE_RAM"]
    )
    assert ollama["volumes"] == ["ollama-models:/models:ro"]


def test_only_the_hosts_pull_reaches_the_internet_with_the_stacks_pins() -> None:
    reaching = {name for name, s in GPU_SERVICES.items() if "egress" in s.get("networks", [])}
    assert reaching == {"ollama-pull"}
    pull = GPU_SERVICES["ollama-pull"]
    assert "../../docker/ollama/pull-models.sh:/pull/pull-models.sh:ro" in pull["volumes"]
    assert "../../apps/agents/agents/models.json:/pull/models.json:ro" in pull["volumes"]
    assert pull["environment"]["PULL_STRICT"] == "1"


def test_the_gateway_listens_on_the_lan_address_only() -> None:
    gateway = GPU_SERVICES["gateway"]
    (port,) = gateway["ports"]
    assert port.startswith("${GPU_HOST_BIND:?")
    assert port.endswith(":8443:8443")
    assert PINNED.match(gateway["image"])
    assert set(gateway["environment"]) == {"GPU_HOST_NAME", "OLLAMA_REMOTE_TOKEN"}


def gateway_route() -> list[str]:
    """The gateway's directives inside its one ``route`` block, top-level lines only."""
    body = GATEWAY_CADDY.split("\troute {\n", 1)[1]
    return [
        line.strip()
        for line in body.splitlines()
        if line.startswith("\t\t") and not line.startswith("\t\t\t")
    ]


def test_the_gateway_asks_for_the_token_before_anything_else() -> None:
    # Outside a route, Caddy runs directives in its own order (handle before respond),
    # not as written: run with a handle block, the inference paths answered without the
    # token. In a route they run as written, so the order below is the order served.
    assert "tls internal" in GATEWAY_CADDY
    assert '@anonymous not header Authorization "Bearer {$OLLAMA_REMOTE_TOKEN}"' in (GATEWAY_CADDY)
    assert GATEWAY_CADDY.count("route {") == 1
    code = [line for line in GATEWAY_CADDY.splitlines() if not line.strip().startswith("#")]
    assert not [line for line in code if "handle" in line]
    directives = [line.split(" {")[0] for line in gateway_route() if line != "}"]
    assert directives == [
        "respond @anonymous 401",
        "request_header @inference -Authorization",  # Ollama never sees the token
        "reverse_proxy @inference ollama:11434",
        "respond 403",
    ]


def test_the_gateway_serves_the_inference_api_and_nothing_else() -> None:
    (line,) = [line for line in GATEWAY_CADDY.splitlines() if "@inference path" in line]
    allowed = set(line.split("path", 1)[1].split())
    assert allowed == INFERENCE
    assert not allowed & NEVER
    assert gateway_route()[-1] == "respond 403"


def test_the_cpu_overlay_reads_a_stacks_models_and_downloads_nothing() -> None:
    cpu = load(HOST / "compose.cpu.yaml")
    assert cpu["services"]["ollama-pull"]["profiles"] == ["never"]
    assert cpu["services"]["ollama"]["gpus"] == []
    assert cpu["services"]["ollama"]["volumes"] == ["stack-models:/models:ro"]
    assert cpu["volumes"]["stack-models"]["external"] is True


def test_the_hosts_env_example_holds_no_token() -> None:
    values = dict(
        line.split("=", 1)
        for line in (HOST / "env.example").read_text().splitlines()
        if line and not line.startswith("#")
    )
    assert values["OLLAMA_REMOTE_TOKEN"] == ""
