# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Enums, Entry and Route: coercion, the id rule, the dump shape and the debug text (06 6.2)."""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from roboviva.model import Color, Entry, Instruction, Modifier, Route

ENTRY_KEYS = {
    "instruction",
    "description",
    "absolute_distance",
    "note",
    "modifier",
    "for_distance",
    "color",
}
ROUTE_KEYS = {"name", "id", "entries", "elevation_gain_ft", "length_mi"}


def _entry(**overrides: Any) -> Entry:
    fields: dict[str, Any] = {"instruction": "L", "description": "Foo", "absolute_distance": 1}
    return Entry(**{**fields, **overrides})


def _route(**overrides: Any) -> Route:
    fields: dict[str, Any] = {"entries": [_entry()], "length_mi": 10, "id": 123}
    return Route(**{**fields, **overrides})


def test_enum_values_are_the_legacy_strings() -> None:
    assert {m.name: m.value for m in Instruction} == {
        "LEFT": "L",
        "RIGHT": "R",
        "STRAIGHT": "S",
        "PIT": "PIT",
        "DANGER": "!",
        "CROSSES": "X",
        "CAT_HC": "CHC",
        "CAT_1": "C1",
        "CAT_2": "C2",
        "CAT_3": "C3",
        "CAT_4": "C4",
        "CAT_5": "C5",
        "SUMMIT": "^",
        "FIRST_AID": "+",
        "NONE": "",
    }
    assert {m.name: m.value for m in Modifier} == {"NONE": "", "SLIGHT": "B", "QUICK": "Q"}
    assert {m.name: m.value for m in Color} == {"NONE": "None", "GRAY": "Gray", "YELLOW": "Yellow"}


def test_enum_members_behave_as_strings() -> None:
    assert Modifier.QUICK + Instruction.RIGHT == "QR"
    assert isinstance(Instruction.LEFT, str)
    assert f"{Instruction.LEFT}" == "L"
    assert "L" in {Instruction.LEFT}


def test_entry_defaults() -> None:
    entry = _entry()
    assert (entry.note, entry.modifier, entry.for_distance, entry.color) == (
        "",
        Modifier.NONE,
        None,
        Color.NONE,
    )


@pytest.mark.parametrize(("raw", "expected"), [(4, 4.0), ("3.5", 3.5), (-1.5, -1.5)])
def test_distances_coerce_as_legacy_float_did(raw: object, expected: float) -> None:
    entry = _entry(absolute_distance=raw, for_distance=raw)
    assert entry.absolute_distance == expected
    assert isinstance(entry.absolute_distance, float)
    assert entry.for_distance == expected


def test_non_numeric_distance_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _entry(absolute_distance="far")


def test_enum_fields_accept_value_strings_and_reject_others() -> None:
    entry = _entry(modifier="B", color="Gray")
    assert entry.modifier is Modifier.SLIGHT
    assert entry.color is Color.GRAY
    with pytest.raises(ValidationError):
        _entry(modifier="Z")
    with pytest.raises(ValidationError):
        _entry(color="Purple")


def test_instruction_is_free_text() -> None:
    assert _entry(instruction="U-Turn").instruction == "U-Turn"


def test_unknown_keys_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Entry.model_validate({"instruction": "", "description": "", "absolute_distance": 0, "x": 1})
    with pytest.raises(ValidationError):
        _route(extra=1)


def test_models_are_frozen_and_hashable() -> None:
    entry, route = _entry(), _route()
    with pytest.raises(ValidationError):
        entry.note = "changed"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        route.name = "changed"  # type: ignore[misc]
    assert hash(entry) == hash(_entry())
    assert hash(route) == hash(_route())
    assert isinstance(route.entries, tuple)


