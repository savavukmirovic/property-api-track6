"""The local-only guard: Track 6 runs with the network unplugged.

``install()`` runs when the ``agents`` package is imported, before CrewAI, Docling or an
HTTP client is. It does three things:

1. It turns off every phone-home switch the stack is known to read: telemetry, tracing,
   version checks, Hugging Face downloads and ``.env`` loading (``import crewai`` calls
   ``load_dotenv()``, which would find the repository's ``.env``). A value already set is
   overwritten. Proxy variables are removed.
2. It refuses to start when a variable is set that would send work to a hosted service
   (an OpenAI key or endpoint, an Ollama cloud key, a CrewAI platform token), or when
   ``CREWAI_STORAGE_DIR`` is not an absolute path. CrewAI keeps task outputs, which
   hold violation data, in that folder.
3. It installs an audit hook (PEP 578) that refuses any name lookup, connection or
   datagram that is not for this machine or for one of the stack's own services
   (``ALLOWED_HOSTS``). A refused call raises ``EgressBlockedError``, an ``OSError``, so
   libraries treat it as a network failure. It also prints one line to stderr that
   starts with ``MARKER``, because libraries such as CrewAI swallow network errors, and
   ``make offline-check`` looks for that line.

The hook cannot see native code that opens its own sockets (libpq, onnxruntime's
telemetry) or child processes. The ``airgap`` network in compose is the control for
those; this guard is the second line, and the one that names the caller.

Code that downloads (``ollama-pull``, ``agents-setup``) must not import this package.
"""

import ipaddress
import os
import socket
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

MARKER: Final = "LOCAL-ONLY BLOCKED"

# The stack's own services, by their compose names. Anything else is outside.
ALLOWED_HOSTS: Final = frozenset({"localhost", "ollama", "db", "api"})

FORCED_ENVIRONMENT: Final[Mapping[str, str]] = {
    "CREWAI_DISABLE_TELEMETRY": "true",
    "CREWAI_DISABLE_TRACKING": "true",
    "CREWAI_DISABLE_VERSION_CHECK": "true",
    "CREWAI_TRACING_ENABLED": "false",
    "DO_NOT_TRACK": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "HF_HUB_OFFLINE": "1",
    "ORT_DISABLE_TELEMETRY": "1",
    "OTEL_SDK_DISABLED": "true",
    "PYTHON_DOTENV_DISABLED": "1",
}

# Read by CrewAI, the OpenAI SDK or Ollama's client. Each would let a call reach a hosted
# model or service. Track 6 sets none of them, so a non-empty value is a mistake.
REFUSED_ENVIRONMENT: Final = (
    "API_BASE",
    "BASE_URL",
    "CREWAI_ENTERPRISE_ACTION_AUTH_TOKEN",
    "CREWAI_EVAL_AWAITING_RUN",
    "CREWAI_PLUS_URL",
    "CREWAI_USER_PAT",
    "MODEL",
    "MODEL_NAME",
    "OLLAMA_API_KEY",
    "OPENAI_API_BASE",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_CUSTOM_HEADERS",
    "OPENAI_MODEL_NAME",
    "OPENAI_ORG_ID",
    "OPENAI_PROJECT_ID",
)

# A proxy would carry a client's requests through another process, which could forward
# them anywhere; one on loopback would pass the audit hook. Every request Track 6 makes is
# for this machine or the stack, so these are removed.
CLEARED_ENVIRONMENT: Final = (
    "ALL_PROXY",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "all_proxy",
    "https_proxy",
    "http_proxy",
)

STORAGE_VARIABLE: Final = "CREWAI_STORAGE_DIR"


class EgressBlockedError(PermissionError):
    """A name lookup, connection or datagram the local-only guard refused."""


class UnsafeEnvironmentError(RuntimeError):
    """The environment would send work off this machine, or store it somewhere unknown."""


def hosted_variables(environ: Mapping[str, str]) -> list[str]:
    """The names in ``REFUSED_ENVIRONMENT`` that ``environ`` sets to a non-empty value."""
    return [name for name in REFUSED_ENVIRONMENT if environ.get(name, "").strip()]


def environment_problems(environ: Mapping[str, str]) -> list[str]:
    """What is wrong with ``environ`` for a local-only run. Names only, never values."""
    problems = [
        f"{name} is set. Track 6 never uses a hosted model or service; unset it"
        for name in hosted_variables(environ)
    ]
    storage = environ.get(STORAGE_VARIABLE, "")
    if not storage or not Path(storage).is_absolute():
        problems.append(
            f"{STORAGE_VARIABLE} must be an absolute path. CrewAI keeps task outputs there, "
            "and they hold violation data (the image sets /var/lib/agents/crewai)"
        )
    return problems


