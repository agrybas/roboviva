# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The default ``HttpClient``: stdlib ``urllib`` with the OS trust store (02 section 3.1).

One GET with the guarantees the port promises:

* any HTTP status is a response; only transport problems raise an ``HttpError``;
* the URL and every redirect hop must name an entry of ``allowed_hosts`` (``host`` for the default
  port, ``host:port`` for another; no userinfo): the port-level SSRF backstop. A redirect never
  downgrades https, there are at most five hops, and a redirect body is never read;
* one monotonic wall-clock budget (``total_timeout``) covers connect, the status line, the
  headers, every hop and the body: a timer shuts the open sockets down when it runs out, so a
  slow drip anywhere ends the call. The body is also capped at ``max_bytes`` after decompression
  (a gzip bomb is cut off while it inflates);
* ``User-Agent`` and ``Accept-Encoding: gzip`` are added here, at transport level, so they are
  invisible to the request a provider built.

This module is imported only by ``roboviva.net.default_http_client`` (through ``importlib``), so
the stdlib network modules it imports at module level stay off ``import roboviva`` and the CLI
help path. ``truststore`` and the SSL context are built on the first https request. A blocking
DNS lookup is not covered by any socket timeout (a stdlib limit); the budget still ends the call
when the lookup returns.
"""

from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
import zlib
from typing import IO, TYPE_CHECKING, Any
from urllib.parse import urlsplit

from roboviva._version import __version__
from roboviva.ports import (
    HttpBodyError,
    HttpConnectionError,
    HttpError,
    HttpHostNotAllowed,
    HttpRequest,
    HttpResponse,
    HttpResponseTooLarge,
    HttpTimeout,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from roboviva.settings import Settings

__all__ = ["MAX_REDIRECTS", "UrllibHttpClient"]

MAX_REDIRECTS = 5
_CHUNK = 64 * 1024
_DEFAULT_PORTS = {"http": 80, "https": 443}
_GZIP = ("gzip", "x-gzip")


def _host_key(url: str) -> tuple[str, str]:
    """The scheme and the allow-list key (``host`` or ``host:port``) of ``url``.

    Raises ``HttpHostNotAllowed`` for a non-http(s) scheme, userinfo or an unparsable port.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise HttpHostNotAllowed("only http and https URLs are fetched")
    if "@" in parts.netloc:
        raise HttpHostNotAllowed("a URL with user information is refused")
    try:
        port = parts.port
    except ValueError:
        raise HttpHostNotAllowed("the URL has an invalid port") from None
    host = (parts.hostname or "").lower()
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return scheme, host
    return scheme, f"{host}:{port}"


def _check_url(url: str, allowed: frozenset[str], *, previous: str | None = None) -> None:
    """Refuse a URL outside ``allowed``, a non-http(s) scheme, or an https -> http downgrade."""
    scheme, key = _host_key(url)
    if key not in allowed:
        raise HttpHostNotAllowed("the host is not on the allow-list")
    if previous is not None and urlsplit(previous).scheme.lower() == "https" and scheme == "http":
        raise HttpHostNotAllowed("a redirect from https to http is refused")


def _shutdown(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)  # wakes a thread blocked in recv


class _Budget:
    """One monotonic deadline for a whole ``get``; a timer kills the open sockets at the end."""

    def __init__(self, seconds: float) -> None:
        self.deadline = time.monotonic() + seconds
        self.expired = threading.Event()
        self._lock = threading.Lock()
        self._socks: list[socket.socket] = []
        self._timer = threading.Timer(seconds, self._expire)
        self._timer.daemon = True

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.cancel()

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def check(self) -> None:
        """Raise ``HttpTimeout`` once the budget is spent."""
        if self.expired.is_set() or self.remaining() <= 0:
            raise HttpTimeout("the time budget for the response was spent")

    def track(self, sock: socket.socket) -> None:
        """Register an open socket; if the budget is already spent, kill it now."""
        with self._lock:
            if not self.expired.is_set():
                self._socks.append(sock)
                return
        _shutdown(sock)

    def _expire(self) -> None:
        with self._lock:
            self.expired.set()
            socks = list(self._socks)
        for sock in socks:
            _shutdown(sock)


class _PlainConnection(http.client.HTTPConnection):
    """A connection whose connect honours the budget and whose socket the budget can kill."""

    def __init__(self, *args: Any, budget: _Budget, **kwargs: Any) -> None:  # noqa: ANN401
        super().__init__(*args, **kwargs)
        self._budget = budget

    def connect(self) -> None:
        """Connect within the remaining budget, then hand the socket to the budget."""
        self._budget.check()
        if self.timeout is not None:
            self.timeout = min(self.timeout, max(self._budget.remaining(), 0.001))
        super().connect()
        self._budget.track(self.sock)


