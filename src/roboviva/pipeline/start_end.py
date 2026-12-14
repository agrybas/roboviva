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


def _usable_starts(work: Sequence[Entry]) -> list[int]:
    """Indexes of the ``[start]`` tags the loop may act on (not the last entry)."""
    return [i for i, entry in enumerate(work[:-1]) if entry.instruction.lower() == "start"]


def _run(work: list[Entry]) -> tuple[list[Entry], bool]:
    """The legacy loop over ``work`` (modified); True when a ``[start]`` was promoted."""
    promoted = False
    index = 0
    while index < len(work):  # legacy enumerate() over the live list: it sees the deletions
        tag = work[index].instruction.lower()
        if tag == "start" and index != len(work) - 1:  # guarded like "end" (legacy: IndexError)
            promoted = True
            _set(work, index, absolute_distance=0.0)
            _set(work, index, for_distance=work[1].absolute_distance)
            _set(work, index, instruction=Instruction.NONE.value)
            work[0] = work[index]
            next_distance = work[index + 1].absolute_distance
            _set(work, index - 1, for_distance=next_distance - work[index - 1].absolute_distance)
            del work[index]
        elif tag == "end" and index != len(work) - 1:
            last_distance = work[-1].absolute_distance
            _set(work, -2, for_distance=last_distance - work[-2].absolute_distance)
            _set(work, index, absolute_distance=last_distance)
            _set(work, index, for_distance=None)
            _set(work, index, instruction=Instruction.NONE.value)
            work[-1] = work[index]
            next_distance = work[index + 1].absolute_distance
            _set(work, index - 1, for_distance=next_distance - work[index - 1].absolute_distance)
            del work[index]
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

    With several ``[start]`` tags exactly one is promoted and the others stay as ordinary rows
    with a blank Go column (legacy silently dropped a cue; accepted divergence).  The winner is
    the latest tag that the loop actually reaches: an applied ``[end]`` before a tag makes the
    loop skip it, as in legacy, and then the next earlier tag wins instead.  Apply this exactly
    once per fetched route; a second pass would promote a tag the first one skipped.
    """
    usable = _usable_starts(entries)
    first: tuple[list[Entry], bool] | None = None
    for winner in reversed(usable):
        work = list(entries)
        for index in usable:
            if index != winner:
                _set(work, index, instruction=Instruction.NONE.value)
        result, promoted = _run(work)
        if promoted:
            return tuple(result)
        first = first or (result, promoted)
    return tuple(first[0] if first else _run(list(entries))[0])
