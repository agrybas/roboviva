# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The RFC 9457 problem body: shape, and byte equality with sorted compact JSON."""

import json

import pytest

from roboviva.errors import ERROR_TABLE, ErrorCode, InternalError, InvalidRequest
from roboviva.problem import Problem, problem, problem_from, problem_json


@pytest.mark.parametrize("code", list(ErrorCode))
def test_problem_json_equals_sorted_compact_json(code: ErrorCode) -> None:
    body = problem_from(_error_for(code))
    expected = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    assert problem_json(body) == expected.encode("utf-8")


def _error_for(code: ErrorCode) -> InvalidRequest:
    # Any RobovivaError subclass works: only .code and .message matter to problem_from.
    from roboviva.errors import RobovivaError

    cls = next(c for c in RobovivaError.__subclasses__() if getattr(c, "code", None) is code)
    return cls("one line")  # type: ignore[return-value]


@pytest.mark.parametrize("code", list(ErrorCode))
def test_problem_from_uses_the_table(code: ErrorCode) -> None:
    body = problem_from(_error_for(code))
    info = ERROR_TABLE[code]
    assert body.code == code.value
    assert body.status == info.http_status
    assert body.retryable is info.retryable
    assert body.title == info.title
    assert body.type == f"urn:roboviva:error:{code.value}"
    assert body.detail == "one line"


def test_problem_never_carries_the_private_detail() -> None:
    body = problem_from(InternalError("public", detail="secret traceback"))
    assert "secret" not in problem_json(body).decode()


def test_transport_only_problem() -> None:
    body = problem("not_found", 404, "Not found", "no such page")
    assert body.model_dump() == {
        "code": "not_found",
        "detail": "no such page",
        "retryable": False,
        "status": 404,
        "title": "Not found",
        "type": "urn:roboviva:error:not_found",
    }


def test_fields_are_declared_alphabetically() -> None:
    names = list(Problem.model_fields)
    assert names == sorted(names)
