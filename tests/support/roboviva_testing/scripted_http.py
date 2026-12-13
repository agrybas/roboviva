# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""A scripted ``HttpClient`` for tests (06-testing-and-parity.md section 2.5).

A script is an ordered list of what the server does on each successive call. The corpus format:

    {"status": 200, "headers": {"ETag": "..."}, "body": "..."}   answer with this response
    {"raise": "timeout"}                                          raise HttpTimeout
    {"raise": "http", "status": 404}                              answer with that status, no body

and the first-party-only verbs (the corpus never uses them):

    {"raise": "dns" | "connect" | "tls"}                          raise HttpConnectionError
    {"delay": seconds, ...}                                       sleep first, then do the rest
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from roboviva.ports import HttpConnectionError, HttpRequest, HttpResponse, HttpTimeout

__all__ = ["ScriptedHttpClient"]

Step = Mapping[str, Any]


class ScriptedHttpClient:
    """Answers each ``get`` from the next step of the script and records the request."""

    def __init__(self, script: Sequence[Step], *, record_to: str | None = None) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []
        self._record_to = record_to

    def get(self, request: HttpRequest) -> HttpResponse:
        """Record the request, then play the next step."""
        self.requests.append(
            {
                "url": request.url,
                # recorded the way urllib2 recorded header keys: name.capitalize()
                "headers": {name.capitalize(): value for name, value in request.headers.items()},
                "timeout": request.timeout,
            }
        )
        if self._record_to is not None:
            Path(self._record_to).write_text(json.dumps(self.requests), encoding="utf-8")
        index = len(self.requests) - 1
        if index >= len(self.script):
            raise AssertionError(
                f"the code made {index + 1} requests but the script only defines "
                f"{len(self.script)}; either the retry count changed or the script is short"
            )
        step = self.script[index]
        delay = step.get("delay")
        if delay:
            time.sleep(float(delay))
        match step.get("raise"):
            case "timeout":
                raise HttpTimeout("timed out")
            case "dns" | "connect" | "tls" as kind:
                raise HttpConnectionError(kind)
            case "http":
                return HttpResponse(status=int(step.get("status", 404)), headers={}, body=b"")
            case _:
                body = step.get("body")
                return HttpResponse(
                    status=int(step.get("status", 200)),
                    headers=dict(step.get("headers") or {}),
                    body=body.encode("utf-8") if isinstance(body, str) else (body or b""),
                )
