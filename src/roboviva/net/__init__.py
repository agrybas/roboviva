# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Network access: the default HTTP client and the one test seam (02 section 3.1)."""

import importlib

from roboviva.errors import ConfigurationError
from roboviva.ports import HttpClient
from roboviva.settings import Settings

__all__ = ["default_http_client"]


def default_http_client(settings: Settings) -> HttpClient:
    """The HTTP client the core uses unless one is injected.

    ``Services.from_env`` calls this by attribute at call time, never through a
    ``from ... import`` binding, so a subprocess ``sitecustomize`` shim can replace this one
    attribute. It is the sole test seam. The urllib client is imported here, not at module
    level, so ``roboviva.net`` stays cheap to import.

    TODO(M4): ``net/urllib_client.py`` lands with the RideWithGPS fetch; until then this raises
    ``ConfigurationError``.
    """
    try:
        module = importlib.import_module("roboviva.net.urllib_client")
        client: HttpClient = module.UrllibHttpClient(settings)
    except ImportError as exc:
        raise ConfigurationError(
            "the default HTTP client could not be loaded", detail=str(exc)
        ) from exc
    return client
