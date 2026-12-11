import pytest
from pydantic import SecretStr, ValidationError

from app.settings import MIN_TOKEN_LENGTH
from tests.conftest import make_settings


def test_settings_load_without_socrata_token() -> None:
    settings = make_settings(socrata_app_token=None)

    assert settings.socrata_app_token is None


def test_settings_treat_blank_socrata_token_as_missing() -> None:
    settings = make_settings(socrata_app_token="  ")

    assert settings.socrata_app_token is None


def test_a_blank_agents_token_is_no_token() -> None:
    assert make_settings(agents_api_token=" ").agents_api_token is None


def test_an_agents_token_is_kept_secret() -> None:
    token = "t" * MIN_TOKEN_LENGTH
    settings = make_settings(agents_api_token=token)

    assert settings.agents_api_token == SecretStr(token)
    assert token not in repr(settings)


def test_a_short_agents_token_is_refused_without_echoing_it() -> None:
    token = "s" * (MIN_TOKEN_LENGTH - 1)

    with pytest.raises(ValidationError) as caught:
        make_settings(agents_api_token=token)

    assert "agents_api_token" in str(caught.value)
    assert token not in str(caught.value)


def test_the_internal_token_is_kept_like_the_agents_token() -> None:
    token = "i" * MIN_TOKEN_LENGTH
    short = "s" * (MIN_TOKEN_LENGTH - 1)

    assert make_settings(internal_api_token=" ").internal_api_token is None
    settings = make_settings(internal_api_token=token)
    assert settings.internal_api_token == SecretStr(token)
    assert token not in repr(settings)
    with pytest.raises(ValidationError) as caught:
        make_settings(internal_api_token=short)
    assert "internal_api_token" in str(caught.value)
    assert short not in str(caught.value)