def test_entry_dump_has_exactly_the_harness_keys() -> None:
    dump = _entry(modifier="Q", color="Yellow", for_distance=2).model_dump(mode="json")
    assert set(dump) == ENTRY_KEYS
    assert dump == {
        "instruction": "L",
        "description": "Foo",
        "absolute_distance": 1.0,
        "note": "",
        "modifier": "Q",
        "for_distance": 2.0,
        "color": "Yellow",
    }
    assert type(dump["modifier"]) is str
    assert _entry().model_dump(mode="json")["for_distance"] is None


def test_route_dump_has_exactly_the_harness_keys_and_lists_entries() -> None:
    dump = _route(name="R", elevation_gain_ft=5).model_dump(mode="json")
    assert set(dump) == ROUTE_KEYS
    assert isinstance(dump["entries"], list)
    assert dump["id"] == 123
    assert dump["length_mi"] == 10.0
    assert dump["elevation_gain_ft"] == 5.0


def test_dump_round_trips_through_validate_and_json() -> None:
    route = _route(name="Φθινοπωρινός", entries=[_entry(modifier="B", color="Gray")])
    again = Route.model_validate(route.model_dump(mode="json"))
    assert again == route
    assert Route.model_validate_json(route.model_dump_json()) == route
    assert json.loads(route.model_dump_json()) == route.model_dump(mode="json")


@pytest.mark.parametrize("bad", ["123", "", 1.5, True, False, [1]])
def test_route_id_must_be_an_int(bad: object) -> None:
    with pytest.raises(TypeError, match="route id must be an int") as info:
        _route(id=bad)
    assert not isinstance(info.value, ValueError)  # not wrapped into ValidationError


def test_route_id_error_surfaces_from_model_validate() -> None:
    with pytest.raises(TypeError):
        Route.model_validate({"entries": [], "length_mi": 1.0, "id": "6260667"})


def test_route_id_none_is_supported() -> None:
    route = _route(id=None)
    assert route.id is None
    assert route.model_dump(mode="json")["id"] is None
    assert "Id:    None" in str(route)


def test_route_id_is_required() -> None:
    with pytest.raises(ValidationError):
        Route(entries=(), length_mi=1)  # type: ignore[call-arg]


def test_route_fields_are_keyword_only() -> None:
    with pytest.raises(TypeError):
        Route([], 10.0, 123)  # type: ignore[call-arg,arg-type]


def test_entry_str() -> None:
    entry = _entry(
        instruction="R",
        description="Foo St.",
        absolute_distance=1.25,
        note="watch the gravel",
        modifier="Q",
        for_distance=2.5,
        color="Gray",
    )
    assert str(entry) == "Entry[QR |  1.25 |  2.50 | Foo St. | watch the gravel | Gray]"


@pytest.mark.parametrize("for_distance", [None, 0.0])
def test_entry_str_prints_a_falsy_for_distance_blank(for_distance: float | None) -> None:
    # Legacy truthiness; harness test_entry_repr[for_distance_zero].
    assert str(_entry(for_distance=for_distance)) == "Entry[L |  1.00 |       | Foo |  | None]"


def test_entry_str_does_not_clip_wide_numbers() -> None:
    assert str(_entry(absolute_distance=1234.567)).startswith("Entry[L | 1234.57 | ")


def test_entry_repr_stays_the_pydantic_default() -> None:
    assert repr(_entry()).startswith("Entry(instruction='L'")


def test_route_str() -> None:
    route = _route(
        name="Test Route",
        elevation_gain_ft=1000.0,
        length_mi=1.0,
        id=456,
        entries=[_entry(instruction="", description="Start of route", absolute_distance=0)],
    )
    assert str(route) == (
        'Route:\n  Name:  "Test Route"  Id:    456  Climb: 1000.0 ft  Length: 1.0 mi\n'
        "    Entry[ |  0.00 |       | Start of route |  | None]\n"
    )


def test_empty_route_str() -> None:
    assert str(_route(entries=[])) == (
        'Route:\n  Name:  "None"  Id:    123  Climb: None ft  Length: 10.0 mi\n'
    )
