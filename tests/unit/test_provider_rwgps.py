# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The RideWithGPS provider: URL, headers, retries, statuses, validators, events (06 6.1)."""

import hashlib
import json
from typing import Any

import pytest
from roboviva_testing.rwgps import FOREIGN, INVALID, VALID, payload
from roboviva_testing.scripted_http import ScriptedHttpClient

from roboviva.errors import (
    InvalidSource,
    RouteNotFound,
    UpstreamInvalidResponse,
    UpstreamUnavailable,
    UpstreamUnreachable,
)
from roboviva.events import Event, Stage
from roboviva.providers.base import Access, FetchContext, Fetched, NotModified
from roboviva.providers.registry import ProviderRegistry, resolve_source
from roboviva.providers.ridewithgps import RideWithGpsProvider
from roboviva.providers.ridewithgps.source import RWGPS_HOSTS
from roboviva.settings import Settings

BODY = payload()
OK = {"status": 200, "headers": {"ETag": 'W/"new"'}, "body": BODY}
URL = "http://ridewithgps.com/routes/123.json?api_key=None&version=2"


class Rig:
    """A provider over a scripted client, with the events it emitted."""

    def __init__(
        self, script: list[dict[str, Any]], *, env: dict[str, str] | None = None, key: str = "123"
    ) -> None:
        self.provider = RideWithGpsProvider()
        ref = self.provider.match(key)
        assert ref is not None
        self.ref = ref
        self.http = ScriptedHttpClient(script)
        self.events: list[Event] = []
        self.ctx = FetchContext(
            http=self.http, settings=Settings.from_env(env or {}), emit=self.events.append
        )

    def fetch(self, validator: str | None = None) -> Any:
        return self.provider.fetch(self.ref, validator=validator, ctx=self.ctx)


def run(
    script: list[dict[str, Any]], *, validator: str | None = None, env: dict[str, str] | None = None
) -> tuple[Any, ScriptedHttpClient, list[Event]]:
    rig = Rig(script, env=env)
    return rig.fetch(validator), rig.http, rig.events


def test_class_attributes() -> None:
    provider = RideWithGpsProvider()
    assert (provider.name, provider.label, provider.access) == (
        "ridewithgps",
        "RideWithGPS",
        Access.REMOTE,
    )
    assert provider.hint == "a RideWithGPS route number or ridewithgps.com/routes/<id> URL"


def test_the_request_is_the_legacy_one() -> None:
    outcome, http, _ = run([OK])
    assert isinstance(outcome, Fetched)
    assert http.requests == [{"url": URL, "headers": {}, "timeout": 5.0}]


def test_the_request_carries_the_configured_limits() -> None:
    seen = []

    class Spy(ScriptedHttpClient):
        def get(self, request: Any) -> Any:
            seen.append(request)
            return super().get(request)

    provider = RideWithGpsProvider()
    ref = provider.match("9")
    assert ref is not None
    env = {
        "ROBOVIVA_HTTP_TIMEOUT": "2.5",
        "ROBOVIVA_HTTP_TOTAL_TIMEOUT": "9",
        "ROBOVIVA_MAX_RESPONSE_BYTES": "4096",
    }
    ctx = FetchContext(http=Spy([OK]), settings=Settings.from_env(env), emit=lambda _e: None)
    provider.fetch(ref, validator=None, ctx=ctx)
    request = seen[0]
    assert (request.timeout, request.total_timeout, request.max_bytes) == (2.5, 9.0, 4096)
    assert request.allowed_hosts == RWGPS_HOSTS
    assert request.headers == {}


def test_an_explicit_api_key_replaces_the_literal_none() -> None:
    _, http, _ = run([OK], env={"ROBOVIVA_RWGPS_API_KEY": "SECRET"})
    assert (
        http.requests[0]["url"] == "http://ridewithgps.com/routes/123.json?api_key=SECRET&version=2"
    )


def test_an_api_key_is_percent_encoded_so_it_cannot_change_the_query() -> None:
    _, http, _ = run([OK], env={"ROBOVIVA_RWGPS_API_KEY": "a&b=c#d e\r\n"})
    url = http.requests[0]["url"]
    assert url == "http://ridewithgps.com/routes/123.json?api_key=a%26b%3Dc%23d%20e%0D%0A&version=2"


def test_an_empty_api_key_is_the_literal_none() -> None:
    _, http, _ = run([OK], env={"ROBOVIVA_RWGPS_API_KEY": ""})
    assert http.requests[0]["url"] == URL


def test_a_validator_becomes_if_none_match_and_an_empty_one_sends_nothing() -> None:
    _, http, _ = run([OK], validator='W/"cached"')
    assert http.requests[0]["headers"] == {"If-none-match": 'W/"cached"'}
    _, http, _ = run([OK], validator="")
    assert http.requests[0]["headers"] == {}


