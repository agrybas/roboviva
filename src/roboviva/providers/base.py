# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The provider protocol and its types (02 section 4.1)."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Protocol

from roboviva._base import Model
from roboviva.contract import SourceRef
from roboviva.events import Event
from roboviva.model import Route
from roboviva.ports import HttpClient
from roboviva.settings import Settings

__all__ = ["Access", "FetchContext", "FetchOutcome", "Fetched", "NotModified", "Provider"]


class Access(StrEnum):
    """Who may reach a provider."""

    REMOTE = "remote"  # may be reached from untrusted input (HTTP, Lambda)
    LOCAL = "local"  # touches the local machine; needs Services.allow_local_sources


@dataclass(frozen=True, slots=True)  # carries a port and a callable, not data
class FetchContext:
    """What a provider needs to fetch."""

    http: HttpClient
    settings: Settings
    emit: Callable[[Event], None]  # a no-op when Services.on_event is None


class Fetched(Model):
    """A route and the validator that identifies this version of it."""

    route: Route
    validator: str


class NotModified(Model):
    """The upstream still has the version the cache stored."""

    validator: str


type FetchOutcome = Fetched | NotModified


class Provider(Protocol):
    """A source of routes. Stateless and thread-safe; raises only ``RobovivaError``."""

    name: ClassVar[str]
    label: ClassVar[str]  # "RideWithGPS", used in messages
    access: ClassVar[Access]
    hint: ClassVar[str]  # "a RideWithGPS route number or ridewithgps.com/routes/<id> URL"

    def match(self, source: str) -> SourceRef | None:
        """None means "not mine"; ``InvalidSource`` means "mine, but invalid"."""
        ...

    def fetch(self, ref: SourceRef, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
        """Fetch the route; ``validator`` is what the cache stored for this artifact."""
        ...
