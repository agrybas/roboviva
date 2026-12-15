# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The error table, the exception classes and the pydantic-free import of the errors module."""

import re
import subprocess
import sys

import pytest

from roboviva import errors
from roboviva.errors import (
    ERROR_TABLE,
    ConfigurationError,
    ErrorCode,
    InternalError,
    InvalidRequest,
    InvalidSource,
    RenderFailed,
    RobovivaError,
    RouteNotFound,
    StorageFailed,
    UpstreamInvalidResponse,
    UpstreamUnavailable,
    UpstreamUnreachable,
)

CLASSES: dict[ErrorCode, type[RobovivaError]] = {
    ErrorCode.INVALID_REQUEST: InvalidRequest,
    ErrorCode.INVALID_SOURCE: InvalidSource,
    ErrorCode.ROUTE_NOT_FOUND: RouteNotFound,
    ErrorCode.UPSTREAM_UNAVAILABLE: UpstreamUnavailable,
    ErrorCode.UPSTREAM_INVALID_RESPONSE: UpstreamInvalidResponse,
    ErrorCode.UPSTREAM_UNREACHABLE: UpstreamUnreachable,
    ErrorCode.RENDER_FAILED: RenderFailed,
    ErrorCode.STORAGE_FAILED: StorageFailed,
    ErrorCode.INVALID_CONFIGURATION: ConfigurationError,
    ErrorCode.INTERNAL_ERROR: InternalError,
}

# (http status, cli exit code, retryable) per code: 02 section 6.2, verbatim.
EXPECTED = {
    ErrorCode.INVALID_REQUEST: (400, 2, False),
    ErrorCode.INVALID_SOURCE: (400, 2, False),
    ErrorCode.ROUTE_NOT_FOUND: (404, 3, False),
    ErrorCode.UPSTREAM_UNAVAILABLE: (502, 4, True),
    ErrorCode.UPSTREAM_INVALID_RESPONSE: (502, 4, False),
    ErrorCode.UPSTREAM_UNREACHABLE: (504, 5, True),
    ErrorCode.RENDER_FAILED: (500, 6, False),
    ErrorCode.STORAGE_FAILED: (503, 7, True),
    ErrorCode.INVALID_CONFIGURATION: (500, 2, False),
    ErrorCode.INTERNAL_ERROR: (500, 1, False),
}

# One example of every message in the style table of 02 section 6.2.
MESSAGE_EXAMPLES = {
    ErrorCode.INVALID_SOURCE: (
        "'abc' is not a RideWithGPS route number or a ridewithgps.com/routes/<id> link"
    ),
    ErrorCode.ROUTE_NOT_FOUND: "route 54079314 was not found on RideWithGPS; check the number",
    ErrorCode.UPSTREAM_UNAVAILABLE: "RideWithGPS had a problem (HTTP 503); try again later",
    ErrorCode.UPSTREAM_INVALID_RESPONSE: (
        "RideWithGPS sent a response Roboviva could not read; try again later"
    ),
    ErrorCode.UPSTREAM_UNREACHABLE: (
        "ridewithgps.com did not respond in time (3 tries); try again later"
    ),
    ErrorCode.RENDER_FAILED: (
        "could not make the PDF for route 54079314; please report this route number"
    ),
    ErrorCode.INVALID_CONFIGURATION: (
        "ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast'"
    ),
    ErrorCode.INVALID_REQUEST: "unknown parameter 'template'; accepted: source, format",
    ErrorCode.STORAGE_FAILED: "could not store the pdf sheet; try again later",
    ErrorCode.INTERNAL_ERROR: "an unexpected error occurred; please report it",
}


def test_table_is_exhaustive_over_error_code() -> None:
    assert set(ERROR_TABLE) == set(ErrorCode)
    assert set(CLASSES) == set(ErrorCode)
    assert set(EXPECTED) == set(ErrorCode)
    assert set(MESSAGE_EXAMPLES) == set(ErrorCode)


