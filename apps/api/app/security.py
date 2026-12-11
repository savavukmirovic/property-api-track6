"""Service tokens: callers the API trusts by a shared secret, each for its own routes.

The API has no user accounts. A route that serves one internal caller takes that caller's
token in a header and nothing else; no token opens another caller's routes. A token that
is not configured matches nothing, so such a route refuses every request (fail closed).

- ``X-Agents-Token``: the Track 6 agents, for the violation records only.
- ``X-Internal-Token``: the BFF, for the reviewer's corrective-action routes. The BFF
  sends it only for a signed-in reviewer, whose role it checks; with it come the
  reviewer's identity headers, which the API trusts only together with the token.
"""

import hmac
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import unquote

from fastapi import Depends, Header, Security
from fastapi.security import APIKeyHeader
from pydantic import SecretStr

from app.deps import SettingsDep
from app.errors import AppError
from app.schemas.errors import ErrorCode

AGENTS_TOKEN_HEADER = "X-Agents-Token"  # noqa: S105 - the header's name, not a secret

_agents_token = APIKeyHeader(
    name=AGENTS_TOKEN_HEADER,
    scheme_name="AgentsToken",
    description="The Track 6 agents' token (AGENTS_API_TOKEN). It opens the agents' routes only.",
    auto_error=False,
)


def token_matches(given: str | None, expected: SecretStr | None) -> bool:
    """Whether ``given`` is the configured token, compared in constant time.

    Nothing matches a token that is not configured, not even an empty header.
    """
    if expected is None or given is None:
        return False
    return hmac.compare_digest(given.encode(), expected.get_secret_value().encode())


def require_agents_caller(
    settings: SettingsDep, token: Annotated[str | None, Security(_agents_token)]
) -> None:
    if not token_matches(token, settings.agents_api_token):
        raise AppError(ErrorCode.UNAUTHORIZED, f"A valid {AGENTS_TOKEN_HEADER} header is required")


AgentsCallerDep = Annotated[None, Depends(require_agents_caller)]


INTERNAL_TOKEN_HEADER = "X-Internal-Token"  # noqa: S105 - the header's name, not a secret
REVIEWER_SUB_HEADER = "X-Reviewer-Sub"
REVIEWER_NAME_HEADER = "X-Reviewer-Name"
MAX_REVIEWER_SUB = 200
MAX_REVIEWER_NAME = 100

_internal_token = APIKeyHeader(
    name=INTERNAL_TOKEN_HEADER,
    scheme_name="InternalToken",
    description="The BFF's token (INTERNAL_API_TOKEN). It opens the reviewer's "
    "corrective-action routes only; the agents never have it.",
    auto_error=False,
)


def require_internal_caller(
    settings: SettingsDep, token: Annotated[str | None, Security(_internal_token)]
) -> None:
    if not token_matches(token, settings.internal_api_token):
        raise AppError(
            ErrorCode.UNAUTHORIZED, f"A valid {INTERNAL_TOKEN_HEADER} header is required"
        )


InternalCallerDep = Annotated[None, Depends(require_internal_caller)]


@dataclass(frozen=True, slots=True)
class Reviewer:
    """The signed-in reviewer the BFF vouches for: its stable subject, and the name a
    review is signed with. The subject is stored and never served."""

    sub: str
    display_name: str


def _identity(value: str | None, limit: int) -> str | None:
    """A header's value, percent-decoded (UTF-8), trimmed; None when unusable."""
    if value is None:
        return None
    decoded = unquote(value, errors="strict").strip() if value.isascii() else None
    if not decoded or len(decoded) > limit or not decoded.isprintable():
        return None
    return decoded


def require_reviewer(
    _: InternalCallerDep,
    sub: Annotated[
        str | None,
        Header(
            alias=REVIEWER_SUB_HEADER,
            description="The reviewer's stable subject, from the BFF's verified session. "
            "Percent-encoded UTF-8. Trusted only with a valid X-Internal-Token.",
        ),
    ] = None,
    name: Annotated[
        str | None,
        Header(
            alias=REVIEWER_NAME_HEADER,
            description="The reviewer's display name, which signs the review. "
            "Percent-encoded UTF-8. Trusted only with a valid X-Internal-Token.",
        ),
    ] = None,
) -> Reviewer:
    try:
        checked_sub = _identity(sub, MAX_REVIEWER_SUB)
        checked_name = _identity(name, MAX_REVIEWER_NAME)
    except UnicodeDecodeError:
        checked_sub = checked_name = None
    if checked_sub is None or checked_name is None:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            f"{REVIEWER_SUB_HEADER} and {REVIEWER_NAME_HEADER} must name the reviewer",
        )
    return Reviewer(sub=checked_sub, display_name=checked_name)


ReviewerDep = Annotated[Reviewer, Depends(require_reviewer)]
