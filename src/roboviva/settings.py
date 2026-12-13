# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Settings: ``ROBOVIVA_*`` environment variables through pydantic-settings (02 section 7).

Environment variables only: no env file, no secrets directory, no config file. Imports
pydantic-settings, so it is not on the ``--help``/``--version`` path.
"""

from __future__ import annotations

import contextvars
import os
from collections.abc import Mapping  # noqa: TC003 - evaluated by the ContextVar below
from typing import TYPE_CHECKING, Self, get_args, overload

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from roboviva.errors import ConfigurationError

if TYPE_CHECKING:
    from pydantic.fields import FieldInfo

__all__ = ["Settings", "SettingsBase", "load_settings"]

# The environment mapping for the duration of one load_settings call; None means os.environ.
_ENV: contextvars.ContextVar[Mapping[str, str] | None] = contextvars.ContextVar(
    "roboviva_settings_env", default=None
)


class _MappingEnvSource(EnvSettingsSource):
    """Reads the injected mapping instead of ``os.environ``.

    Overrides one protected hook of pydantic-settings (``_load_env_vars``); a unit test pins the
    behaviour against the locked version of the library.
    """

    def _load_env_vars(self) -> Mapping[str, str | None]:
        env = _ENV.get()
        return {key.lower(): value for key, value in (os.environ if env is None else env).items()}


class SettingsBase(BaseSettings):
    """Base of the core and adapter settings: frozen, ``ROBOVIVA_`` prefix, environment only."""

    model_config = SettingsConfigDict(
        env_prefix="ROBOVIVA_",
        frozen=True,
        extra="ignore",
        env_file=None,
        secrets_dir=None,
        case_sensitive=False,
        validate_default=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Only init keywords and the injected environment mapping are sources."""
        return (init_settings, _MappingEnvSource(settings_cls))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        """Load this class alone; see ``load_settings``."""
        return load_settings(env, cls)


class Settings(SettingsBase):
    """The core's settings; every one has a safe default."""

    # ROBOVIVA_HTTP_TIMEOUT: seconds per socket operation
    http_timeout: float = Field(5.0, gt=0, description="a number of seconds")
    # ROBOVIVA_HTTP_ATTEMPTS: tries on timeout only
    http_attempts: int = Field(3, ge=1, le=10, description="a whole number from 1 to 10")
    # ROBOVIVA_HTTP_TOTAL_TIMEOUT: wall-clock budget across all attempts and the body read
    http_total_timeout: float = Field(20.0, gt=0, description="a number of seconds")
    # ROBOVIVA_MAX_RESPONSE_BYTES: cap on an upstream body
    max_response_bytes: int = Field(
        32 * 1024 * 1024, ge=1024, description="a number of bytes (at least 1024)"
    )
    # ROBOVIVA_USER_AGENT: default "roboviva/<version>"
    user_agent: str | None = Field(None, description="text")
    # ROBOVIVA_RWGPS_API_KEY: None becomes the literal "None" in the URL (legacy, load-bearing)
    rwgps_api_key: SecretStr | None = Field(None, description="text")


def _is_secret(field: FieldInfo) -> bool:
    annotation = field.annotation
    return annotation is SecretStr or SecretStr in get_args(annotation)


def _problems(cls: type[SettingsBase], exc: ValidationError) -> list[str]:
    """One ``<ENV NAME> must be <description>, got <input>`` line per failed field."""
    prefix = str(cls.model_config.get("env_prefix", ""))
    lines: list[str] = []
    for error in exc.errors(include_url=False, include_context=False):
        field_name = str(error["loc"][0]) if error["loc"] else ""
        field = cls.model_fields.get(field_name)
        if field is None:
            lines.append(error["msg"])
            continue
        shown = "<hidden>" if _is_secret(field) else repr(error["input"])
        wanted = field.description or error["msg"]
        lines.append(f"{(prefix + field_name).upper()} must be {wanted}, got {shown}")
    return lines


@overload
def load_settings[A: SettingsBase](env: Mapping[str, str] | None, a: type[A], /) -> A: ...
@overload
def load_settings[A: SettingsBase, B: SettingsBase](
    env: Mapping[str, str] | None, a: type[A], b: type[B], /
) -> tuple[A, B]: ...
@overload
def load_settings[A: SettingsBase, B: SettingsBase, C: SettingsBase](
    env: Mapping[str, str] | None, a: type[A], b: type[B], c: type[C], /
) -> tuple[A, B, C]: ...
def load_settings(
    env: Mapping[str, str] | None, *classes: type[SettingsBase]
) -> SettingsBase | tuple[SettingsBase, ...]:
    """Instantiate every class from ``env`` (None means ``os.environ``).

    Collects every validation problem across all the classes and raises ONE
    ``ConfigurationError`` whose one-line message lists them, joined by ``"; "``.
    """
    token = _ENV.set(env)
    problems: list[str] = []
    loaded: list[SettingsBase] = []
    try:
        for cls in classes:
            try:
                loaded.append(cls())
            except ValidationError as exc:
                problems.extend(_problems(cls, exc))
    finally:
        _ENV.reset(token)
    if problems:
        raise ConfigurationError("; ".join(problems), problems=problems)
    return loaded[0] if len(loaded) == 1 else tuple(loaded)