def check_environment(environ: Mapping[str, str]) -> None:
    """Raise ``UnsafeEnvironmentError`` if ``environ`` is not fit for a local-only run."""
    problems = environment_problems(environ)
    if problems:
        raise UnsafeEnvironmentError("; ".join(problems))


# IP addresses that an allowed name resolved to. In compose, ``db`` and ``ollama`` resolve
# to container addresses, and a connection sees only the address.
_resolved_allowed: set[str] = set()
# The machine's own name: some libraries look it up, and that never leaves the machine.
_own_names: set[str] = set()
# The resolver the guard wraps; tests replace it to fake an answer.
_resolve = socket.getaddrinfo
_installed = False
_install_lock = threading.Lock()


def _text(host: object) -> str | None:
    if isinstance(host, str):
        return host
    if isinstance(host, bytes | bytearray):
        try:
            return bytes(host).decode("ascii")
        except UnicodeDecodeError:
            return None
    return None


def is_allowed_host(host: str) -> bool:
    """True for loopback, this machine's own name and the stack's services."""
    if host == "":
        return True  # Python reads an empty host as the unspecified address
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        name = host.rstrip(".").lower()
        return name in ALLOWED_HOSTS or name in _own_names
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_loopback or address.is_unspecified:
        return True  # a connection to 0.0.0.0 or :: reaches this machine
    return str(address) in _resolved_allowed


def _refuse(action: str, target: str) -> None:
    thread = threading.current_thread().name
    sys.stderr.write(f"{MARKER}: {action} {target} (thread {thread})\n")
    sys.stderr.flush()
    raise EgressBlockedError(f"{MARKER}: {action} {target}. Track 6 runs local only")


def _check_host(action: str, host: object, port: object = None) -> None:
    text = _text(host)
    if text is not None and is_allowed_host(text):
        return
    target = repr(host) if text is None else text
    if port is not None:
        target = f"{target}:{port}"
    _refuse(action, target)


def _check_address(action: str, sock: object, address: object) -> None:
    family = getattr(sock, "family", None)
    if family not in (socket.AF_INET, socket.AF_INET6):
        return  # AF_UNIX, netlink and the like stay on this machine
    if isinstance(address, tuple) and len(address) >= 2:
        _check_host(action, address[0], address[1])
    elif address is not None:
        _refuse(action, repr(address))


def audit_hook(event: str, args: tuple[object, ...]) -> None:
    """The PEP 578 hook. Socket creation and ``bind`` are never refused."""
    if not event.startswith("socket."):
        return
    if event == "socket.getaddrinfo":
        if args[0] is not None:  # None asks for a local, passive address
            _check_host("lookup", args[0], args[1])
    elif event in ("socket.gethostbyname", "socket.gethostbyaddr"):
        _check_host("lookup", args[0])
    elif event == "socket.getnameinfo":
        sockaddr = args[0]
        if isinstance(sockaddr, tuple) and sockaddr:
            _check_host("lookup", sockaddr[0])
    elif event == "socket.connect":
        _check_address("connect", args[0], args[1])
    elif event in ("socket.sendto", "socket.sendmsg"):
        _check_address("send", args[0], args[1])


def _recording_getaddrinfo(*args: Any, **kwargs: Any) -> Any:
    """``socket.getaddrinfo`` that remembers what the stack's own names resolve to.

    It takes whatever ``socket.getaddrinfo`` takes, and returns its answer unchanged.
    """
    results = _resolve(*args, **kwargs)
    name = _text(args[0] if args else kwargs.get("host"))
    if name is not None and is_allowed_host(name):
        for entry in results:
            sockaddr = entry[4]
            if isinstance(sockaddr, tuple) and sockaddr and isinstance(sockaddr[0], str):
                _resolved_allowed.add(sockaddr[0].split("%", 1)[0])
    return results


def installed() -> bool:
    """True once ``install()`` has run in this process."""
    return _installed


def install() -> None:
    """Force the environment, check it, and install the audit hook. Safe to call again."""
    global _installed
    with _install_lock:
        if _installed:
            return
        os.environ.update(FORCED_ENVIRONMENT)
        for name in CLEARED_ENVIRONMENT:
            os.environ.pop(name, None)
        check_environment(os.environ)
        _own_names.add(socket.gethostname().lower())
        socket.getaddrinfo = _recording_getaddrinfo
        sys.addaudithook(audit_hook)
        _installed = True
