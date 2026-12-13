# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Settings: ``ROBOVIVA_*`` environment variables through pydantic-settings (02 section 7).

Environment variables only: no env file, no secrets directory, no config file. Imports
pydantic-settings, so it is not on the ``--help``/``--version`` path.
"""

from __future__ import annotations

import contextvars
import os
import re
from collections.abc import Mapping  # noqa: TC003 - evaluated by the ContextVar below
from enum import Enum
from types import UnionType
from typing import Literal, Self, Union, get_args, get_origin, overload

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from pydantic_settings.exceptions import SettingsError

from roboviva.errors import ConfigurationError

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


_ECHOABLE = (str, int, float, bool)


def _is_echoable(annotation: object) -> bool:
    """True only for a plain scalar annotation: str, int, float, bool, an Enum or a Literal.

    ``Optional`` is unwrapped; everything else (``SecretStr``, models, lists, unions of other
    types) is not echoable, so a value is shown by allow-list and never by default.
    """
    if get_origin(annotation) is Literal:
        return True
    members = [a for a in get_args(annotation) if a is not type(None)] or [annotation]
    if get_origin(annotation) not in (None, UnionType, Union):
        return False
    return all(isinstance(m, type) and (m in _ECHOABLE or issubclass(m, Enum)) for m in members)


def _problems(cls: type[SettingsBase], exc: ValidationError) -> list[str]:
    """One line per failed field, built from names, error types and fixed text.

    A line is ``<ENV NAME> must be <description>, got <input>``. The input is echoed only for a
    top-level field with a plain scalar annotation (see ``_is_echoable``); every other case, and
    every pydantic message (which may quote the input), is replaced by fixed text. The raised
    ``ConfigurationError`` is created outside the ``except`` block, so no pydantic error (which
    holds the whole input) is chained to it.
    """
    prefix = str(cls.model_config.get("env_prefix", ""))
    lines: list[str] = []
    seen: set[str] = set()
    for error in exc.errors(include_url=False, include_context=False):
        field_name = str(error["loc"][0]) if error["loc"] else ""
        field = cls.model_fields.get(field_name)
        if field is None:
            lines.append(f"{cls.__name__} has an invalid combination of settings")
            continue
        if field_name in seen:
            continue  # a union-typed field reports once per member; one line per variable
        seen.add(field_name)
        name = (prefix + field_name).upper()
        wanted = field.description or "valid"
        if error["type"] == "missing":
            lines.append(f"{name} must be set ({wanted})")
        elif len(error["loc"]) == 1 and _is_echoable(field.annotation):
            lines.append(f"{name} must be {wanted}, got {error['input']!r}")
        else:
            lines.append(f"{name} must be {wanted}, got <hidden>")
    return lines


def _settings_error_problem(cls: type[SettingsBase], exc: SettingsError) -> str:
    """A complex field whose text is not valid JSON: name the variable, never echo the text."""
    match = re.search(r'error parsing value for field "(\w+)"', str(exc))
    field = cls.model_fields.get(match.group(1)) if match else None
    if match is None or field is None:
        return "an environment variable could not be decoded"
    name = (str(cls.model_config.get("env_prefix", "")) + match.group(1)).upper()
    return f"{name} must be {field.description or 'valid JSON'}, got <hidden>"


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
            except SettingsError as exc:
                problems.append(_settings_error_problem(cls, exc))
    finally:
        _ENV.reset(token)
    if problems:
        raise ConfigurationError("; ".join(problems), problems=problems)
    return loaded[0] if len(loaded) == 1 else tuple(loaded)
