# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Settings: defaults, the bool grammar, the injected environment, secrets and the one error."""

import os
import traceback
from collections.abc import Mapping
from typing import Literal

import pytest
from pydantic import (
    BaseModel,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)

from roboviva.errors import ConfigurationError
from roboviva.settings import Settings, SettingsBase, load_settings


class AdapterSettings(SettingsBase):
    cache: bool = Field(False, description="1/0/yes/no/true/false/on/off")
    admin_token: SecretStr | None = Field(None, description="text")
    port: int = Field(8000, ge=1, le=65535, description="a port number")


def test_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.http_timeout == 5.0
    assert settings.http_attempts == 3
    assert settings.http_total_timeout == 20.0
    assert settings.max_response_bytes == 32 * 1024 * 1024
    assert settings.user_agent is None
    assert settings.rwgps_api_key is None


def test_values_come_from_the_injected_mapping() -> None:
    settings = Settings.from_env(
        {"ROBOVIVA_HTTP_TIMEOUT": "2.5", "ROBOVIVA_HTTP_ATTEMPTS": "5", "ROBOVIVA_USER_AGENT": "x"}
    )
    assert (settings.http_timeout, settings.http_attempts, settings.user_agent) == (2.5, 5, "x")


def test_the_injected_mapping_replaces_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROBOVIVA_HTTP_TIMEOUT", "9")
    assert Settings.from_env({}).http_timeout == 5.0
    assert Settings.from_env(None).http_timeout == 9.0
    assert load_settings(None, Settings).http_timeout == 9.0


def test_a_direct_instantiation_reads_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROBOVIVA_HTTP_ATTEMPTS", "7")
    assert Settings().http_attempts == 7


def test_names_are_case_insensitive_and_unknown_ones_ignored() -> None:
    settings = Settings.from_env(
        {"roboviva_http_timeout": "3", "ROBOVIVA_UNKNOWN": "x", "HOME": "/"}
    )
    assert settings.http_timeout == 3.0


def test_the_environment_is_restored_after_a_load() -> None:
    load_settings({"ROBOVIVA_HTTP_TIMEOUT": "3"}, Settings)
    assert os.environ.get("ROBOVIVA_HTTP_TIMEOUT") is None
    assert Settings.from_env({}).http_timeout == 5.0


@pytest.mark.parametrize("text", ["1", "true", "TRUE", "yes", "on", "t", "y", "True"])
def test_bool_grammar_true(text: str) -> None:
    assert load_settings({"ROBOVIVA_CACHE": text}, AdapterSettings).cache is True


@pytest.mark.parametrize("text", ["0", "false", "no", "off", "f", "n", "False"])
def test_bool_grammar_false(text: str) -> None:
    assert load_settings({"ROBOVIVA_CACHE": text}, AdapterSettings).cache is False


def test_settings_are_frozen() -> None:
    settings = Settings.from_env({})
    with pytest.raises(ValidationError):
        settings.http_timeout = 1.0  # type: ignore[misc]


def test_secret_is_never_echoed_or_dumped() -> None:
    settings = Settings.from_env({"ROBOVIVA_RWGPS_API_KEY": "hunter2"})
    assert settings.rwgps_api_key is not None
    assert settings.rwgps_api_key.get_secret_value() == "hunter2"
    assert "hunter2" not in repr(settings)
    assert "hunter2" not in settings.model_dump_json()
    assert settings.model_dump()["rwgps_api_key"] != "hunter2"


def test_one_problem_message_text() -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env({"ROBOVIVA_HTTP_TIMEOUT": "fast"})
    assert caught.value.message == "ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast'"


def test_one_combined_error_across_core_and_adapter_variables() -> None:
    env = {
        "ROBOVIVA_HTTP_TIMEOUT": "fast",
        "ROBOVIVA_CACHE": "maybe",
        "ROBOVIVA_PORT": "0",
        "ROBOVIVA_HTTP_ATTEMPTS": "11",
    }
    with pytest.raises(ConfigurationError) as caught:
        load_settings(env, Settings, AdapterSettings)
    message = caught.value.message
    assert "\n" not in message
    assert message.split("; ") == [
        "ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast'",
        "ROBOVIVA_HTTP_ATTEMPTS must be a whole number from 1 to 10, got '11'",
        "ROBOVIVA_CACHE must be 1/0/yes/no/true/false/on/off, got 'maybe'",
        "ROBOVIVA_PORT must be a port number, got '0'",
    ]
    assert len(caught.value.problems) == 4


