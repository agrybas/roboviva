# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The scripted client against the HTTP client contract."""

from collections.abc import Mapping

from roboviva_testing.contracts import HttpClientContract
from roboviva_testing.scripted_http import ScriptedHttpClient

from roboviva.ports import HttpClient


class TestScriptedHttpClient(HttpClientContract):
    def make_client(
        self, status: int, headers: Mapping[str, str], body: bytes
    ) -> tuple[HttpClient, str]:
        step = {"status": status, "headers": dict(headers), "body": body}
        return ScriptedHttpClient([step] * 4), "http://example.test/x"
