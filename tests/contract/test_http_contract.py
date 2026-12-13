# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The scripted client against the HTTP client contract."""

from collections.abc import Iterator, Mapping

import pytest
from roboviva_testing.contracts import HttpClientContract
from roboviva_testing.loopback import LoopbackServer, reply
from roboviva_testing.scripted_http import ScriptedHttpClient

from roboviva.net.urllib_client import UrllibHttpClient
from roboviva.ports import HttpClient
from roboviva.settings import Settings


class TestScriptedHttpClient(HttpClientContract):
    def make_client(
        self, status: int, headers: Mapping[str, str], body: bytes
    ) -> tuple[HttpClient, str]:
        step = {"status": status, "headers": dict(headers), "body": body}
        return ScriptedHttpClient([step] * 4), "http://example.test/x"


class TestUrllibHttpClient(HttpClientContract):
    @pytest.fixture(autouse=True)
    def _server(self) -> Iterator[None]:
        self.answer: tuple[int, Mapping[str, str], bytes] = (200, {}, b"")
        with LoopbackServer(
            lambda h: reply(h, self.answer[0], self.answer[2], dict(self.answer[1]))
        ) as server:
            self.server = server
            yield

    def make_client(
        self, status: int, headers: Mapping[str, str], body: bytes
    ) -> tuple[HttpClient, str]:
        self.answer = (status, headers, body)
        client = UrllibHttpClient(Settings.from_env({}), proxies={})
        return client, self.server.url("/x")
