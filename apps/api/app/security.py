"""Service tokens: callers the API trusts by a shared secret, each for its own routes.

The API has no user accounts. A route that serves one internal caller takes that caller's
token in a header and nothing else; no token opens another caller's routes. A token that
is not configured matches nothing, so such a route refuses every request (fail closed).
"""

import hmac
from typing import Annotated

from fastapi import Depends, Security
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
