# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The harness ``fetch_json`` operation and its error shim (06 sections 2.3 and 2.4).

The parity itself is the harness's job; these tests pin the shim's rules (it keys on structure,
never on message text) and the network guard that surrounds the operation.
"""

import importlib
import socket
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from roboviva_testing.rwgps import payload

from roboviva.errors import (
    InternalError,
    RouteNotFound,
    UpstreamInvalidResponse,
    UpstreamUnavailable,
    UpstreamUnreachable,
)

HARNESS_TESTS = Path(__file__).resolve().parents[2] / "harness" / "tests"
OK = {"status": 200, "headers": {"ETag": 'W/"e"'}, "body": payload().decode()}


@pytest.fixture
def ops() -> Iterator[Any]:
    saved = sys.modules.pop("new_backend", None)
    sys.path.insert(0, str(HARNESS_TESTS))
    try:
        yield importlib.import_module("new_backend").Ops()
    finally:
        sys.path.remove(str(HARNESS_TESTS))
        sys.modules.pop("new_backend", None)
        if saved is not None:
            sys.modules["new_backend"] = saved


def test_a_success_reports_the_etag_the_route_and_the_requests(ops: Any) -> None:
    result = ops.fetch_json(123, None, [OK])
    assert result["ok"] is True
    assert result["etag"] == 'W/"e"'
    assert result["route"]["entries"][0]["description"] == "Start of route"
    assert result["requests"] == [
        {
            "url": "http://ridewithgps.com/routes/123.json?api_key=None&version=2",
            "headers": {},
            "timeout": 5.0,
        }
    ]


def test_a_304_has_the_etag_and_no_route(ops: Any) -> None:
    result = ops.fetch_json(123, 'W/"c"', [{"raise": "http", "status": 304}])
    assert (result["ok"], result["etag"], result["route"]) == (True, 'W/"c"', None)
    assert result["requests"][0]["headers"] == {"If-none-match": 'W/"c"'}


def test_an_explicit_api_key_is_used_and_the_sentinel_is_not(ops: Any) -> None:
    assert "api_key=SECRET&" in ops.fetch_json(1, None, [OK], "SECRET")["requests"][0]["url"]
    assert "api_key=None&" in ops.fetch_json(1, None, [OK], "__unset__")["requests"][0]["url"]
    assert "api_key=None&" in ops.fetch_json(1, None, [OK], None)["requests"][0]["url"]


def test_the_host_environment_is_ignored(ops: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROBOVIVA_RWGPS_API_KEY", "FROM-ENV")
    monkeypatch.setenv("ROBOVIVA_HTTP_ATTEMPTS", "1")
    result = ops.fetch_json(1, None, [{"raise": "timeout"}] * 3)
    assert "api_key=None&" in result["requests"][0]["url"]
    assert len(result["requests"]) == 3


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ([{"raise": "http", "status": 404}], ("RideWithGpsError", "Unknown Route ID: 123")),
        ([{"raise": "http", "status": 403}], ("RideWithGpsError", "Unknown Route ID: 123")),
        (
            [{"raise": "timeout"}] * 3,
            ("RideWithGpsError", "No data from RideWithGPS after 3 tries"),
        ),
        (
            [{"status": 200, "body": ""}],
            ("RideWithGpsError", "No data from RideWithGPS after 3 tries"),
        ),
        (
            [{"status": 200, "body": "{not json"}],
            ("RideWithGpsError", "Error decoding JSON output:\n {not json"),
        ),
        (
            [{"status": 200, "body": '{"name": "R"}'}],
            ("KeyError", "'route'"),
        ),
    ],
)
def test_preserved_failures_are_translated_to_their_legacy_names(
    ops: Any, script: list[dict[str, Any]], expected: tuple[str, str]
) -> None:
    result = ops.fetch_json(123, None, script)
    assert result["ok"] is False
    assert (result["error"]["type"], result["error"]["message"]) == expected


def test_a_server_error_keeps_its_true_class_and_message(ops: Any) -> None:
    """The accepted H3 divergence: the shim does not translate it."""
    result = ops.fetch_json(123, None, [{"raise": "http", "status": 500}])
    assert result["error"] == {
        "type": "UpstreamUnavailable",
        "message": "RideWithGPS had a problem (HTTP 500); try again later",
    }


def test_the_shim_keys_on_structure_not_on_message_text(ops: Any) -> None:
    shim = type(ops)._legacy_error
    # the same text under a different reason is not translated
    other = UpstreamInvalidResponse("RideWithGPS sent an empty response", reason="too_large")
    assert shim(other, 5, 3)["type"] == "UpstreamInvalidResponse"
    # a message that merely looks legacy does not make it legacy
    lookalike = UpstreamUnavailable("Unknown Route ID: 5", reason="http_status")
    assert shim(lookalike, 5, 3) == {
        "type": "UpstreamUnavailable",
        "message": "Unknown Route ID: 5",
    }
    # the structure alone decides
    assert (
        shim(RouteNotFound("anything", reason="private"), 5, 3)["message"] == "Unknown Route ID: 5"
    )
    assert shim(UpstreamUnreachable("x", reason="budget"), 5, 3)["type"] == "RideWithGpsError"
    assert shim(UpstreamUnreachable("x", reason="dns"), 5, 3)["type"] == "UpstreamUnreachable"
    shape = UpstreamInvalidResponse("x", reason="shape", missing_key="metrics")
    assert shim(shape, 5, 3) == {"type": "KeyError", "message": "'metrics'"}
    assert shim(UpstreamInvalidResponse("x", reason="shape"), 5, 3)["type"] == (
        "UpstreamInvalidResponse"
    )
    assert shim(InternalError("x"), 5, 3)["type"] == "InternalError"


def test_the_removed_csv_operations_say_so(ops: Any) -> None:
    with pytest.raises(NotImplementedError, match=r"removed: see KNOWN_DIVERGENCES\.md"):
        ops.fetch_csv(1, None, [])
    with pytest.raises(NotImplementedError, match=r"removed: see KNOWN_DIVERGENCES\.md"):
        ops.csv_rows_to_entries([], False)


def test_the_network_guard_blocks_the_outside_world_during_an_operation_only(ops: Any) -> None:
    module = sys.modules["new_backend"]
    connect = socket.socket.connect
    with module._network_guard():
        assert socket.socket.connect is not connect
        with socket.socket() as sock, pytest.raises(AssertionError, match="network access"):
            sock.connect(("192.0.2.1", 80))
    assert socket.socket.connect is connect


@pytest.mark.parametrize(
    ("address", "local"),
    [
        (("127.0.0.1", 80), True),
        (("::1", 80, 0, 0), True),
        (("localhost", 80), True),
        ("/tmp/socket", True),  # noqa: S108
        (("192.0.2.1", 80), False),
        (("ridewithgps.com", 80), False),
    ],
)
def test_loopback_detection(ops: Any, address: Any, local: bool) -> None:
    assert sys.modules["new_backend"]._is_loopback(address) is local