@pytest.mark.parametrize("code", list(ErrorCode))
def test_table_rows(code: ErrorCode) -> None:
    info = ERROR_TABLE[code]
    assert info.code is code
    assert (info.http_status, info.exit_code, info.retryable) == EXPECTED[code]
    assert info.title
    assert CLASSES[code].code is code
    assert CLASSES[code]("m").info is info


def test_the_set_of_codes_is_closed() -> None:
    assert {c.value for c in ErrorCode} == {
        "invalid_request", "invalid_source", "route_not_found", "upstream_unavailable",
        "upstream_invalid_response", "upstream_unreachable", "render_failed", "storage_failed",
        "invalid_configuration", "internal_error",
    }  # fmt: skip


def test_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        ERROR_TABLE[ErrorCode.INTERNAL_ERROR] = ERROR_TABLE[ErrorCode.INVALID_REQUEST]  # type: ignore[index]


@pytest.mark.parametrize("code", list(ErrorCode))
def test_message_examples_are_one_line_without_urls_paths_or_reprs(code: ErrorCode) -> None:
    message = MESSAGE_EXAMPLES[code]
    assert "\n" not in message
    assert not re.search(r"https?://|\?\w+=|[/\\]\w+/\w+\.\w+|Traceback|object at 0x", message)
    assert not message.endswith(".")


def test_error_carries_public_and_private_text() -> None:
    exc = UpstreamUnavailable("m", detail="d", reason="http_status", retry_after=7)
    assert (exc.message, exc.detail, exc.reason, exc.retry_after) == ("m", "d", "http_status", 7)
    assert str(exc) == "m"
    assert exc.info.http_status == 502


def test_defaults_are_none() -> None:
    exc = InvalidRequest("m")
    assert (exc.detail, exc.reason, exc.retry_after) == (None, None, None)


def test_upstream_invalid_response_carries_a_structured_missing_key() -> None:
    exc = UpstreamInvalidResponse("m", reason="shape", missing_key="route")
    assert exc.missing_key == "route"
    assert UpstreamInvalidResponse("m").missing_key is None


def test_configuration_error_aggregates_problems() -> None:
    exc = ConfigurationError("a; b", problems=["a", "b"])
    assert exc.problems == ("a", "b")
    assert ConfigurationError("only").problems == ("only",)


def test_every_error_is_a_robovivaerror_but_not_baseexception_only() -> None:
    for cls in CLASSES.values():
        assert issubclass(cls, RobovivaError)
        assert issubclass(cls, Exception)


def test_problem_helpers_are_served_lazily() -> None:
    from roboviva.errors import Problem, problem, problem_from, problem_json

    body = problem_from(InvalidRequest("nope"))
    assert isinstance(body, Problem)
    assert problem_json(body).startswith(b"{")
    assert problem("not_found", 404, "Not found", "no such page").status == 404


def test_unknown_attribute_is_an_attribute_error() -> None:
    with pytest.raises(AttributeError, match="no attribute 'nope'"):
        errors.nope  # noqa: B018


def _modules_after(statement: str) -> set[str]:
    code = f"import sys; {statement}; print('\\n'.join(sorted(sys.modules)))"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, encoding="utf-8", check=True
    ).stdout
    return set(out.split())


def test_errors_imports_without_pydantic() -> None:
    loaded = _modules_after("import roboviva.errors")
    assert "roboviva.errors" in loaded
    assert not {m for m in loaded if m.split(".")[0].startswith("pydantic")}
    assert "roboviva.problem" not in loaded


def test_touching_problem_loads_pydantic() -> None:
    loaded = _modules_after("from roboviva.errors import problem_from")
    assert "roboviva.problem" in loaded
    assert "pydantic" in loaded


def test_safe_echo() -> None:
    from roboviva.errors import safe_echo

    assert safe_echo("abc") == "abc"
    assert safe_echo("x" * 50) == "x" * 40 + "..."
    assert safe_echo("x" * 50, 5) == "xxxxx..."
    assert safe_echo("a\nb") == "?"
    assert safe_echo("") == "?"