def test_a_secret_with_a_bad_value_is_hidden_in_the_problem() -> None:
    class Bad(SettingsBase):
        token: SecretStr = Field(description="at least 20 characters", min_length=20)

    with pytest.raises(ConfigurationError) as caught:
        load_settings({"ROBOVIVA_TOKEN": "hunter2"}, Bad)
    assert caught.value.message == "ROBOVIVA_TOKEN must be at least 20 characters, got <hidden>"
    assert "hunter2" not in caught.value.message


def test_load_two_classes_returns_a_tuple() -> None:
    core, adapter = load_settings({"ROBOVIVA_PORT": "81"}, Settings, AdapterSettings)
    assert isinstance(core, Settings)
    assert adapter.port == 81


def test_load_three_classes_returns_a_tuple() -> None:
    class Third(SettingsBase):
        flag: bool = Field(False, description="a flag")

    loaded = load_settings({"ROBOVIVA_FLAG": "1"}, Settings, AdapterSettings, Third)
    assert loaded[2].flag is True


def test_env_file_and_secrets_dir_are_not_sources() -> None:
    assert Settings.model_config.get("env_file") is None
    assert Settings.model_config.get("secrets_dir") is None


def test_the_env_hook_matches_the_locked_pydantic_settings() -> None:
    """The one protected hook we override must still exist and be what loads the variables."""
    from pydantic_settings import EnvSettingsSource

    assert callable(EnvSettingsSource._load_env_vars)
    sources = Settings.settings_customise_sources(Settings, *([None] * 4))  # type: ignore[arg-type]
    assert len(sources) == 2


class _Required(SettingsBase):
    admin_token: SecretStr | None = Field(None, description="text")
    aws_bucket: str = Field(description="a bucket name")
    cors_origins: list[str] = Field(default_factory=list, description="a JSON list of origins")
    retries: int | None = Field(None, description="a whole number")


def test_a_missing_field_never_echoes_other_values() -> None:
    env = {"ROBOVIVA_ADMIN_TOKEN": "s3cr3t-token", "ROBOVIVA_HTTP_TIMEOUT": "fast-secret"}
    with pytest.raises(ConfigurationError) as caught:
        load_settings(env, Settings, _Required)
    for text in (caught.value.message, repr(caught.value), str(caught.value.problems)):
        assert "s3cr3t-token" not in text
    assert "ROBOVIVA_AWS_BUCKET must be set (a bucket name)" in caught.value.message
    assert "ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast-secret'" in (
        caught.value.message
    )


def test_no_secret_value_appears_in_any_error() -> None:
    env = {
        "ROBOVIVA_ADMIN_TOKEN": "s3cr3t-token",
        "ROBOVIVA_RWGPS_API_KEY": "key-secret",
        "ROBOVIVA_CORS_ORIGINS": "not json s3cr3t-token",
        "ROBOVIVA_RETRIES": "many",
    }
    with pytest.raises(ConfigurationError) as caught:
        load_settings(env, Settings, _Required)
    shown = caught.value.message + repr(caught.value) + str(caught.value.problems)
    assert "s3cr3t-token" not in shown
    assert "key-secret" not in shown
    assert "not json" not in shown


def test_a_bad_json_list_is_collected_not_raised_raw() -> None:
    with pytest.raises(ConfigurationError) as caught:
        load_settings(
            {"ROBOVIVA_CORS_ORIGINS": "nope", "ROBOVIVA_AWS_BUCKET": "b"}, Settings, _Required
        )
    assert (
        caught.value.message == "ROBOVIVA_CORS_ORIGINS must be a JSON list of origins, got <hidden>"
    )


def test_a_union_field_reports_once() -> None:
    with pytest.raises(ConfigurationError) as caught:
        load_settings({"ROBOVIVA_RETRIES": "many", "ROBOVIVA_AWS_BUCKET": "b"}, _Required)
    assert caught.value.message.count("ROBOVIVA_RETRIES") == 1


SECRET = "s3cr3t-XYZ"  # noqa: S105


class _Inner(BaseModel):
    token: SecretStr = Field(min_length=20)
    note: str = ""


