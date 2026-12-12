"""The local-only guard: what it refuses, what it lets through, and how it reports."""

import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import pytest

from agents import local_only
from agents.local_only import MARKER, EgressBlockedError, UnsafeEnvironmentError

# TEST-NET-3 (RFC 5737): reserved for documentation and never routed, so a test that
# slipped past the guard still could not reach anyone.
OUTSIDE = "203.0.113.1"
AGENTS_DIR = Path(__file__).resolve().parents[1]
STORAGE = {"CREWAI_STORAGE_DIR": "/var/lib/agents/crewai"}


def python(
    code: str, env: dict[str, str], cwd: Path = AGENTS_DIR
) -> subprocess.CompletedProcess[str]:
    """Run ``code`` in a fresh interpreter, which imports ``agents`` only if told to."""
    return subprocess.run(  # noqa: S603 - fixed interpreter; code comes from the tests
        [sys.executable, "-c", code],
        cwd=cwd,
        env={**env, "PYTHONPATH": str(AGENTS_DIR)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


# --- refused ------------------------------------------------------------------------


def test_a_connection_beyond_this_machine_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        with pytest.raises(EgressBlockedError) as refused:
            sock.connect((OUTSIDE, 443))
    # An OSError, so a library handles it like any network failure.
    assert isinstance(refused.value, PermissionError)
    assert f"{MARKER}: connect {OUTSIDE}:443 (thread MainThread)" in capsys.readouterr().err


def test_a_library_sees_the_refusal_as_a_network_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"http://{OUTSIDE}/", timeout=2)
    err = capsys.readouterr().err
    assert MARKER in err
    assert f"{OUTSIDE}:80" in err


def test_a_name_lookup_outside_the_stack_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(EgressBlockedError):
        socket.getaddrinfo("pypi.org", 443)
    with pytest.raises(EgressBlockedError):
        socket.gethostbyname("telemetry.crewai.com")
    with pytest.raises(EgressBlockedError):
        socket.gethostbyaddr("8.8.8.8")
    with pytest.raises(EgressBlockedError):
        socket.getnameinfo(("8.8.8.8", 53), 0)
    err = capsys.readouterr().err
    assert f"{MARKER}: lookup pypi.org:443" in err
    assert f"{MARKER}: lookup telemetry.crewai.com" in err


def test_a_datagram_beyond_this_machine_is_refused() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock,
        pytest.raises(EgressBlockedError),
    ):
        sock.sendto(b"x", (OUTSIDE, 53))


def test_the_report_names_the_thread(capsys: pytest.CaptureFixture[str]) -> None:
    refused: list[EgressBlockedError] = []

    def reach_out() -> None:
        try:
            socket.getaddrinfo("pypi.org", 443)
        except EgressBlockedError as error:
            refused.append(error)

    thread = threading.Thread(target=reach_out, name="worker-7")
    thread.start()
    thread.join()
    assert refused
    assert "(thread worker-7)" in capsys.readouterr().err


@pytest.mark.parametrize(
    "host",
    [
        OUTSIDE,
        "pypi.org",
        "ollama.com",
        "api.openai.com",
        "telemetry.crewai.com",
        "db.example.com",
        "ollama.attacker.example",
        "10.0.0.1",
        "192.168.1.20",
        "8.8.8.8",
        "2001:db8::1",
    ],
)
def test_everything_outside_the_machine_and_the_stack_is_outside(host: str) -> None:
    assert not local_only.is_allowed_host(host)


# --- allowed ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "LOCALHOST",
        "localhost.",
        "ollama",
        "db",
        "api",
        "127.0.0.1",
        "127.8.9.10",
        "::1",
        "::ffff:127.0.0.1",
        "0.0.0.0",  # noqa: S104 - an address checked, not a bind
        "::",
        "",
    ],
)
def test_this_machine_and_the_stacks_services_are_allowed(host: str) -> None:
    assert local_only.is_allowed_host(host)


def test_this_machines_own_name_is_allowed() -> None:
    assert local_only.is_allowed_host(socket.gethostname())


def test_loopback_connections_work() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        for host in ("127.0.0.1", "localhost"):
            with socket.create_connection((host, port), timeout=2):
                pass


def test_unix_sockets_work(tmp_path: Path) -> None:
    path = str(tmp_path / "s")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen()
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(path)


