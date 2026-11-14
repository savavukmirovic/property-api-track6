from tests.conftest import make_settings


def test_settings_load_without_socrata_token() -> None:
    settings = make_settings(socrata_app_token=None)

    assert settings.socrata_app_token is None


def test_settings_treat_blank_socrata_token_as_missing() -> None:
    settings = make_settings(socrata_app_token="  ")

    assert settings.socrata_app_token is None
