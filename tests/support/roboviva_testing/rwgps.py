# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Shared RideWithGPS test data: the source table (06 section 6.2) and a payload builder."""

from __future__ import annotations

import json
from typing import Any

__all__ = ["FOREIGN", "INVALID", "VALID", "payload"]

FULLWIDTH = "".join(chr(ord(c) + 0xFEE0) for c in "ridewithgps")

# (source text, canonical key)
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


def payload(
    points: list[dict[str, Any]] | None = None,
    *,
    name: str | None = "R",
    distance: float = 1609.344,
    ele_gain: float = 100.0,
) -> bytes:
    """A ``route.json`` body of the wrapped (API version 2) shape."""
    if points is None:
        points = [{"t": "Right", "n": "Turn right onto Foo", "d": 100.0}]
    route: dict[str, Any] = {
        "name": name,
        "course_points": points,
        "metrics": {"distance": distance, "ele_gain": ele_gain},
    }
    return json.dumps({"route": route, "type": "route"}).encode("utf-8")
