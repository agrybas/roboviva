# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The RideWithGPS provider (02 section 4.3).

Parity-critical: the URL (``http://``, H1, and the literal ``api_key=None``), the conditional
header (an empty validator sends nothing), the per-socket timeout, the retry count and the way
statuses are read. The user's text never reaches the URL: it is built from the integer id.
"""

from __future__ import annotations

import hashlib
import re
import time
from typing import TYPE_CHECKING, ClassVar
from urllib.parse import quote

from roboviva.errors import InvalidSource
from roboviva.events import Event, Stage
from roboviva.ports import HttpRequest
from roboviva.providers._http import classify, get_with_retries
from roboviva.providers.base import Access, Fetched, NotModified
from roboviva.providers.ridewithgps.parse import parse_route
from roboviva.providers.ridewithgps.source import NAME, RWGPS_HOSTS, match_source

if TYPE_CHECKING:
    from roboviva.contract import SourceRef
    from roboviva.providers.base import FetchContext, FetchOutcome
    from roboviva.settings import Settings

__all__ = ["RideWithGpsProvider"]

# H1: kept for parity; RideWithGPS redirects to https. One constant to flip. H1 also says to move
# to https when credentials exist: until then a configured api key travels in clear on the
# first hop.
_SCHEME = "http"
_HOST = "ridewithgps.com"
_KEY = re.compile(r"[1-9][0-9]{0,11}", re.ASCII)  # positive, canonical


def _url(route_id: int, settings: Settings) -> str:
    """The legacy fetch URL; an unset key is the literal text ``None`` (load-bearing)."""
    secret = settings.rwgps_api_key
    api_key = secret.get_secret_value() if secret is not None else ""
    return (
        f"{_SCHEME}://{_HOST}/routes/{route_id}.json"
        f"?api_key={quote(api_key or 'None', safe='')}&version=2"
    )


class RideWithGpsProvider:
    """Routes from the RideWithGPS public API. Stateless and thread-safe."""

    name: ClassVar[str] = NAME
    label: ClassVar[str] = "RideWithGPS"
    access: ClassVar[Access] = Access.REMOTE
    hint: ClassVar[str] = "a RideWithGPS route number or ridewithgps.com/routes/<id> URL"

    def match(self, source: str) -> SourceRef | None:
        """The route ``source`` names; ``None`` if it is not RideWithGPS's."""
        return match_source(source)

    def fetch(self, ref: SourceRef, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
        """Fetch route ``ref``; ``validator`` is sent as ``If-None-Match`` when non-empty."""
        if ref.provider != NAME or _KEY.fullmatch(ref.key) is None:
            raise InvalidSource("route ids are positive integers")  # a hand-built reference
        route_id = int(ref.key)
        label = f"{NAME}/{route_id}"
        settings = ctx.settings
        request = HttpRequest(
            url=_url(route_id, settings),
            headers={"If-None-Match": validator} if validator else {},
            timeout=settings.http_timeout,
            total_timeout=settings.http_total_timeout,
            max_bytes=settings.max_response_bytes,
            allowed_hosts=RWGPS_HOSTS,
        )

        def on_retry(attempt: int, attempts: int) -> None:
            ctx.emit(
                Event(
                    stage=Stage.RETRY,
                    source=label,
                    detail={"attempt": attempt, "attempts": attempts},
                )
            )

        ctx.emit(Event(stage=Stage.FETCH_START, source=label))
        started = time.perf_counter()
        response = get_with_retries(
            ctx.http,
            request,
            attempts=settings.http_attempts,
            total_timeout=settings.http_total_timeout,
            host=_HOST,
            label=self.label,
            on_retry=on_retry,
        )
        disposition = classify(
            response,
            validator=validator,
            label=self.label,
            not_found=f"route {route_id} was not found on {self.label}; check the number",
            private=f"route {route_id} is private on {self.label}",
        )
        if disposition == "not_modified":
            kept = validator or ""  # classify only says this to a conditional request
            ctx.emit(Event(stage=Stage.NOT_MODIFIED, source=label, detail={"validator": kept}))
            return NotModified(validator=kept)

        route = parse_route(response.body, route_id)
        etag = response.header("etag")
        new_validator = etag or "sha256:" + hashlib.sha256(response.body).hexdigest()
        ctx.emit(
            Event(
                stage=Stage.FETCH_DONE,
                source=label,
                detail={
                    "status": response.status,
                    "validator": new_validator,
                    "seconds": time.perf_counter() - started,
                },
            )
        )
        return Fetched(route=route, validator=new_validator)
