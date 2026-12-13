# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""A RideWithGPS ``route.json`` (API version 2) to a ``Route`` (02 section 4.3).

A literal port of the legacy parser: the order of the reads and the float arithmetic are kept,
because the goldens compare floats exactly. RideWithGPS's names are inverted relative to ours:
its ``n`` (the short turn text) becomes ``Entry.description`` and its ``description`` becomes
``Entry.note``; a missing key defaults to ``""``.

Everything wrong with the payload is an ``UpstreamInvalidResponse`` (never a ``KeyError`` or
``TypeError`` as in legacy): ``empty``, ``undecodable`` (the body's first 2000 characters ride
along as ``detail``), or ``shape``. A ``shape`` error names the missing key in ``missing_key``
when a required key is absent; a value of the wrong type (a number where text belongs, a
non-object, a non-finite number) is a ``shape`` error without one.
"""

from __future__ import annotations

import json
import math
from typing import Any

from pydantic import ValidationError

from roboviva.errors import UpstreamInvalidResponse
from roboviva.model import Route
from roboviva.providers.ridewithgps.rules import RwgpsPoint, to_entry

__all__ = ["FEET_PER_METER", "MILES_PER_METER", "parse_route"]

MILES_PER_METER = 0.000621371192
FEET_PER_METER = 3.28084
_DETAIL_CHARS = 2000


def _shape(message: str, missing_key: str | None = None) -> UpstreamInvalidResponse:
    return UpstreamInvalidResponse(message, reason="shape", missing_key=missing_key)


def _object(value: object, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _shape(f"RideWithGPS sent {what} in an unexpected form")
    return value


def _required(mapping: dict[str, Any], key: str, what: str) -> Any:  # noqa: ANN401 - JSON value
    if key not in mapping:
        raise _shape(f"RideWithGPS sent {what} without '{key}'", missing_key=key)
    return mapping[key]


def _text(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise _shape(f"RideWithGPS sent {what} that is not text")
    return value


def _number(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise _shape(f"RideWithGPS sent {what} that is not a number")
    return value


def _decode(body: bytes) -> object:
    if not body:
        raise UpstreamInvalidResponse("RideWithGPS sent an empty response", reason="empty")
    try:
        return json.loads(body)
    except (ValueError, RecursionError) as exc:  # includes UnicodeDecodeError and JSONDecodeError
        raise UpstreamInvalidResponse(
            "RideWithGPS sent a response that could not be read",
            reason="undecodable",
            detail=body.decode("utf-8", "replace")[:_DETAIL_CHARS],
        ) from exc


def parse_route(body: bytes, route_id: int) -> Route:
    """The route in ``body``; raises ``UpstreamInvalidResponse`` for anything unreadable."""
    data = _object(_decode(body), "the route")
    route = _object(_required(data, "route", "the response"), "the route")
    name = _required(route, "name", "the route")
    if name is not None:
        name = _text(name, "the route name")
    course_points = _required(route, "course_points", "the route")
    if not isinstance(course_points, list):
        raise _shape("RideWithGPS sent the course points in an unexpected form")

    # The payload has no start or end marker: both are synthesised, each as a "Generic" point.
    names: list[str] = ["Start of route"]
    kinds: list[str] = ["Generic"]
    notes: list[str | None] = [None]
    distances: list[float] = [0.0]
    for raw in course_points:
        point = _object(raw, "a course point")
        description = _text(point["n"], "a course point") if "n" in point else ""
        note = _text(point["description"], "a course point") if "description" in point else ""
        kind = _text(_required(point, "t", "a course point"), "a course point")
        distance = _number(_required(point, "d", "a course point"), "a course point")
        names.append(description)
        kinds.append(kind)
        notes.append(note)
        distances.append(distance * MILES_PER_METER)  # meters to miles, as legacy

    metrics = _object(_required(route, "metrics", "the route"), "the route metrics")
    end_distance_mi = _number(_required(metrics, "distance", "the route metrics"), "the length")
    end_distance_mi *= MILES_PER_METER
    names.append("End of route")
    kinds.append("Generic")
    notes.append(None)
    distances.append(end_distance_mi)
    climb = _number(_required(metrics, "ele_gain", "the route metrics"), "the climb")

    last = len(distances) - 1
    points = [
        RwgpsPoint(
            instruction_str=kinds[i],
            description_str=names[i],
            absolute_distance=distances[i],
            prev_absolute_distance=distances[i - 1] if i > 0 else None,
            next_absolute_distance=distances[i + 1] if i < last else None,
            note_str=notes[i],
        )
        for i in range(last + 1)
    ]
    try:
        return Route(
            entries=tuple(to_entry(point) for point in points),
            length_mi=end_distance_mi,
            id=route_id,
            name=name,
            elevation_gain_ft=climb * FEET_PER_METER,
        )
    except ValidationError as exc:  # a value the model refuses; the input is not echoed
        raise _shape("RideWithGPS sent a route that could not be used") from exc
