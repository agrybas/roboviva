# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The operations of the rewrite, JSON in and JSON out (06-testing-and-parity.md section 2.3).

Loaded by NewBackend in sut.py.  The rewrite is the *installed* package: the harness venv
holds pytest, pypdf and the built wheel, never src/ on sys.path.  Operations are added by
the milestone that implements what they call; until then NewBackend raises
NotImplementedError for a missing method, which is the intended failure.
"""

from __future__ import annotations

import contextlib
import functools
import ipaddress
import socket
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

try:
    import roboviva
    from roboviva.api import fetch_route
    from roboviva.errors import (
        RobovivaError,
        RouteNotFound,
        UpstreamInvalidResponse,
        UpstreamUnreachable,
    )
    from roboviva.model import Color, Entry, Instruction, Modifier, Route
    from roboviva.pipeline.colors import color_from_instruction
    from roboviva.pipeline.start_end import apply_start_end_tags
    from roboviva.providers.base import Fetched
    from roboviva.providers.ridewithgps import rules
    from roboviva.renderers.pdf import PdfRenderer
    from roboviva.services import Services
    from roboviva.settings import Settings
    from roboviva.sheet import markup
    from roboviva.sheet.builder import build_sheet
    from roboviva.sheet.rows import build_row
    from roboviva.templates.classic import CLASSIC
except ImportError as exc:  # pragma: no cover - environment error
    raise ImportError(
        "the rewrite is not installed in this environment. Build it and install the wheel: "
        "uv build && uv pip install dist/roboviva-*.whl (see harness/README.md)"
    ) from exc

# The test doubles are never in the wheel (06 section 5); they sit next to the harness in the repo.
_SUPPORT = Path(__file__).resolve().parents[2] / "tests" / "support"
if str(_SUPPORT) not in sys.path:
    sys.path.insert(0, str(_SUPPORT))
from roboviva_testing.scripted_http import ScriptedHttpClient  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

_Address = tuple[object, ...] | str | bytes
_REMOVED = "removed: see KNOWN_DIVERGENCES.md"
_UNSET = "__unset__"  # the harness's "do not pass api_key" sentinel


def _is_loopback(address: object) -> bool:
    """True for loopback hosts and AF_UNIX paths: the only places a test may connect."""
    if not isinstance(address, tuple):  # an AF_UNIX path
        return True
    host = str(address[0]).split("%")[0]
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


@contextlib.contextmanager
def _network_guard() -> Iterator[None]:
    """Fail any connect to a non-loopback address while an operation runs (06 section 6.2).

    Held per operation (``Ops.__init__`` wraps every public one) rather than per session, so the
    opt-in ``live`` tests, which use urllib themselves, are unaffected.
    """
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def guarded(real: Callable[[socket.socket, _Address], object]) -> Callable[..., object]:
        def connect(self: socket.socket, address: _Address) -> object:
            if not _is_loopback(address):
                raise AssertionError("network access in a test")
            return real(self, address)

        return connect

    socket.socket.connect = guarded(real_connect)  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = guarded(real_connect_ex)  # type: ignore[method-assign,assignment]
    try:
        yield
    finally:
        socket.socket.connect = real_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = real_connect_ex  # type: ignore[method-assign]


class Ops:
    """One method per harness operation; public methods are the operation names.

    Every public operation runs under the loopback-only network guard, so a future operation
    cannot forget it.
    """

    def __init__(self) -> None:
        for name in dir(type(self)):
            method = getattr(self, name)
            if not name.startswith("_") and callable(method):
                setattr(self, name, self._guarded(method))

    @staticmethod
    def _guarded(method: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(method)
        def run(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - operations take JSON
            with _network_guard():
                return method(*args, **kwargs)

        return run

    def ping(self) -> dict[str, Any]:
        """Report the interpreter and the installed rewrite."""
        return {"python": sys.version, "roboviva": roboviva.__version__}

    def enums(self) -> dict[str, dict[str, str]]:
        """Name -> value of every member of the three model enums."""
        return {
            enum.__name__: {member.name: member.value for member in enum}
            for enum in (Instruction, Modifier, Color)
        }

    def color_from_instruction(self, instruction: str) -> str:
        """The row colour's value for an instruction string."""
        return color_from_instruction(instruction).value

    def adjust_start_and_end(self, route: dict[str, Any]) -> dict[str, Any]:
        """The route with its ``[start]``/``[end]`` tagged cues moved onto the ends."""
        model = Route.model_validate(route)
        entries = apply_start_end_tags(model.entries)
        return model.model_copy(update={"entries": entries}).model_dump(mode="json")

    def entry_repr(self, entry: dict[str, Any]) -> str:
        """The legacy fixed-width text of an entry."""
        return str(Entry.model_validate(entry))

    def route_repr(self, route: dict[str, Any]) -> str:
        """The legacy fixed-width text of a route."""
        return str(Route.model_validate(route))

    def clean_description(self, description: str) -> str:
        """The description with the redundant turn verb and any leading tag removed."""
        return rules.clean_description(description)

    def parse_custom_instruction(self, description: str) -> str | None:
        """The leading ``[tag]`` text, or None."""
        return rules.parse_custom_tag(description)

    def instruction_str_to_cue(self, instruction_str: str) -> str:
        """The Instruction value for a RideWithGPS type (unknown types pass through)."""
        return rules.map_instruction(instruction_str)

    def modifier_for(self, entry: dict[str, Any], quick_threshold_mi: float | None = None) -> str:
        """The modifier value of a RideWithGPS point; None keeps the default threshold."""
        point = rules.RwgpsPoint(**entry)
        if quick_threshold_mi is None:
            return rules.turn_modifier(point).value
        return rules.turn_modifier(point, quick_threshold_mi).value

    def entry_from_rwgps(self, entry: dict[str, Any]) -> dict[str, Any]:
        """A RideWithGPS point converted to an entry, as JSON."""
        return rules.to_entry(rules.RwgpsPoint(**entry)).model_dump(mode="json")

    def csv_rows_to_entries(self, rows: list[object], encode_utf8: bool = False) -> NoReturn:
        """Removed with the CSV path (KNOWN_DIVERGENCES.md, "Legacy-only API removed")."""
        raise NotImplementedError(_REMOVED)

    def fetch_csv(self, route_id: int, etag: str | None = None, script: object = None) -> NoReturn:
        """Removed with the CSV path (KNOWN_DIVERGENCES.md, "Legacy-only API removed")."""
        raise NotImplementedError(_REMOVED)

    def fetch_json(
        self,
        route_id: int,
        etag: str | None = None,
        script: list[dict[str, Any]] | None = None,
        api_key: str | None = _UNSET,
    ) -> dict[str, Any]:
        """Fetch a route against a scripted network, as legacy ``getETagAndCuesheet_viaJSON``.

        Returns ``{ok, etag, route, requests}`` or ``{ok: False, error: {type, message},
        requests}``; ``route`` is None for a 304. Failures go through ``_legacy_error``.
        """
        http = ScriptedHttpClient(script or [])
        env: dict[str, str] = {}
        if api_key != _UNSET:
            env["ROBOVIVA_RWGPS_API_KEY"] = "None" if api_key is None else api_key
        settings = Settings.from_env(env)  # an explicit mapping: the host environment is ignored
        services = Services.from_env(settings=settings, http=http)
        try:
            _, _, outcome = fetch_route(str(route_id), services, validator=etag)
        except RobovivaError as exc:
            error = self._legacy_error(exc, route_id, settings.http_attempts)
            return {"ok": False, "error": error, "requests": http.requests}
        route = outcome.route.model_dump(mode="json") if isinstance(outcome, Fetched) else None
        return {"ok": True, "etag": outcome.validator, "route": route, "requests": http.requests}

    @staticmethod
    def _legacy_error(exc: RobovivaError, route_id: int, attempts: int) -> dict[str, str]:
        """Translate a core error to the legacy ``{type, message}`` where legacy is preserved.

        Keys on the error's structure (class, ``reason``, ``missing_key``), never its text
        (06 section 2.4). A route-blaming upstream failure (a 5xx, any other unexpected status)
        deliberately keeps its true class and message: that is the accepted H3 divergence.
        """
        no_data = f"No data from RideWithGPS after {attempts} tries"
        match exc:
            case RouteNotFound():
                return {"type": "RideWithGpsError", "message": f"Unknown Route ID: {route_id}"}
            case UpstreamUnreachable(reason="timeout" | "budget"):
                return {"type": "RideWithGpsError", "message": no_data}
            case UpstreamInvalidResponse(reason="empty"):
                return {"type": "RideWithGpsError", "message": no_data}
            case UpstreamInvalidResponse(reason="undecodable"):
                text = f"Error decoding JSON output:\n {exc.detail}"
                return {"type": "RideWithGpsError", "message": text}
            case UpstreamInvalidResponse(reason="shape", missing_key=str() as key):
                return {"type": "KeyError", "message": str(KeyError(key))}
            case _:
                return {"type": type(exc).__name__, "message": exc.message}

    def paragraph_markup(self, text: str) -> str:
        """Rider text as markup: escaped, then given emphasis."""
        return markup.paragraph_markup(text)

    def instruction_markup(self, instruction: str, modifier: str) -> str:
        """The Go cell of an instruction and modifier."""
        return markup.instruction_markup(instruction, modifier)

    def row_background(self, color: str) -> str | None:
        """The ``classic`` row background of a colour name, or None."""
        return CLASSIC.colors.row_background(Color(color), printer=CLASSIC.layout.printer_friendly)

    def cue_row(self, entry: dict[str, Any]) -> dict[str, Any]:
        """One entry as a ``classic`` table row."""
        return build_row(Entry.model_validate(entry), CLASSIC).model_dump(mode="json")

    def cue_sheet(self, route: dict[str, Any]) -> dict[str, Any]:
        """The whole ``classic`` cue sheet of a route (the default template)."""
        return build_sheet(Route.model_validate(route)).model_dump(mode="json")

    def render_pdf(self, route: dict[str, Any], save_to: str | None = None) -> dict[str, Any]:
        """Render a route with the real PDF renderer (``classic``) and summarise the bytes."""
        from sut import pdf_summary  # the shared summariser (pypdf), same as the oracle's

        data = PdfRenderer().render(build_sheet(Route.model_validate(route)))
        if save_to is not None:
            Path(save_to).write_bytes(data)
        summary: dict[str, Any] = pdf_summary(data)
        return summary

    def close(self) -> None:
        """Release anything the operations hold (nothing yet)."""