def test_304_is_not_modified_with_the_same_validator() -> None:
    outcome, http, events = run([{"raise": "http", "status": 304}], validator='W/"cached"')
    assert outcome == NotModified(validator='W/"cached"')
    assert len(http.requests) == 1
    assert [e.stage for e in events] == [Stage.FETCH_START, Stage.NOT_MODIFIED]
    assert events[-1].detail == {"validator": 'W/"cached"'}


def test_a_304_to_an_unconditional_request_is_not_a_cache_hit() -> None:
    with pytest.raises(UpstreamUnavailable):
        Rig([{"raise": "http", "status": 304}]).fetch()


def test_the_validator_is_the_etag_header() -> None:
    outcome, _, _ = run([OK])
    assert isinstance(outcome, Fetched)
    assert outcome.validator == 'W/"new"'


def test_without_an_etag_the_validator_is_a_content_hash() -> None:
    outcome, _, _ = run([{"status": 200, "body": BODY}])
    assert isinstance(outcome, Fetched)
    assert outcome.validator == "sha256:" + hashlib.sha256(BODY).hexdigest()


def test_the_route_is_parsed_with_the_id_from_the_reference() -> None:
    outcome = Rig([OK], key="https://www.ridewithgps.com/routes/77/").fetch()
    assert isinstance(outcome, Fetched)
    assert outcome.route.id == 77
    assert outcome.route.name == "R"


@pytest.mark.parametrize("status", [404, 410])
def test_missing_route(status: int) -> None:
    rig = Rig([{"raise": "http", "status": status}])
    with pytest.raises(RouteNotFound) as info:
        rig.fetch()
    assert info.value.message == "route 123 was not found on RideWithGPS; check the number"
    assert info.value.reason == "not_found"


@pytest.mark.parametrize("status", [401, 403])
def test_private_route(status: int) -> None:
    rig = Rig([{"raise": "http", "status": status}])
    with pytest.raises(RouteNotFound) as info:
        rig.fetch()
    assert info.value.message == "route 123 is private on RideWithGPS"
    assert info.value.reason == "private"


@pytest.mark.parametrize("status", [500, 502, 503, 429, 400])
def test_other_statuses_are_upstream_unavailable_and_not_retried(status: int) -> None:
    rig = Rig([{"raise": "http", "status": status}])
    with pytest.raises(UpstreamUnavailable) as info:
        rig.fetch()
    assert info.value.message == f"RideWithGPS had a problem (HTTP {status}); try again later"
    assert info.value.reason == "http_status"
    assert len(rig.http.requests) == 1


def test_retry_after_is_carried() -> None:
    step = {"status": 503, "headers": {"Retry-After": "30"}, "body": ""}
    rig = Rig([step])
    with pytest.raises(UpstreamUnavailable) as info:
        rig.fetch()
    assert info.value.retry_after == 30.0


def test_a_timeout_is_retried_and_reported() -> None:
    outcome, http, events = run([{"raise": "timeout"}, {"raise": "timeout"}, OK])
    assert isinstance(outcome, Fetched)
    assert len(http.requests) == 3
    retries = [e for e in events if e.stage is Stage.RETRY]
    assert [dict(e.detail) for e in retries] == [
        {"attempt": 2, "attempts": 3},
        {"attempt": 3, "attempts": 3},
    ]


def test_three_timeouts_are_unreachable() -> None:
    rig = Rig([{"raise": "timeout"}] * 3)
    with pytest.raises(UpstreamUnreachable) as info:
        rig.fetch()
    assert info.value.reason == "timeout"
    assert (
        info.value.message == "ridewithgps.com did not respond in time (3 tries); try again later"
    )
    assert len(rig.http.requests) == 3


def test_the_attempt_count_is_a_setting() -> None:
    rig = Rig([{"raise": "timeout"}] * 2, env={"ROBOVIVA_HTTP_ATTEMPTS": "2"})
    with pytest.raises(UpstreamUnreachable) as info:
        rig.fetch()
    assert "(2 tries)" in info.value.message


@pytest.mark.parametrize("kind", ["dns", "connect", "tls"])
def test_connection_failures_are_not_retried(kind: str) -> None:
    rig = Rig([{"raise": kind}])
    with pytest.raises(UpstreamUnreachable) as info:
        rig.fetch()
    assert info.value.reason == kind
    assert len(rig.http.requests) == 1


def test_an_empty_200_is_one_request_and_invalid() -> None:
    rig = Rig([{"status": 200, "headers": {"ETag": '"x"'}, "body": ""}])
    with pytest.raises(UpstreamInvalidResponse) as info:
        rig.fetch()
    assert info.value.reason == "empty"
    assert len(rig.http.requests) == 1


