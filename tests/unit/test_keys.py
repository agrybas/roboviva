# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""validate_key: the traversal table every store relies on."""

import pytest

from roboviva.stores.keys import artifact_key, validate_key


@pytest.mark.parametrize(
    "key",
    ["ridewithgps/54079314.pdf", "fake/1.fake-a4.pdf", "a", "a/b/c.txt", "0/1", "a_b/c-d.e"],
)
def test_valid_keys(key: str) -> None:
    assert validate_key(key) == key


@pytest.mark.parametrize(
    "key",
    [
        "",
        "../x",
        "a/../b",
        "a/..",
        "..",
        "a..b/c",
        "/abs",
        "a/",
        "a//b",
        ".hidden",
        "a/.hidden",
        "a\\b",
        "a\x00b",
        "a\nb",
        "C:/x",
        "C:\\x",
        "A/B",
        "a b",
        "a/b\n",
        "é/x",
    ],
)
def test_invalid_keys(key: str) -> None:
    with pytest.raises(ValueError, match="invalid artifact key"):
        validate_key(key)


def test_artifact_key_validates_its_result() -> None:
    with pytest.raises(ValueError, match="invalid artifact key"):
        artifact_key("fake", "../x", "pdf")
    with pytest.raises(ValueError, match="invalid artifact key"):
        artifact_key("Fake", "1", "pdf")


def test_a_dot_in_the_key_or_extension_cannot_make_two_keys_collide() -> None:
    with pytest.raises(ValueError, match="invalid artifact key"):
        artifact_key("p", "1.fake-a4", "pdf")
    with pytest.raises(ValueError, match="invalid artifact key"):
        artifact_key("p", "1", "tar.gz")