class _Leaky(SettingsBase):
    """Every shape a field can take; the validators quote their input on purpose."""

    aws: _Inner | None = Field(None, description="a JSON object")
    required_aws: _Inner | None = Field(None, description="a JSON object")
    origins: list[str] | None = Field(None, description="a JSON list")
    secret_list: list[SecretStr] | None = Field(None, description="a JSON list of secrets")
    token: SecretStr | None = Field(None, min_length=20, description="at least 20 characters")
    mode: Literal["a", "b"] = Field("a", description="a or b")
    count: int = Field(1, ge=1, description="a positive whole number")
    quoted: str = Field("x", description="a short word")
    must_have: str = Field(description="a word")

    @field_validator("quoted")
    @classmethod
    def _quote(cls, value: str) -> str:
        if value != "x":
            raise ValueError(f"bad value {value}")
        return value

    @model_validator(mode="after")
    def _combo(self) -> "_Leaky":
        if self.count == 7:
            raise ValueError(f"combination with {self.token} rejected")
        return self


_CASES: dict[str, Mapping[str, str]] = {
    "nested scalar of a secret": {"ROBOVIVA_AWS": f'{{"token": "{SECRET}"}}'},
    "broken json, optional complex": {"ROBOVIVA_AWS": f'{{"token": "{SECRET}"'},
    "broken json, other complex": {"ROBOVIVA_REQUIRED_AWS": f'{{"token": "{SECRET}"'},
    "broken json list": {"ROBOVIVA_ORIGINS": f"[{SECRET}"},
    "list of the wrong type": {"ROBOVIVA_ORIGINS": f'[1, "{SECRET}"]'},
    "list of secrets, invalid": {"ROBOVIVA_SECRET_LIST": f'["{SECRET}", 5]'},
    "too short secret": {"ROBOVIVA_TOKEN": SECRET},
    "missing beside secrets": {
        "ROBOVIVA_TOKEN": SECRET,
        "ROBOVIVA_AWS": f'{{"token": "{SECRET}"}}',
    },
    "model validator quoting a secret": {"ROBOVIVA_COUNT": "7", "ROBOVIVA_TOKEN": SECRET * 3},
}


@pytest.mark.parametrize("env", _CASES.values(), ids=_CASES.keys())
def test_no_secret_text_reaches_any_part_of_the_error(env: Mapping[str, str]) -> None:
    with pytest.raises(ConfigurationError) as caught:
        load_settings(dict(env), _Leaky)
    exc = caught.value
    assert exc.__cause__ is None
    assert exc.__context__ is None  # no pydantic error (it holds the whole input) is chained
    chain = "".join(traceback.format_exception(exc))
    shown = [str(exc), repr(exc), str(exc.args), str(exc.problems), str(exc.detail), chain]
    for text in shown:
        assert SECRET not in text
    assert "\n" not in exc.message


def test_a_plain_scalar_is_echoed_but_a_secret_beside_it_is_not() -> None:
    env = {"ROBOVIVA_COUNT": "many", "ROBOVIVA_TOKEN": SECRET, "ROBOVIVA_MUST_HAVE": "w"}
    with pytest.raises(ConfigurationError) as caught:
        load_settings(env, _Leaky)
    assert "ROBOVIVA_COUNT must be a positive whole number, got 'many'" in caught.value.message
    assert SECRET not in caught.value.message


def test_a_plain_scalar_is_still_echoed() -> None:
    with pytest.raises(ConfigurationError) as caught:
        load_settings({"ROBOVIVA_COUNT": "0", "ROBOVIVA_MODE": "c"}, _Leaky)
    assert "ROBOVIVA_COUNT must be a positive whole number, got '0'" in caught.value.message
    assert "ROBOVIVA_MODE must be a or b, got 'c'" in caught.value.message
    assert "ROBOVIVA_MUST_HAVE must be set (a word)" in caught.value.message


def test_a_model_level_error_is_fixed_text() -> None:
    env = {"ROBOVIVA_COUNT": "7", "ROBOVIVA_MUST_HAVE": "w"}
    with pytest.raises(ConfigurationError) as caught:
        load_settings(env, _Leaky)
    assert caught.value.message == "_Leaky has an invalid combination of settings"


def test_the_decoding_error_wording_is_pinned_to_the_locked_pydantic_settings() -> None:
    """``_settings_error_problem`` reads the field name from the library's message."""
    with pytest.raises(ConfigurationError) as caught:
        load_settings({"ROBOVIVA_SECRET_LIST": "{broken", "ROBOVIVA_MUST_HAVE": "w"}, _Leaky)
    assert (
        caught.value.message == "ROBOVIVA_SECRET_LIST must be a JSON list of secrets, got <hidden>"
    )
