# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``[start]`` and ``[end]`` tags: a tagged cue replaces the synthesized first or last row.

A port of legacy ``cue_utils.AdjustStartAndEnd`` (02 section 5.2).  A rider who tags a cue
``[start]`` or ``[end]`` in RideWithGPS gets that cue as the first or last row of the sheet in place
of the generated "Start of route" or "End of route".

Legacy mutated its entries in place and deleted from the list it was iterating over, so
everything beyond the single-tag case is emergent behaviour.  The port keeps the same loop on a
working list and expresses each field assignment as a replacement of the list slot.  Legacy
shared one object between several list slots and local names (``route.entries[0] = entry``, a
``prev_entry`` that may be ``entry``), so every read goes back to the list after a store instead of
holding a stale reference.
"""

from collections.abc import Sequence
from typing import Any

from roboviva.model import Entry, Instruction

__all__ = ["apply_start_end_tags"]


def _set(work: list[Entry], index: int, **changes: Any) -> None:  # noqa: ANN401 - Entry fields
    """Replace ``work[index]`` (negative indexes allowed) by a copy with ``changes`` applied."""
    work[index] = work[index].model_copy(update=changes)


def _run(work: list[Entry]) -> tuple[list[Entry], list[int]]:
    """The legacy loop over ``work`` (modified); also the input index of each promoted tag."""
    origin = list(range(len(work)))  # which input entry sits in each slot
    promoted: list[int] = []
    index = 0
    while index < len(work):  # legacy enumerate() over the live list: it sees the deletions
        tag = work[index].instruction.lower()
        if tag == "start" and index != len(work) - 1:  # guarded like "end" (legacy: IndexError)
            promoted.append(origin[index])
            _set(work, index, absolute_distance=0.0)
            _set(work, index, for_distance=work[1].absolute_distance)
            _set(work, index, instruction=Instruction.NONE.value)
            work[0] = work[index]
            origin[0] = origin[index]
            next_distance = work[index + 1].absolute_distance
            _set(work, index - 1, for_distance=next_distance - work[index - 1].absolute_distance)
            del work[index]
            del origin[index]
        elif tag == "end" and index != len(work) - 1:
            last_distance = work[-1].absolute_distance
            _set(work, -2, for_distance=last_distance - work[-2].absolute_distance)
            _set(work, index, absolute_distance=last_distance)
            _set(work, index, for_distance=None)
            _set(work, index, instruction=Instruction.NONE.value)
            work[-1] = work[index]
            origin[-1] = origin[index]
            next_distance = work[index + 1].absolute_distance
            _set(work, index - 1, for_distance=next_distance - work[index - 1].absolute_distance)
            del work[index]
            del origin[index]
        index += 1
    return work, promoted


def apply_start_end_tags(entries: Sequence[Entry]) -> tuple[Entry, ...]:
    """Return ``entries`` with ``[start]``/``[end]`` tagged cues moved onto the route's ends.

    A tag is an entry whose ``instruction`` is ``start`` or ``end`` in any letter case (the
    RideWithGPS provider leaves a custom ``[tag]`` there).  Legacy behaviour is kept, including
    the cases that look accidental: the loop sees the list it is shortening (so the entry after a
    deletion is skipped), a ``[start]`` on the first entry gives the last entry a negative
    ``for_distance``, and an ``[end]`` on the last entry is left alone (its tag text stays in
    ``instruction``).  A ``[start]`` on the last entry is left alone in the same way (legacy raised
    ``IndexError``: accepted divergence, see harness/KNOWN_DIVERGENCES.md).

    Two ``[start]`` tags used to delete a cue (accepted divergence).  A pre-pass runs the legacy
    loop once and notes which ``[start]`` tags it promotes.  If it promotes at most one, that run
    is the result, identical to legacy.  If it promotes several, the last of them is the winner:
    every other ``[start]`` tag is cleared (the entry stays as an ordinary row with a blank Go
    column) and the legacy loop runs again.  Should the winner not be promoted in that second run
    (clearing the others moved the loop's skips), the next earlier promoted tag is tried, and if
    none works the first run is the result.

    Apply this exactly once per fetched route; a second pass would promote a tag the first one
    skipped.
    """
    plain, promoted = _run(list(entries))
    for winner in reversed(promoted) if len(promoted) > 1 else ():
        work = list(entries)
        for index, entry in enumerate(work[:-1]):
            if index != winner and entry.instruction.lower() == "start":
                _set(work, index, instruction=Instruction.NONE.value)
        result, promoted_again = _run(work)
        if promoted_again == [winner]:
            return tuple(result)
    return tuple(plain)
