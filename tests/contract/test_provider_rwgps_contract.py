# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The RideWithGPS provider against the provider contract."""

from collections.abc import Sequence

from roboviva_testing.contracts import ProviderContract
from roboviva_testing.rwgps import payload
from roboviva_testing.scripted_http import ScriptedHttpClient

from roboviva.providers.base import FetchContext, Provider
from roboviva.providers.ridewithgps import RideWithGpsProvider
from roboviva.settings import Settings


class TestRideWithGpsProvider(ProviderContract):
    valid_source = "54079314"
    invalid_sources: Sequence[str] = ("0", "https://ridewithgps.com/routes/abc")

    def make_provider(self) -> Provider:
        self.http = ScriptedHttpClient(
            [
                {"status": 200, "headers": {"ETag": 'W/"v1"'}, "body": payload()},
                {"raise": "http", "status": 304},
            ]
        )
        return RideWithGpsProvider()

    def make_ctx(self) -> FetchContext:
        return FetchContext(
            http=self.http, settings=Settings.from_env({}), emit=lambda _event: None
        )
