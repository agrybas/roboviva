# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Source matching: the SSRF table of 06 section 6.2 and the registry message (D44)."""

import pytest
from roboviva_testing.rwgps import FOREIGN, INVALID, VALID

from roboviva.errors import InvalidSource
from roboviva.providers import hints
from roboviva.providers.ridewithgps import source
from roboviva.providers.ridewithgps.source import RWGPS_HOSTS, match_source


@pytest.mark.parametrize(("text", "key"), VALID)
def test_valid_sources_yield_the_canonical_reference(text: str, key: str) -> None:
    ref = match_source(text)
    assert ref is not None
    assert (ref.provider, ref.key, ref.display) == (
        "ridewithgps",
        key,
        f"RideWithGPS route {key}",
    )


@pytest.mark.parametrize("text", INVALID)
def test_a_source_that_looks_like_mine_but_is_invalid_raises(text: str) -> None:
    with pytest.raises(InvalidSource):
        match_source(text)


@pytest.mark.parametrize("text", FOREIGN)
def test_a_foreign_source_is_not_claimed(text: str) -> None:
    assert match_source(text) is None


def test_the_provider_phrases_match_the_static_hints() -> None:
    number, link = hints.BUILTIN["ridewithgps"][1]
    assert (number, link) == (source._NUMBER_HINT, source._LINK_HINT)


def test_a_non_positive_bare_id_has_its_own_message() -> None:
    with pytest.raises(InvalidSource, match="route ids are positive integers"):
        match_source("0")


def test_the_message_never_echoes_unprintable_or_long_text() -> None:
    with pytest.raises(InvalidSource) as info:
        match_source("https://ridewithgps.com/routes/" + "a" * 500)
    assert len(info.value.message) < 140
    assert "\n" not in info.value.message


def test_the_allow_list_is_exactly_the_two_hosts() -> None:
    assert frozenset({"ridewithgps.com", "www.ridewithgps.com"}) == RWGPS_HOSTS


@pytest.mark.parametrize(("text", "key"), VALID)
def test_no_part_of_the_users_url_survives_in_the_reference(text: str, key: str) -> None:
    ref = match_source(text)
    assert ref is not None
    assert ref.key.isdigit()
    assert "/" not in ref.key + ref.display
    assert "evil" not in ref.model_dump_json()
