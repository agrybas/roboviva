# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``[start]``/``[end]`` tags: the loop-for-loop port of legacy ``AdjustStartAndEnd`` (02 5.2).

The parity cases live in the harness corpus; here a literal in-place transcription of the legacy
function (``_legacy``) is the oracle for generated routes, which is what catches the aliasing
traps (a stored entry that is also ``prev_entry``, a deleted slot that is also ``entries[-2]``).
"""

from dataclasses import dataclass
from itertools import pairwise

from hypothesis import given
from hypothesis import strategies as st

from roboviva.model import Entry, Route
from roboviva.pipeline.finalize import finalize_route
from roboviva.pipeline.start_end import apply_start_end_tags


@dataclass
class _Mutable:
    """The legacy ``cue.Entry``: one mutable object shared by every name and list slot."""

    instruction: str
    description: str
    absolute_distance: float
    for_distance: float | None
    note: str
    modifier: str
    color: str


def _legacy(entries: list[_Mutable]) -> None:
    """``cue_utils.AdjustStartAndEnd`` line for line (Python 2 semantics of this function).

    The one deliberate difference is the ``index != len(entries) - 1`` guard on the start branch
    (legacy raised ``IndexError``; KNOWN_DIVERGENCES.md).  It is the oracle only for routes with at
    most one usable ``[start]``: with more, legacy dropped a cue and the properties below apply.
    """
    for index, entry in enumerate(entries):
        if entry.instruction.lower() == "start" and index != len(entries) - 1:
            entry.absolute_distance = 0.0
            entry.for_distance = entries[1].absolute_distance
            entry.instruction = ""
            entries[0] = entry
            prev_entry = entries[index - 1]
            next_entry = entries[index + 1]
            prev_entry.for_distance = next_entry.absolute_distance - prev_entry.absolute_distance
            del entries[index]
        elif entry.instruction.lower() == "end" and index != len(entries) - 1:
            last_entry = entries[-1]
            penultimate_entry = entries[-2]
            penultimate_entry.for_distance = (
                last_entry.absolute_distance - penultimate_entry.absolute_distance
            )
            entry.absolute_distance = last_entry.absolute_distance
            entry.for_distance = None
            entry.instruction = ""
            entries[-1] = entry
            prev_entry = entries[index - 1]
            next_entry = entries[index + 1]
            prev_entry.for_distance = next_entry.absolute_distance - prev_entry.absolute_distance
            del entries[index]


def _entries(*rows: tuple[str, str, float, float | None]) -> tuple[Entry, ...]:
    return tuple(
        Entry(instruction=i, description=d, absolute_distance=a, for_distance=f)
        for i, d, a, f in rows
    )


def _route(tag_index: int | None = None, tag: str = "start") -> tuple[Entry, ...]:
    """The legacy test route (six rows), optionally with one row tagged."""
    rows = [
        ("R", "Start of route", 0.0, 1.0),
        ("R", "Entry 1", 1.0, 0.5),
        ("R", "Entry 2", 1.5, 2.5),
        ("R", "Entry 3", 4.0, 1.0),
        ("R", "Entry 4", 5.0, 3.0),
        ("R", "End of route", 8.0, None),
    ]
    if tag_index is not None:
        rows[tag_index] = (tag, "foo", rows[tag_index][2], rows[tag_index][3])
    return _entries(*rows)


def _gaps_are_consistent(entries: tuple[Entry, ...]) -> bool:
    return all(
        nxt.absolute_distance == cur.absolute_distance + (cur.for_distance or 0.0)
        for cur, nxt in pairwise(entries)
    )


def test_an_untagged_route_is_unchanged() -> None:
    entries = _route()
    assert apply_start_end_tags(entries) == entries


def test_no_entries_is_a_no_op() -> None:
    assert apply_start_end_tags(()) == ()


def test_the_input_is_not_modified() -> None:
    entries = _route(3)
    before = [e.model_dump() for e in entries]
    apply_start_end_tags(entries)
    assert [e.model_dump() for e in entries] == before


def test_a_start_tag_replaces_the_synthesized_start() -> None:
    result = apply_start_end_tags(_route(3))
    assert [e.description for e in result] == [
        "foo",
        "Entry 1",
        "Entry 2",
        "Entry 4",
        "End of route",
    ]
    assert (result[0].absolute_distance, result[0].instruction) == (0.0, "")
    assert result[0].for_distance == result[1].absolute_distance == 1.0
    assert _gaps_are_consistent(result)


def test_an_end_tag_replaces_the_synthesized_end() -> None:
    result = apply_start_end_tags(_route(3, "end"))
    assert [e.description for e in result] == [
        "Start of route",
        "Entry 1",
        "Entry 2",
        "Entry 4",
        "foo",
    ]
    assert (result[-1].absolute_distance, result[-1].for_distance) == (8.0, None)
    assert result[-1].instruction == ""
    assert _gaps_are_consistent(result)


def test_tags_ignore_letter_case() -> None:
    assert apply_start_end_tags(_route(3, "START"))[0].description == "foo"
    assert apply_start_end_tags(_route(3, "End"))[-1].description == "foo"


def test_an_end_tag_on_the_last_entry_is_ignored_and_the_tag_text_survives() -> None:
    result = apply_start_end_tags(_route(5, "end"))
    assert result == _route(5, "end")
    assert result[-1].instruction == "end"


def test_a_start_tag_on_the_last_entry_is_ignored_and_the_tag_text_survives() -> None:
    entries = _route(5)
    assert apply_start_end_tags(entries) == entries
    assert entries[-1].instruction == "start"


def test_a_start_tag_on_a_single_entry_route_is_ignored() -> None:
    entries = _entries(("start", "only", 0.0, None))
    assert apply_start_end_tags(entries) == entries


def test_a_start_tag_on_the_last_entry_does_not_stop_an_earlier_start_tag() -> None:
    rows = list(_route(3))
    rows[5] = rows[5].model_copy(update={"instruction": "start"})
    result = apply_start_end_tags(rows)
    assert result[0].description == "foo"
    assert result[-1].instruction == "start"


def _two_starts() -> tuple[Entry, ...]:
    rows = list(_route())
    rows[1] = rows[1].model_copy(update={"instruction": "start", "description": "First start"})
    rows[3] = rows[3].model_copy(update={"instruction": "START", "description": "Second start"})
    return tuple(rows)


def test_with_two_start_tags_the_later_wins_and_the_earlier_stays_as_a_row() -> None:
    result = apply_start_end_tags(_two_starts())
    assert [e.description for e in result] == [
        "Second start",
        "First start",
        "Entry 2",
        "Entry 4",
        "End of route",
    ]
    assert (result[0].absolute_distance, result[0].instruction) == (0.0, "")
    assert (result[1].absolute_distance, result[1].instruction) == (1.0, "")
    assert _gaps_are_consistent(result)


def test_with_three_start_tags_only_the_last_is_promoted() -> None:
    rows = list(_two_starts())
    rows[2] = rows[2].model_copy(update={"instruction": "start"})
    result = apply_start_end_tags(rows)
    assert len(result) == 5
    assert result[0].description == "Second start"
    assert [e.instruction for e in result if e.description in ("First start", "Entry 2")] == [
        "",
        "",
    ]


def test_a_start_tag_on_the_last_entry_does_not_demote_the_earlier_tag() -> None:
    rows = list(_two_starts())
    rows[5] = rows[5].model_copy(update={"instruction": "start"})
    result = apply_start_end_tags(rows)
    assert result[0].description == "Second start"
    assert result[-1].instruction == "start"


def test_a_start_tag_on_the_first_entry_gives_the_last_entry_a_negative_for_distance() -> None:
    result = apply_start_end_tags(_route(0))
    assert result[-1].for_distance == -7.0


def test_both_tags_are_applied() -> None:
    rows = list(_route())
    rows[1] = rows[1].model_copy(update={"instruction": "start"})
    rows[3] = rows[3].model_copy(update={"instruction": "end"})
    result = apply_start_end_tags(rows)
    assert result[0].description == "Entry 1"
    assert result[-1].description == "Entry 3"


def test_finalize_route_keeps_the_header_and_replaces_the_entries() -> None:
    route = Route(
        entries=_route(3), length_mi=8.0, id=12345, name="Test Route", elevation_gain_ft=3.0
    )
    result = finalize_route(route)
    assert result.entries == apply_start_end_tags(route.entries)
    assert (result.id, result.name, result.length_mi, result.elevation_gain_ft) == (
        12345,
        "Test Route",
        8.0,
        3.0,
    )


_Row = tuple[str, float, float | None, str, str, str]
_ALL_TAGS = ["R", "L", "", "Uturn", "start", "START", "end", "End", "[x]"]
_NO_END_TAGS = ["R", "L", "", "Uturn", "start", "START", "[x]"]


def _rows(tags: list[str]) -> st.SearchStrategy[list[_Row]]:
    return st.lists(
        st.tuples(
            st.sampled_from(tags),
            st.floats(0, 100),
            st.one_of(st.none(), st.floats(0, 10)),
            st.sampled_from(["", "n"]),
            st.sampled_from(["", "B", "Q"]),
            st.sampled_from(["None", "Gray", "Yellow"]),
        ),
        max_size=8,
    )


def _entries_of(rows: list[_Row]) -> list[Entry]:
    return [
        Entry.model_validate(
            {
                "instruction": i,
                "description": f"e{n}",
                "absolute_distance": a,
                "for_distance": f,
                "note": note,
                "modifier": m,
                "color": c,
            }
        )
        for n, (i, a, f, note, m, c) in enumerate(rows)
    ]


def _usable_start_count(rows: list[_Row]) -> int:
    return sum(1 for row in rows[:-1] if row[0].lower() == "start")


@given(_rows(_ALL_TAGS).filter(lambda rows: _usable_start_count(rows) <= 1))
def test_the_port_matches_the_legacy_function_with_at_most_one_usable_start(
    rows: list[_Row],
) -> None:
    mutable = [
        _Mutable(i, f"e{n}", a, f, note, m, c) for n, (i, a, f, note, m, c) in enumerate(rows)
    ]
    _legacy(mutable)
    result = apply_start_end_tags(_entries_of(rows))
    assert [e.model_dump(mode="json") for e in result] == [
        {
            "instruction": m.instruction,
            "description": m.description,
            "absolute_distance": m.absolute_distance,
            "for_distance": m.for_distance,
            "note": m.note,
            "modifier": m.modifier,
            "color": m.color,
        }
        for m in mutable
    ]


@given(_rows(_NO_END_TAGS).filter(lambda rows: _usable_start_count(rows) >= 2))
def test_with_several_starts_exactly_one_is_promoted_and_no_cue_is_lost(
    rows: list[_Row],
) -> None:
    """The declared outcome, without a second implementation of the algorithm.

    No ``[end]`` tags, so nothing but the one promotion moves: the winner is the last usable tag
    and heads the route with a blank Go column and distance 0; the replaced slot 0 is the only row
    that goes; every other row keeps its text and its place; no usable tag text survives.
    """
    entries = _entries_of(rows)
    result = apply_start_end_tags(entries)
    winner = max(i for i, row in enumerate(rows[:-1]) if row[0].lower() == "start")
    assert len(result) == len(entries) - 1
    assert (result[0].description, result[0].instruction) == (f"e{winner}", "")
    assert result[0].absolute_distance == 0.0
    others = [e.description for e in entries[1:] if e.description != f"e{winner}"]
    assert [e.description for e in result[1:]] == others
    assert all(e.instruction.lower() != "start" for e in result[:-1])
    assert result[-1].instruction == entries[-1].instruction
    for before, after in zip(
        (e for e in entries[1:] if e.description != f"e{winner}"), result[1:], strict=True
    ):
        assert (after.note, after.modifier, after.color) == (
            before.note,
            before.modifier,
            before.color,
        )
        assert after.absolute_distance == before.absolute_distance


def _tagged(*tags: str) -> tuple[Entry, ...]:
    """Rows named by their position, with the given instruction ("" = a plain row)."""
    return _entries(
        *(
            (tag or "R", f"{n}", float(n), 1.0 if n < len(tags) - 1 else None)
            for n, tag in enumerate(tags)
        )
    )


def test_an_applied_end_before_the_later_start_makes_the_earlier_start_win() -> None:
    # S0, A, T1[start], E[end], T2[start], B, End: the end move shifts the loop past T2, so T2
    # cannot be promoted (legacy skip); T1 is, T2 is demoted to a plain row, E stays unapplied.
    result = apply_start_end_tags(_tagged("R", "R", "start", "end", "start", "R", "R"))
    assert [e.description for e in result] == ["2", "1", "3", "4", "5", "6"]
    assert (result[0].instruction, result[0].absolute_distance) == ("", 0.0)
    assert [e.instruction for e in result[1:]] == ["R", "end", "", "R", "R"]
    assert len(result) == 7 - 1


def test_adjacent_start_tags_promote_the_later_one_and_keep_the_earlier_row() -> None:
    result = apply_start_end_tags(_tagged("R", "R", "start", "start", "R", "R"))
    assert [e.description for e in result] == ["3", "1", "2", "4", "5"]
    assert [e.instruction for e in result[:3]] == ["", "R", ""]


def test_an_end_directly_before_a_single_start_is_the_legacy_skip() -> None:
    entries = _tagged("R", "R", "end", "start", "R", "R")
    result = apply_start_end_tags(entries)
    assert [e.description for e in result] == ["0", "1", "3", "4", "2"]
    assert result[2].instruction == "start"  # skipped by the loop, as in legacy
    assert result[-1].instruction == ""


def test_a_second_pass_is_not_a_no_op_so_callers_apply_it_once() -> None:
    once = apply_start_end_tags(_tagged("R", "end", "start", "R", "R"))
    twice = apply_start_end_tags(once)
    assert once != twice
