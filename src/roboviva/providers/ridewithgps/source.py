# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Recognising a RideWithGPS route in user text (02 section 4.3, the SSRF allow-list).

Only the route id leaves this module. The fetch URL is always rebuilt from the integer id, so
nothing the user typed (host, port, scheme, path, query) is ever requested. Host matching is
exact on the ASCII host name; a look-alike (IDN, a longer name, userinfo tricks) is never mine.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from roboviva.contract import SourceRef
from roboviva.errors import InvalidSource, safe_echo

__all__ = ["NAME", "RWGPS_HOSTS", "match_source", "route_ref"]

NAME = "ridewithgps"
RWGPS_HOSTS = frozenset({"ridewithgps.com", "www.ridewithgps.com"})

_BARE = re.compile(r"\s*([0-9]{1,12})\s*", re.ASCII)
_ROUTE_PATH = re.compile(r"/routes/([0-9]{1,12})/?", re.ASCII)
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://", re.ASCII)
_DEFAULT_PORTS = {"http": 80, "https": 443}

# Repeated here (not read from providers.hints) so a test can empty the hint table; a unit test
# asserts they are the hints' text.
_NUMBER_HINT = "a RideWithGPS route number"
_LINK_HINT = "a ridewithgps.com/routes/<id> link"


def route_ref(route_id: int) -> SourceRef:
    """The canonical reference of route ``route_id`` (which must be positive)."""
    return SourceRef(provider=NAME, key=str(route_id), display=f"RideWithGPS route {route_id}")


def _positive(digits: str) -> int:
    value = int(digits)
    if value <= 0:
        raise InvalidSource("route ids are positive integers")
    return value


def _invalid_link(source: str) -> InvalidSource:
    return InvalidSource(f"'{safe_echo(source, 64)}' is not {_LINK_HINT}")


def match_source(source: str) -> SourceRef | None:
    """The reference ``source`` names, ``None`` if it is not a RideWithGPS source.

    A bare positive integer, or a ``ridewithgps.com/routes/<id>`` link (``http``/``https`` or no
    scheme, optional ``www.``, trailing slash, query and fragment ignored). Anything else on a
    RideWithGPS host (userinfo, a port, another path, a non-positive id) is ``InvalidSource``;
    any other host is ``None``, so the registry reports the combined hint.
    """
    bare = _BARE.fullmatch(source)
    if bare is not None:
        return route_ref(_positive(bare.group(1)))

    text = source.strip()
    # A scheme-less link ("ridewithgps.com/routes/1") is read as https; a network-path reference
    # ("//host/...") and a link with any scheme are parsed as written.
    has_scheme = _SCHEME.match(text) is not None or text.startswith("//")
    candidate = text if has_scheme else f"https://{text}"
    try:
        parts = urlsplit(candidate)
        host = parts.hostname or ""
    except ValueError:  # e.g. an unbalanced IPv6 bracket: not a RideWithGPS link
        return None
    if not host.isascii() or host not in RWGPS_HOSTS:
        return None

    # From here the host is RideWithGPS's, so anything wrong is "mine, but invalid".
    if text.startswith("//") or parts.scheme.lower() not in _DEFAULT_PORTS:
        raise _invalid_link(source)
    if "@" in parts.netloc:
        raise _invalid_link(source)
    try:
        port = parts.port
    except ValueError:
        raise _invalid_link(source) from None
    if port is not None and port != _DEFAULT_PORTS[parts.scheme.lower()]:
        raise _invalid_link(source)
    path = _ROUTE_PATH.fullmatch(parts.path)
    if path is None:
        raise _invalid_link(source)
    return route_ref(_positive(path.group(1)))