class _TlsConnection(http.client.HTTPSConnection):
    """The https twin of ``_PlainConnection``."""

    def __init__(self, *args: Any, budget: _Budget, **kwargs: Any) -> None:  # noqa: ANN401
        super().__init__(*args, **kwargs)
        self._budget = budget

    def connect(self) -> None:
        """Connect and handshake within the remaining budget, then track the socket."""
        self._budget.check()
        if self.timeout is not None:
            self.timeout = min(self.timeout, max(self._budget.remaining(), 0.001))
        super().connect()
        self._budget.track(self.sock)


class _BudgetHttp(urllib.request.HTTPHandler):
    def __init__(self, budget: _Budget) -> None:
        super().__init__()
        self._budget = budget

    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        """Open ``req`` with a budgeted connection."""
        return self.do_open(_PlainConnection, req, budget=self._budget)  # type: ignore[arg-type]


class _BudgetHttps(urllib.request.HTTPSHandler):
    """Https over the OS trust-store context, built by the first https request."""

    def __init__(self, budget: _Budget, context: Callable[[], ssl.SSLContext]) -> None:
        super().__init__()
        self._budget = budget
        self._make_context = context

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        """Open ``req`` over TLS with a budgeted connection."""
        return self.do_open(
            _TlsConnection,  # type: ignore[arg-type]
            req,
            budget=self._budget,
            context=self._make_context(),
        )


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an allowed host, never https -> http, at most five hops.

    The redirect body is closed unread (the stdlib would otherwise read it without a cap); the
    request headers are copied by the base class, so ``If-None-Match`` survives a 301.
    """

    # the stdlib's own loop limits must never fire first: they raise after the body is closed
    max_redirections = MAX_REDIRECTS + 1
    max_repeats = MAX_REDIRECTS + 1

    def __init__(self, allowed: frozenset[str], budget: _Budget) -> None:
        self._allowed = allowed
        self._budget = budget

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Check the target and the budget, drop the body, let the stdlib build the request."""
        try:
            self._budget.check()
            hops: int = getattr(req, "roboviva_hops", 0)
            if hops >= MAX_REDIRECTS:
                raise HttpError("too many redirects")
            _check_url(newurl, self._allowed, previous=req.full_url)
        finally:
            fp.close()  # unread: a redirect body is never worth reading
        follow = super().redirect_request(req, fp, code, msg, headers, newurl)
        if follow is not None:
            follow.roboviva_hops = hops + 1  # type: ignore[attr-defined]
        return follow


def _transport_error(exc: BaseException) -> HttpError:
    """Map a socket-level exception to the port's error classes."""
    reason: Any = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, TimeoutError):
        return HttpTimeout("timed out")
    if isinstance(reason, ssl.SSLError | ssl.CertificateError):
        return HttpConnectionError("tls")
    if isinstance(reason, socket.gaierror):
        return HttpConnectionError("dns")
    if isinstance(reason, ConnectionResetError | ConnectionAbortedError | BrokenPipeError):
        return HttpConnectionError("reset")
    return HttpConnectionError("connect")


def _inflate(decoder: Any, chunk: bytes, room: int) -> bytes:  # noqa: ANN401 - zlib decompressobj
    """Decompress ``chunk``, producing at most ``room`` bytes; one byte more is "too large"."""
    out: bytes = decoder.decompress(chunk, room + 1)
    if len(out) > room:
        raise HttpResponseTooLarge("the response is larger than the limit")
    return out