def test_malformed_json_carries_the_body_as_detail() -> None:
    rig = Rig([{"status": 200, "body": "{not json"}])
    with pytest.raises(UpstreamInvalidResponse) as info:
        rig.fetch()
    assert (info.value.reason, info.value.detail) == ("undecodable", "{not json")
    assert "not json" not in info.value.message


def test_a_flat_response_is_a_shape_error_naming_route() -> None:
    flat = json.dumps({"name": "R", "course_points": [], "distance": 1.0})
    rig = Rig([{"status": 200, "body": flat}])
    with pytest.raises(UpstreamInvalidResponse) as info:
        rig.fetch()
    assert (info.value.reason, info.value.missing_key) == ("shape", "route")


def test_events_are_start_then_done_and_carry_no_url_or_secret() -> None:
    _, _, events = run([OK], env={"ROBOVIVA_RWGPS_API_KEY": "SECRET"})
    assert [e.stage for e in events] == [Stage.FETCH_START, Stage.FETCH_DONE]
    done = events[-1]
    assert set(done.detail) == {"status", "validator", "seconds"}
    assert done.detail["status"] == 200
    assert done.detail["validator"] == 'W/"new"'
    assert all(e.source == "ridewithgps/123" for e in events)
    text = " ".join(e.model_dump_json() for e in events)
    assert "SECRET" not in text
    assert "api_key" not in text
    assert "http://" not in text


def test_no_message_leaks_the_url_or_the_key() -> None:
    env = {"ROBOVIVA_RWGPS_API_KEY": "SECRET"}
    for step in ({"raise": "http", "status": 500}, {"raise": "timeout"}, {"raise": "dns"}):
        script = [step] * 3
        rig = Rig(script, env=env)
        with pytest.raises((UpstreamUnavailable, UpstreamUnreachable)) as info:
            rig.fetch()
        shown = f"{info.value.message} {info.value.detail}"
        assert "SECRET" not in shown
        assert "api_key" not in shown
        assert "http://" not in shown


@pytest.mark.parametrize(
    "key", ["", "0", "000", "abc", "1/2", "0x10", "1234567890123", "-1", "1 ", "١٢٣"]
)
def test_a_hand_built_reference_is_checked_again(key: str) -> None:
    from roboviva.contract import SourceRef

    provider = RideWithGpsProvider()
    ref = SourceRef(provider="ridewithgps", key=key, display="x")
    http = ScriptedHttpClient([])
    ctx = FetchContext(http=http, settings=Settings.from_env({}), emit=lambda _e: None)
    with pytest.raises(InvalidSource):
        provider.fetch(ref, validator=None, ctx=ctx)
    assert http.requests == []


def test_a_reference_of_another_provider_is_refused() -> None:
    from roboviva.contract import SourceRef

    provider = RideWithGpsProvider()
    ref = SourceRef(provider="other", key="1", display="x")
    ctx = FetchContext(
        http=ScriptedHttpClient([]), settings=Settings.from_env({}), emit=lambda _e: None
    )
    with pytest.raises(InvalidSource):
        provider.fetch(ref, validator=None, ctx=ctx)


@pytest.mark.parametrize(("text", "key"), VALID)
def test_the_fetch_url_is_rebuilt_from_the_id_for_every_valid_source(text: str, key: str) -> None:
    provider, ref = ProviderRegistry.default().resolve(text, allow_local=False)
    assert isinstance(provider, RideWithGpsProvider)
    http = ScriptedHttpClient([OK])
    ctx = FetchContext(http=http, settings=Settings.from_env({}), emit=lambda _e: None)
    provider.fetch(ref, validator=None, ctx=ctx)
    assert http.requests[0]["url"] == (
        f"http://ridewithgps.com/routes/{int(key)}.json?api_key=None&version=2"
    )


@pytest.mark.parametrize("text", [*INVALID, *FOREIGN, "-5", "1e5"])
def test_every_rejected_source_is_invalid_source_through_the_registry(text: str) -> None:
    with pytest.raises(InvalidSource) as info:
        ProviderRegistry.default().resolve(text, allow_local=False)
    assert info.value.code.value == "invalid_source"


def test_the_registry_message_for_a_foreign_source_is_built_from_the_hints() -> None:
    with pytest.raises(InvalidSource) as info:
        resolve_source("abc")
    assert info.value.message == (
        "'abc' is not a RideWithGPS route number or a ridewithgps.com/routes/<id> link"
    )


def test_the_builtin_provider_is_registered_and_found_by_name() -> None:
    registry = ProviderRegistry.default()
    assert isinstance(registry.get("ridewithgps"), RideWithGpsProvider)
    assert resolve_source("123").provider == "ridewithgps"
