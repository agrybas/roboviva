# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The request and result types of ``generate``: the public contract (02 section 6.1).

Validation and defaults live here and nowhere else; adapters build a ``Request`` (usually through
``Request.from_params``) and serialise a ``Result``.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Self

from pydantic import (
    Field,
    ModelWrapValidatorHandler,
    ValidationError,
    field_validator,
    model_validator,
)

from roboviva._base import Model
from roboviva.errors import InvalidRequest

__all__ = [
    "DEFAULT_TEMPLATE_ID",
    "Artifact",
    "Delivery",
    "Outcome",
    "Request",
    "Result",
    "SourceRef",
    "TemplateRef",
]

DEFAULT_TEMPLATE_ID = "classic"

_MAX_SOURCE_LENGTH = 2048
_TEMPLATE_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,31}$"
_PARAM_NAMES = ("source", "format")  # the only parameters a transport may send
_MAX_ECHOED_NAME = 32


class Delivery(StrEnum):
    """How the artifact is handed back."""

    BYTES = "bytes"  # Result.data is set (default; CLI, library)
    REFERENCE = "reference"  # Result.data is None; the artifact is in the BlobStore


class Outcome(StrEnum):
    """What ``generate`` did."""

    RENDERED = "rendered"  # fetched and rendered in this call
    UNCHANGED = "unchanged"  # upstream validator matched; stored artifact reused


def _one_line(exc: ValidationError) -> str:
    """Summarise a validation error on one line, without echoing the offending input."""
    parts = []
    for error in exc.errors(include_input=False, include_url=False, include_context=False):
        where = ".".join(str(p) for p in error["loc"])
        what = error["msg"].removeprefix("Value error, ")
        parts.append(f"{where}: {what}" if where else what)
    return "invalid request: " + "; ".join(parts)


def _echo(name: str) -> str:
    """A parameter name safe to put in a one-line message."""
    shown = name[:_MAX_ECHOED_NAME]
    return shown if shown and shown.isprintable() else "?"


class Request(Model):
    """What to generate. ``template`` is a library-level field: transports do not accept it."""

    source: str
    format: str = "pdf"  # the medium; registry-validated, so a new renderer needs no enum edit
    template: str = DEFAULT_TEMPLATE_ID  # existence is checked in generate()
    delivery: Delivery = Delivery.BYTES  # set by adapters, never a client parameter

    @field_validator("source", mode="after")
    @classmethod
    def _source(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("source must not be empty")
        if len(value) > _MAX_SOURCE_LENGTH:
            raise ValueError(f"source must be at most {_MAX_SOURCE_LENGTH} characters")
        if any(unicodedata.category(char) == "Cc" for char in value):
            raise ValueError("source must not contain control characters")
        return value

    @field_validator("template", mode="after")
    @classmethod
    def _template(cls, value: str) -> str:
        if re.fullmatch(_TEMPLATE_ID_PATTERN, value) is None:
            raise ValueError("template must be 1 to 32 lowercase letters, digits or hyphens")
        return value

    @model_validator(mode="wrap")
    @classmethod
    def _as_invalid_request(cls, data: object, handler: ModelWrapValidatorHandler[Self]) -> Self:
        try:
            return handler(data)
        except ValidationError as exc:
            raise InvalidRequest(_one_line(exc)) from exc

    @classmethod
    def from_params(
        cls,
        params: Mapping[str, Sequence[str]],
        *,
        delivery: Delivery = Delivery.BYTES,
    ) -> Self:
        """Parse transport parameters (an HTTP query, a Lambda event, CLI arguments).

        The only transport parser. Accepts exactly ``source`` and ``format``; an unknown
        parameter (including ``template``), a repeated one or an empty one is ``InvalidRequest``.
        ``delivery`` is a keyword for the adapter, never a client-supplied key.
        """
        for name in params:
            if name not in _PARAM_NAMES:
                raise InvalidRequest(
                    f"unknown parameter '{_echo(name)}'; accepted: {', '.join(_PARAM_NAMES)}"
                )
        values: dict[str, str] = {}
        for name, given in params.items():
            if len(given) > 1:
                raise InvalidRequest(f"parameter '{name}' must be given once")
            if not given or not given[0].strip():
                raise InvalidRequest(f"parameter '{name}' must not be empty")
            values[name] = given[0]
        if "source" not in values:
            raise InvalidRequest("parameter 'source' is required")
        return cls(**values, delivery=delivery)


class SourceRef(Model):
    """A route identified by a provider."""

    provider: str  # registry name, e.g. "ridewithgps"
    key: str  # canonical id within the provider; safe as a key segment and a filename stem
    display: str  # the provider-authored phrase, e.g. "RideWithGPS route 54079314"


class TemplateRef(Model):
    """The template that produced an artifact."""

    id: str
    version: str


class Artifact(Model):
    """Where the rendered bytes live in the BlobStore."""

    key: str  # artifact_key(); adapters map it to /pdfs/<id>.pdf or to an S3 key
    content_type: str
    size: int | None
    url: str | None  # BlobStore.url_for(key)


class Result(Model):
    """A successful ``generate``; failures are always errors."""

    source: SourceRef
    outcome: Outcome
    template: TemplateRef
    content_type: str
    filename: str  # "<key>.<ext>" for classic, "<key>.<template>.<ext>" otherwise
    # set iff delivery == BYTES, including on UNCHANGED; never serialised
    data: bytes | None = Field(default=None, exclude=True)
    artifact: Artifact | None  # None when no BlobStore is configured
    validator: str | None