class UrllibHttpClient:
    """Fetches one URL with ``urllib``; stateless apart from a cached TLS context."""

    def __init__(self, settings: Settings, *, proxies: Mapping[str, str] | None = None) -> None:
        """``proxies=None`` honours ``HTTP(S)_PROXY``; ``{}`` forces a direct connection.

        The environment is read once, here (on macOS it also reads the system settings, which
        is slow and unsafe after a fork).
        """
        self._user_agent = settings.user_agent or f"roboviva/{__version__}"
        self._proxies = dict(urllib.request.getproxies() if proxies is None else proxies)
        self._context: ssl.SSLContext | None = None
        self._lock = threading.Lock()

    def _tls_context(self) -> ssl.SSLContext:
        """The OS trust-store context, built on first use (``truststore`` is imported here)."""
        with self._lock:
            if self._context is None:
                import truststore

                self._context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            return self._context

    def _opener(self, allowed: frozenset[str], budget: _Budget) -> urllib.request.OpenerDirector:
        """An opener with only the handlers a GET needs (no file, ftp or data handlers)."""
        opener = urllib.request.OpenerDirector()
        for handler in (
            urllib.request.ProxyHandler(self._proxies),
            _BudgetHttp(budget),
            _BudgetHttps(budget, self._tls_context),
            _GuardedRedirects(allowed, budget),
            urllib.request.HTTPDefaultErrorHandler(),
            urllib.request.HTTPErrorProcessor(),
        ):
            opener.add_handler(handler)
        opener.addheaders = []  # no "Python-urllib" User-Agent
        return opener

    def get(self, request: HttpRequest) -> HttpResponse:
        """Perform the GET, or raise an ``HttpError`` (nothing else escapes)."""
        allowed = frozenset(host.lower() for host in request.allowed_hosts)
        if not allowed:
            raise HttpHostNotAllowed("allowed_hosts must not be empty")
        _check_url(request.url, allowed)
        budget = _Budget(request.total_timeout)
        budget.start()
        try:
            return self._fetch(request, allowed, budget)
        except Exception as exc:
            if budget.expired.is_set() and not isinstance(exc, HttpTimeout):
                raise HttpTimeout("the time budget for the response was spent") from exc
            if isinstance(exc, HttpError):
                raise
            raise self._map(exc) from exc
        finally:
            budget.stop()

    @staticmethod
    def _map(exc: Exception) -> HttpError:
        if isinstance(exc, zlib.error):
            return HttpBodyError("the compressed response is corrupt")
        if isinstance(exc, http.client.HTTPException):  # truncated or malformed reply
            return HttpConnectionError("reset", "the connection broke mid-response")
        if isinstance(exc, OSError):  # includes URLError, timeouts, ssl and socket errors
            return _transport_error(exc)
        return HttpError("the request or the response could not be used")  # e.g. a ValueError

    def _fetch(
        self, request: HttpRequest, allowed: frozenset[str], budget: _Budget
    ) -> HttpResponse:
        outgoing = urllib.request.Request(request.url, method="GET")  # noqa: S310 - checked
        outgoing.add_header("User-Agent", self._user_agent)
        outgoing.add_header("Accept-Encoding", "gzip")
        for name, value in request.headers.items():
            outgoing.add_header(name, value)
        try:
            reply: Any = self._opener(allowed, budget).open(outgoing, timeout=request.timeout)
        except urllib.error.HTTPError as status:  # a status is a response, not an error
            reply = status
        with reply:
            return self._read(reply, request, budget)

    def _read(self, reply: Any, request: HttpRequest, budget: _Budget) -> HttpResponse:  # noqa: ANN401
        """Read the body under the size cap and the wall-clock budget."""
        headers: dict[str, str] = {}
        for name, value in reply.headers.items():
            key = name.lower()
            headers[key] = f"{headers[key]}, {value}" if key in headers else value
        encoding = headers.get("content-encoding", "").strip().lower()
        if encoding not in ("", "identity", *_GZIP):
            raise HttpBodyError("the response uses an unsupported content encoding")
        declared = headers.get("content-length", "")
        if (
            encoding in ("", "identity")
            and declared.isdecimal()
            and int(declared) > request.max_bytes
        ):
            raise HttpResponseTooLarge("the response is larger than the limit")
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding in _GZIP else None
        parts: list[bytes] = []
        raw = total = 0
        while True:
            budget.check()
            chunk: bytes = reply.read1(_CHUNK)  # what has arrived, so the budget is checked
            if not chunk:
                break
            raw += len(chunk)
            if raw > request.max_bytes:
                raise HttpResponseTooLarge("the response is larger than the limit")
            data = chunk if decoder is None else _inflate(decoder, chunk, request.max_bytes - total)
            total += len(data)
            parts.append(data)
        budget.check()  # a killed socket reads as end of body: that is a timeout, not a short body
        status = int(reply.status)
        if declared.isdecimal() and status not in (204, 304) and raw < int(declared):
            raise HttpConnectionError("reset", "the response was cut short")
        if decoder is not None and raw:
            if not decoder.eof:
                raise HttpConnectionError("reset", "the compressed response was cut short")
            if decoder.unused_data:
                raise HttpBodyError("the compressed response has trailing data")
        for name in ("content-encoding", "content-length"):  # no longer true of the body
            headers.pop(name, None)
        return HttpResponse(status=status, headers=headers, body=b"".join(parts))