def test_addresses_the_stacks_names_resolve_to_are_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    address = "10.89.0.7"
    answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 11434))]

    def resolve(host: object, *rest: object) -> object:
        assert host in ("ollama", "pypi.org")
        return answer

    monkeypatch.setattr(local_only, "_resolve", resolve)
    monkeypatch.setattr(local_only, "_resolved_allowed", set())
    assert not local_only.is_allowed_host(address)

    assert socket.getaddrinfo("ollama", 11434) == answer
    assert local_only.is_allowed_host(address)
    with socket.socket(socket.AF_INET) as sock:
        local_only.audit_hook("socket.connect", (sock, (address, 11434)))
        with pytest.raises(EgressBlockedError):
            local_only.audit_hook("socket.connect", (sock, (OUTSIDE, 443)))


def test_an_outside_name_teaches_the_guard_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fake answers for any name, so only the guard's own rule keeps this address out.
    monkeypatch.setattr(local_only, "_resolve", lambda *_: [(2, 1, 6, "", ("10.1.1.1", 443))])
    monkeypatch.setattr(local_only, "_resolved_allowed", set())
    socket.getaddrinfo("pypi.org", 443)
    assert not local_only.is_allowed_host("10.1.1.1")


def test_installing_again_adds_no_second_hook(capsys: pytest.CaptureFixture[str]) -> None:
    local_only.install()
    with socket.socket() as sock, pytest.raises(EgressBlockedError):
        sock.settimeout(2)
        sock.connect((OUTSIDE, 443))
    assert capsys.readouterr().err.count(MARKER) == 1


# --- environment --------------------------------------------------------------------


def test_the_phone_home_switches_are_forced() -> None:
    for name, value in local_only.FORCED_ENVIRONMENT.items():
        assert os.environ[name] == value


def test_proxy_variables_are_removed() -> None:
    proxy = "http://127.0.0.1:3128"  # on loopback, a proxy would pass the audit hook
    names = sorted(local_only.CLEARED_ENVIRONMENT)
    probe = f"import os; print(sorted(set(os.environ) & set({names!r})))"
    environ = {**os.environ, **dict.fromkeys(names, proxy)}
    # The control: without the guard, the interpreter has them all.
    assert python(probe, environ).stdout.strip() == repr(names)
    result = python(f"import agents; {probe}", environ)
    assert result.stdout.strip() == "[]", result.stderr


@pytest.mark.parametrize("name", local_only.REFUSED_ENVIRONMENT)
def test_a_variable_for_a_hosted_service_is_refused(name: str) -> None:
    problems = local_only.environment_problems({name: "value-that-must-not-show", **STORAGE})
    assert len(problems) == 1
    assert problems[0].startswith(f"{name} is set")
    assert "value-that-must-not-show" not in problems[0]


def test_an_empty_variable_counts_as_unset() -> None:
    assert local_only.environment_problems({"OPENAI_API_KEY": "", "MODEL": " ", **STORAGE}) == []


@pytest.mark.parametrize("storage", [None, "", "crewai", "./crewai"])
def test_the_storage_folder_must_be_an_absolute_path(storage: str | None) -> None:
    environ = {} if storage is None else {"CREWAI_STORAGE_DIR": storage}
    with pytest.raises(UnsafeEnvironmentError, match="CREWAI_STORAGE_DIR must be an absolute"):
        local_only.check_environment(environ)


def test_import_stops_when_a_hosted_credential_is_set() -> None:
    result = python("import agents", {**os.environ, "OPENAI_API_KEY": "sk-not-a-real-key-0000"})
    assert result.returncode != 0
    assert "UnsafeEnvironmentError: OPENAI_API_KEY is set" in result.stderr
    assert "sk-not-a-real-key-0000" not in result.stderr + result.stdout


def test_import_stops_without_a_storage_folder() -> None:
    environ = {k: v for k, v in os.environ.items() if k != "CREWAI_STORAGE_DIR"}
    result = python("import agents", environ)
    assert result.returncode != 0
    assert "CREWAI_STORAGE_DIR must be an absolute path" in result.stderr


def test_dotenv_files_are_not_loaded(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("AGENTS_DOTENV_CANARY=loaded\n")
    probe = (
        "from dotenv import load_dotenv; load_dotenv(); import os; "
        "print(os.environ.get('AGENTS_DOTENV_CANARY'))"
    )
    environ = {k: v for k, v in os.environ.items() if k != "PYTHON_DOTENV_DISABLED"}
    without_guard = python(probe, environ, cwd=tmp_path)
    with_guard = python(f"import agents; {probe}", environ, cwd=tmp_path)
    # The control: without the guard, python-dotenv finds the file in the working folder.
    assert without_guard.stdout.strip() == "loaded", without_guard.stderr
    assert with_guard.stdout.strip() == "None", with_guard.stderr
