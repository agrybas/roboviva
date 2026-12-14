# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The RideWithGPS payload parser: structure, inversion, arithmetic and every failure shape."""

import json
from typing import Any

import pytest
from roboviva_testing.rwgps import payload

from roboviva.errors import UpstreamInvalidResponse
from roboviva.model import Color, Instruction, Modifier
from roboviva.providers.ridewithgps.parse import FEET_PER_METER, MILES_PER_METER, parse_route


def parse(body: bytes) -> Any:
    return parse_route(body, 7)


def failure(body: bytes) -> UpstreamInvalidResponse:
    with pytest.raises(UpstreamInvalidResponse) as info:
        parse(body)
    return info.value


def test_a_route_with_no_course_points_still_has_both_sentinels() -> None:
    route = parse(payload([], distance=1000.0))
    assert [e.description for e in route.entries] == ["Start of route", "End of route"]
    assert route.entries[0].absolute_distance == 0.0
    assert route.entries[1].absolute_distance == 1000.0 * MILES_PER_METER
    assert route.entries[0].for_distance == 1000.0 * MILES_PER_METER
    assert route.entries[1].for_distance is None


def test_header_fields_and_unit_conversion() -> None:
    route = parse(payload(name="Ride", distance=5000.0, ele_gain=250.0))
    assert route.id == 7
    assert route.name == "Ride"
    assert route.length_mi == 5000.0 * MILES_PER_METER
    assert route.elevation_gain_ft == 250.0 * FEET_PER_METER


def test_a_null_name_is_no_name() -> None:
    assert parse(payload(name=None)).name is None


def test_rideWithGPS_field_names_are_inverted() -> None:
    route = parse(payload([{"t": "Right", "n": "Foo", "description": "Bring cash", "d": 10}]))
    cue = route.entries[1]
    assert (cue.description, cue.note, cue.instruction) == ("Foo", "Bring cash", Instruction.RIGHT)


def test_missing_n_and_description_default_to_empty() -> None:
    cue = parse(payload([{"t": "Left", "d": 10}])).entries[1]
    assert (cue.description, cue.note) == ("", "")


def test_distances_and_for_distances_chain_between_neighbours() -> None:
    route = parse(payload([{"t": "Left", "d": 100}, {"t": "Right", "d": 300.5}], distance=1000))
    ats = [e.absolute_distance for e in route.entries]
    assert ats == [0.0, 100 * MILES_PER_METER, 300.5 * MILES_PER_METER, 1000 * MILES_PER_METER]
    fors = [e.for_distance for e in route.entries]
    assert fors == [ats[1] - ats[0], ats[2] - ats[1], ats[3] - ats[2], None]


def test_the_rules_apply_to_each_point() -> None:
    route = parse(
        payload(
            [
                {"t": "Right", "n": "Bear right onto Foo", "d": 1000},
                {"t": "Danger", "n": "[U] Gravel", "d": 1010},
            ]
        )
    )
    bear, tagged = route.entries[1], route.entries[2]
    assert (bear.description, bear.modifier) == ("Foo", Modifier.SLIGHT)
    assert (tagged.instruction, tagged.color, tagged.description) == ("U", Color.YELLOW, "Gravel")


def test_unicode_survives() -> None:
    route = parse(payload([{"t": "Left", "n": "Zeppelinstraße — Δ", "d": 5}]))
    assert route.entries[1].description == "Zeppelinstraße — Δ"


def test_utf8_bytes_with_a_bom_or_in_other_unicode_widths_decode() -> None:
    text = payload().decode("utf-8")
    assert parse(text.encode("utf-16")).name == "R"
    assert parse(text.encode("utf-32-le")).name == "R"


def test_a_big_route_parses() -> None:
    points = [{"t": "Right", "n": f"Turn right onto S{i}", "d": float(i)} for i in range(20_000)]
    assert len(parse(payload(points)).entries) == 20_002


def test_empty_body() -> None:
    error = failure(b"")
    assert error.reason == "empty"
    assert error.missing_key is None


@pytest.mark.parametrize(
    "body", [b"{not json", b"\xff\xfe\x00bad", b"[1, 2", b"NaN garbage", b"   ", b"nul"]
)
def test_undecodable_bodies(body: bytes) -> None:
    error = failure(body)
    assert error.reason == "undecodable"
    assert error.detail == body.decode("utf-8", "replace")


def test_undecodable_detail_is_cut_at_2000_characters() -> None:
    error = failure(b"{" + b"x" * 5000)
    assert error.detail is not None
    assert len(error.detail) == 2000


def test_deeply_nested_json_is_undecodable_not_a_crash() -> None:
    assert failure(b"[" * 200_000 + b"]" * 200_000).reason == "undecodable"


