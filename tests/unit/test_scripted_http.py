# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The scripted HTTP double honours the corpus script format and its first-party verbs."""

import json
import time
from pathlib import Path

import pytest
from roboviva_testing.scripted_http import ScriptedHttpClient

from roboviva.ports import HttpConnectionError, HttpRequest, HttpTimeout

URL = "http://example.test/routes/1.json?api_key=None&version=2"


def _get(client: ScriptedHttpClient, **headers: str) -> object:
    return client.get(HttpRequest(url=URL, headers=headers, timeout=5.0))


def test_a_response_step() -> None:
    client = ScriptedHttpClient(
        [{"status": 200, "headers": {"ETag": 'W/"abc"'}, "body": '{"a": 1}'}]
    )
    response = client.get(HttpRequest(url=URL))
    assert response.status == 200
    assert response.body == b'{"a": 1}'
    assert response.header("etag") == 'W/"abc"'


def test_defaults_and_bytes_bodies() -> None:
    client = ScriptedHttpClient([{}, {"body": b"\xff\x00"}, {"status": 304}])
    assert client.get(HttpRequest(url=URL)).status == 200
    assert client.get(HttpRequest(url=URL)).body == b"\xff\x00"
    assert client.get(HttpRequest(url=URL)).body == b""


def test_raise_timeout_and_connection_kinds() -> None:
    client = ScriptedHttpClient(
        [{"raise": "timeout"}, {"raise": "dns"}, {"raise": "connect"}, {"raise": "tls"}]
    )
    with pytest.raises(HttpTimeout):
        client.get(HttpRequest(url=URL))
    for kind in ("dns", "connect", "tls"):
        with pytest.raises(HttpConnectionError) as caught:
            client.get(HttpRequest(url=URL))
        assert caught.value.kind == kind


def test_raise_http_is_returned_as_a_status() -> None:
    client = ScriptedHttpClient([{"raise": "http", "status": 404}, {"raise": "http"}])
    assert client.get(HttpRequest(url=URL)).status == 404
    assert client.get(HttpRequest(url=URL)).status == 404


def test_delay_sleeps_then_answers() -> None:
    client = ScriptedHttpClient([{"delay": 0.05, "status": 200}])
    started = time.perf_counter()
    assert client.get(HttpRequest(url=URL)).status == 200
    assert time.perf_counter() - started >= 0.04


def test_requests_are_recorded_urllib2_style() -> None:
    client = ScriptedHttpClient([{}, {}])
    client.get(HttpRequest(url=URL, headers={"If-None-Match": "x"}, timeout=7.0))
    client.get(HttpRequest(url=URL))
    assert client.requests == [
        {"url": URL, "headers": {"If-none-match": "x"}, "timeout": 7.0},
        {"url": URL, "headers": {}, "timeout": 5.0},
    ]


def test_an_exhausted_script_is_an_assertion_error() -> None:
    client = ScriptedHttpClient([{}])
    client.get(HttpRequest(url=URL))
    with pytest.raises(AssertionError, match="made 2 requests but the script only defines 1"):
        client.get(HttpRequest(url=URL))


def test_record_to_writes_the_requests(tmp_path: Path) -> None:
    path = tmp_path / "requests.json"
    client = ScriptedHttpClient([{}], record_to=str(path))
    client.get(HttpRequest(url=URL))
    assert json.loads(path.read_text(encoding="utf-8"))[0]["url"] == URL
