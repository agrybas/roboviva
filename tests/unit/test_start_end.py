# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``[start]``/``[end]`` tags: the loop-for-loop port of legacy ``AdjustStartAndEnd`` (02 5.2).

The parity cases live in the harness corpus; here a literal in-place transcription of the legacy
function (``_legacy``) is the oracle for generated routes, which is what catches the aliasing
traps (a stored entry that is also ``prev_entry``, a deleted slot that is also ``entries[-2]``).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise, product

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


def _legacy(entries: list[_Mutable]) -> list[str]:
    """``cue_utils.AdjustStartAndEnd`` line for line (Python 2 semantics of this function).

    The one deliberate difference is the ``index != len(entries) - 1`` guard on the start branch
    (legacy raised ``IndexError``; KNOWN_DIVERGENCES.md).  It is the oracle for every route in which
    it promotes at most one ``[start]``; with more, legacy dropped a cue and the pre-pass rule
    applies (``_spec``).  Returns the descriptions of the promoted tags.
    """
    promoted: list[str] = []  # the descriptions of the tags it acted on (for the pre-pass rule)
    for index, entry in enumerate(entries):
        if entry.instruction.lower() == "start" and index != len(entries) - 1:
            promoted.append(entry.description)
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
    return promoted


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


def _tagged(*tags: str) -> tuple[Entry, ...]:
    """Rows named by their position, with the given instruction ("" = a plain row)."""
    return _entries(
        *(
            (tag or "R", f"{n}", float(n), 1.0 if n < len(tags) - 1 else None)
            for n, tag in enumerate(tags)
        )
    )


def _mutables(entries: tuple[Entry, ...]) -> list[_Mutable]:
    return [
        _Mutable(
            e.instruction,
            e.description,
            e.absolute_distance,
            e.for_distance,
            e.note,
            e.modifier.value,
            e.color.value,
        )
        for e in entries
    ]


def _dumps(mutable: list[_Mutable]) -> list[dict[str, object]]:
    return [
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


def _spec(entries: tuple[Entry, ...]) -> list[dict[str, object]]:
    """The documented rule on the legacy transcription.

    Run it; with two or more promoted tags try each from the last one back: clear every other
    ``[start]``, run it again and keep that run if it promotes only the winner; else the first run.
    """
    plain = _mutables(entries)
    promoted = _legacy(plain)
    if len(promoted) < 2:
        return _dumps(plain)
    for winner in reversed(promoted):
        cleared = _mutables(entries)
        for m in cleared[:-1]:
            if m.description != winner and m.instruction.lower() == "start":
                m.instruction = ""
        if _legacy(cleared) == [winner]:
            return _dumps(cleared)
    return _dumps(plain)


def _orderings() -> Iterator[tuple[str, ...]]:
    """Every ordering of "", start and end over 0-6 interior cues between two plain rows."""
    for size in range(7):
        for interior in product(("", "start", "end"), repeat=size):
            yield ("", *interior, "")


def test_every_small_ordering_of_start_and_end_follows_the_documented_rule() -> None:
    multi = 0
    for tags in _orderings():
        entries = _tagged(*tags)
        result = [e.model_dump(mode="json") for e in apply_start_end_tags(entries)]
        assert result == _spec(entries), tags
        multi += len(_legacy(_mutables(entries))) > 1
    assert multi > 100  # the enumeration reaches the multi-start branch often


def test_at_most_one_promoted_start_is_exactly_legacy() -> None:
    for tags in _orderings():
        entries = _tagged(*tags)
        plain = _mutables(entries)
        if len(_legacy(plain)) <= 1:
            result = [e.model_dump(mode="json") for e in apply_start_end_tags(entries)]
            assert result == _dumps(plain), tags


def test_no_start_tagged_cue_is_lost_that_legacy_kept() -> None:
    for tags in _orderings():
        entries = _tagged(*tags)
        starts = {e.description for e in entries[1:-1] if e.instruction.lower() == "start"}
        plain = _mutables(entries)
        _legacy(plain)
        legacy_lost = starts - {m.description for m in plain}
        lost = starts - {e.description for e in apply_start_end_tags(entries)}
        assert lost <= legacy_lost, tags


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["R", "L", "", "Uturn", "start", "START", "end", "End", "[x]"]),
            st.floats(0, 100),
            st.one_of(st.none(), st.floats(0, 10)),
            st.sampled_from(["", "n"]),
            st.sampled_from(["", "B", "Q"]),
            st.sampled_from(["None", "Gray", "Yellow"]),
        ),
        max_size=8,
    )
)
def test_generated_routes_follow_the_documented_rule(
    rows: list[tuple[str, float, float | None, str, str, str]],
) -> None:
    entries = tuple(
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
    )
    result = [e.model_dump(mode="json") for e in apply_start_end_tags(entries)]
    assert result == _spec(entries)


def test_a_later_start_the_loop_would_skip_after_clearing_falls_back_to_the_earlier_one() -> None:
    # S0, A, T1[start], E[end], T2[start], B, End: legacy promotes T1 then T2 (E is skipped) and
    # loses T1.  With T1 cleared the loop applies E and skips T2, so T2 cannot win; T1 wins with
    # T2 cleared, nothing is lost and E stays unapplied.
    result = apply_start_end_tags(_tagged("", "", "start", "end", "start", "", ""))
    assert [e.description for e in result] == ["2", "1", "3", "4", "5", "6"]
    assert [e.instruction for e in result] == ["", "R", "end", "", "R", "R"]


def test_adjacent_start_tags_are_legacy_the_earlier_wins() -> None:
    result = apply_start_end_tags(_tagged("", "", "start", "start", "", ""))
    assert [e.description for e in result] == ["2", "1", "3", "4", "5"]
    assert result[2].instruction == "start"


def test_two_separated_starts_keep_the_earlier_one_as_a_row() -> None:
    result = apply_start_end_tags(_tagged("", "", "start", "", "start", "", ""))
    assert [e.description for e in result] == ["4", "1", "2", "3", "5", "6"]
    assert [e.instruction for e in result[:3]] == ["", "R", ""]
    assert (result[0].absolute_distance, result[2].absolute_distance) == (0.0, 2.0)


def test_tags_that_the_loop_skips_are_not_cleared() -> None:
    # S0, end, start, end, start, End: each start directly follows an applied end, so nothing is
    # promoted and the result is plain legacy, both tags still printed.
    entries = _tagged("", "end", "start", "end", "start", "")
    result = apply_start_end_tags(entries)
    plain = _mutables(entries)
    assert _legacy(plain) == []
    assert [e.model_dump(mode="json") for e in result] == _dumps(plain)
    assert [e.instruction for e in result].count("start") == 2


def test_a_second_pass_is_not_a_no_op_so_callers_apply_it_once() -> None:
    once = apply_start_end_tags(_tagged("R", "end", "start", "R", "R"))
    twice = apply_start_end_tags(once)
    assert once != twice
