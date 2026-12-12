import pytest
from pydantic import SecretStr

from app.security import token_matches

TOKEN = SecretStr("c" * 64)


@pytest.mark.parametrize(
    ("given", "expected", "matches"),
    [
        pytest.param("c" * 64, TOKEN, True, id="the token"),
        pytest.param("c" * 63, TOKEN, False, id="one character short"),
        pytest.param("c" * 63 + "d", TOKEN, False, id="last character differs"),
        pytest.param(None, TOKEN, False, id="no header"),
        pytest.param("", TOKEN, False, id="empty header"),
        pytest.param("c" * 64, None, False, id="no token configured"),
        pytest.param("", None, False, id="nothing against nothing"),
    ],
)
def test_token_matches_only_the_configured_token(
    given: str | None, expected: SecretStr | None, matches: bool
) -> None:
    assert token_matches(given, expected) is matches
