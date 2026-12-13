# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The fake providers against the provider contract."""

from collections.abc import Sequence

from roboviva_testing.contracts import ProviderContract
from roboviva_testing.fakes import FakeProvider, LocalFakeProvider

from roboviva.providers.base import Provider


class TestFakeProvider(ProviderContract):
    valid_source = "fake:54079314"
    invalid_sources: Sequence[str] = ("fake:abc", "fake:")

    def make_provider(self) -> Provider:
        return FakeProvider()


class TestLocalFakeProvider(ProviderContract):
    valid_source = "local:7"
    invalid_sources: Sequence[str] = ("local:x",)

    def make_provider(self) -> Provider:
        return LocalFakeProvider()
