# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Shared by every tier below ``tests/``: the network guard and the Hypothesis profiles."""

from __future__ import annotations

import ipaddress
import os
import socket
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

settings.register_profile("ci", derandomize=True, deadline=None, max_examples=100, print_blob=True)
settings.register_profile("nightly", deadline=None, max_examples=500)
settings.register_profile("dev", suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))

_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex


def _is_local(address: Any) -> bool:
    """Loopback hosts and AF_UNIX paths are allowed; everything else is the outside world."""
    if isinstance(address, str | bytes):  # an AF_UNIX path
        return True
    host = str(address[0])
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _guarded(real: Any) -> Any:
    def connect(self: socket.socket, address: Any) -> Any:
        if not _is_local(address):
            raise AssertionError("network access in a test")
        return real(self, address)

    return connect


@pytest.fixture(autouse=True)
def _network_guard(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any connect to a non-loopback address unless the test is ``allow_network``."""
    if request.node.get_closest_marker("allow_network") is None:
        monkeypatch.setattr(socket.socket, "connect", _guarded(_connect))
        monkeypatch.setattr(socket.socket, "connect_ex", _guarded(_connect_ex))
