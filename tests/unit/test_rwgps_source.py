# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Source matching: the SSRF table of 06 section 6.2 and the registry message (D44)."""

import pytest

from roboviva.errors import InvalidSource
from roboviva.providers import hints
from roboviva.providers.ridewithgps import source
from roboviva.providers.ridewithgps.source import RWGPS_HOSTS, match_source

FULLWIDTH = "".join(chr(ord(c) + 0xFEE0) for c in "ridewithgps")

VALID = [
    ("54079314", "54079314"),
    ("  54079314\n", "54079314"),
    ("https://ridewithgps.com/routes/54079314", "54079314"),
    ("http://ridewithgps.com/routes/1", "1"),
    ("ridewithgps.com/routes/1", "1"),
    ("https://www.ridewithgps.com/routes/1/", "1"),
    ("https://www.ridewithgps.com/routes/1/?utm=x&u=http://evil.test#frag", "1"),
    ("HTTPS://RideWithGPS.COM/routes/7", "7"),
    ("https://ridewithgps.com:443/routes/7", "7"),
    ("http://ridewithgps.com:80/routes/7", "7"),
    ("ridewithgps.com/routes/7?u=http://evil.test", "7"),
    ("https://ridewithgps.com/routes/007", "7"),
    ("999999999999", "999999999999"),
]

# "mine, but invalid": a RideWithGPS host or a digits-only string that is not a route id
INVALID = [
    "0",
    "000",
    "https://user:pw@ridewithgps.com/routes/1",
    "https://ridewithgps.com:8443/routes/1",
    "http://ridewithgps.com:443/routes/1",
    "https://ridewithgps.com:abc/routes/1",
    "https://ridewithgps.com/routes/abc",
    "https://ridewithgps.com/routes/0",
    "https://ridewithgps.com/routes/1234567890123",
    "https://ridewithgps.com/users/1",
    "https://ridewithgps.com/routes/1/extra",
    "https://ridewithgps.com/routes/1.json",
    "https://ridewithgps.com/",
    "ridewithgps.com",
    "//ridewithgps.com/routes/1",
    "ftp://ridewithgps.com/routes/1",
    "mailto:x@ridewithgps.com",  # read as userinfo on a RideWithGPS host
    "javascript://ridewithgps.com/routes/1",
]

# "not mine": the registry answers with the combined hint
FOREIGN = [
    "-5",
    "1e5",
    "1234567890123",  # 13 digits
    "abc",
    "ridewithgps.com.evil.com/routes/1",
    "evil.com/routes/1",
    "https://evil.com/routes/1",
    "https://evil.com/ridewithgps.com/routes/1",
    "https://ridewithgps.com.evil.com/routes/1",
    "https://evilridewithgps.com/routes/1",
    "https://sub.ridewithgps.com/routes/1",
    "file:///etc/passwd",
    "http://127.0.0.1/routes/1",
    "http://[::1]/routes/1",
    "https://[::1/routes/1",
    "https://ridewithgps.com@evil.test/routes/1",  # the host is evil.test, not ridewithgps.com
    "https://xn--ridewithgps-x.com/routes/1",  # punycode look-alike
    "https://r\u0456dewithgps.com/routes/1",  # a Cyrillic i
    f"https://{FULLWIDTH}.com/routes/1",  # full-width look-alike
    "\u0663\u0664\u0665",  # Arabic-Indic digits are not digits here
]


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