def test_an_oversized_integer_is_undecodable() -> None:
    assert failure(b'{"route": ' + b"9" * 6000 + b"}").reason == "undecodable"


def drop(path: list[str]) -> bytes:
    data = json.loads(payload([{"t": "Left", "d": 1}]))
    node = data
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]
    return json.dumps(data).encode()


@pytest.mark.parametrize(
    ("path", "key"),
    [
        (["route"], "route"),
        (["route", "name"], "name"),
        (["route", "course_points"], "course_points"),
        (["route", "metrics"], "metrics"),
        (["route", "metrics", "distance"], "distance"),
        (["route", "metrics", "ele_gain"], "ele_gain"),
        (["route", "course_points", "0", "t"], "t"),
        (["route", "course_points", "0", "d"], "d"),
    ],
)
def test_a_missing_required_key_is_named(path: list[str], key: str) -> None:
    data = json.loads(payload([{"t": "Left", "d": 1}]))
    node: Any = data
    for part in path[:-1]:
        node = node[int(part)] if part.isdigit() else node[part]
    del node[path[-1]]
    error = failure(json.dumps(data).encode())
    assert (error.reason, error.missing_key) == ("shape", key)
    assert error.message == "RideWithGPS sent a response Roboviva could not read; try again later"


def test_the_flat_shape_without_api_key_is_a_missing_route() -> None:
    flat = {"name": "R", "course_points": [], "distance": 1609.0, "elevation_gain": 30.0}
    error = failure(json.dumps(flat).encode())
    assert (error.reason, error.missing_key) == ("shape", "route")


def test_legacy_read_order_is_kept() -> None:
    """Course points are read before the metrics, so both missing reports the points' problem."""
    data: dict[str, Any] = {"route": {"name": "R", "course_points": [{"n": "x"}]}}
    assert failure(json.dumps(data).encode()).missing_key == "t"
    data = {"route": {"course_points": [], "metrics": {}}}
    assert failure(json.dumps(data).encode()).missing_key == "name"


def break_at(where: str, value: object) -> bytes:
    data = json.loads(payload([{"t": "Left", "n": "x", "description": "y", "d": 1}]))
    route = data["route"]
    point = route["course_points"][0]
    match where:
        case "top":
            data = value
        case "route":
            data["route"] = value
        case "name":
            route["name"] = value
        case "points":
            route["course_points"] = value
        case "point":
            route["course_points"][0] = value
        case "n" | "description" | "t" | "d":
            point[where] = value
        case "metrics":
            route["metrics"] = value
        case "distance" | "ele_gain":
            route["metrics"][where] = value
    return json.dumps(data).encode()


@pytest.mark.parametrize(
    ("where", "value"),
    [
        ("top", []),
        ("top", "text"),
        ("top", 5),
        ("top", None),
        ("route", []),
        ("route", None),
        ("name", 5),
        ("name", ["R"]),
        ("points", {}),
        ("points", "none"),
        ("points", None),
        ("point", "text"),
        ("point", None),
        ("point", [1]),
        ("n", None),
        ("n", 5),
        ("n", ["x"]),
        ("description", None),
        ("description", 1.5),
        ("t", None),
        ("t", 3),
        ("t", {"a": 1}),
        ("d", "100"),
        ("d", None),
        ("d", True),
        ("d", [1]),
        ("metrics", []),
        ("metrics", None),
        ("distance", "far"),
        ("distance", None),
        ("distance", False),
        ("ele_gain", "up"),
        ("ele_gain", None),
    ],
)
def test_a_value_of_the_wrong_type_is_a_shape_error_without_a_missing_key(
    where: str, value: object
) -> None:
    error = failure(break_at(where, value))
    assert (error.reason, error.missing_key) == ("shape", None)
    assert isinstance(error.message, str)
    assert "\n" not in error.message


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("where", ["d", "distance", "ele_gain"])
def test_a_non_finite_number_is_a_shape_error(token: str, where: str) -> None:
    body = break_at(where, "@@").replace(b'"@@"', token.encode())
    error = failure(body)
    assert (error.reason, error.missing_key) == ("shape", None)


def test_python_ints_and_floats_are_both_numbers() -> None:
    parse(payload([{"t": "Left", "d": 5}, {"t": "Left", "d": 6.5}], distance=100, ele_gain=3))


@pytest.mark.parametrize("where", ["n", "t", "d", "name", "route"])
def test_a_message_never_contains_payload_text(where: str) -> None:
    error = failure(break_at(where, {"TOPSECRET": ["TOPSECRET"]}))
    assert "TOPSECRET" not in error.message
