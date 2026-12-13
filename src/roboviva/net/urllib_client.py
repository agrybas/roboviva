# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The default ``HttpClient``: stdlib ``urllib`` with the OS trust store (02 section 3.1).

One GET with the guarantees the port promises:

* any HTTP status is a response; only transport problems raise an ``HttpError``;
* the URL and every redirect hop must name a host in ``allowed_hosts`` (the port-level SSRF
  backstop), a redirect never downgrades https, and there are at most five hops;
* the body is capped at ``max_bytes`` after decompression (a gzip bomb is cut off while it
  inflates), and the read loop is bounded by a wall-clock budget (the slow-drip defence);
* ``User-Agent`` and ``Accept-Encoding: gzip`` are added here, at transport level, so they are
  invisible to the request a provider built.

``ssl`` contexts and ``truststore`` are loaded on first use, so importing this module stays cheap.
A socket timeout does not cover a blocking DNS lookup (a stdlib limit); the budget is checked
between reads, so a read that blocks can overrun it by at most one ``timeout``.
"""

from __future__ import annotations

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
_SCHEMES = ("http", "https")
_GZIP = ("gzip", "x-gzip")


def _check_url(url: str, allowed: frozenset[str], *, previous: str | None = None) -> None:
    """Refuse a URL outside ``allowed``, a non-http(s) scheme, or an https -> http downgrade."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in _SCHEMES:
        raise HttpHostNotAllowed("only http and https URLs are fetched")
    host = (parts.hostname or "").lower()
    if host not in allowed:
        raise HttpHostNotAllowed("the host is not on the allow-list")
    if previous is not None and urlsplit(previous).scheme.lower() == "https" and scheme == "http":
        raise HttpHostNotAllowed("a redirect from https to http is refused")


class _LazyTlsHandler(urllib.request.HTTPSHandler):
    """An https handler whose (OS trust store) context is only built by the first https request."""

    def __init__(self, context: Callable[[], ssl.SSLContext]) -> None:
        super().__init__()
        self._make_context = context

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        """Open ``req`` over TLS with the shared context."""
        return self.do_open(http.client.HTTPSConnection, req, context=self._make_context())


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an allowed host, never https -> http, at most five hops.

    The base class copies the request headers (so ``If-None-Match`` survives a 301).
    """

    def __init__(self, allowed: frozenset[str]) -> None:
        self._allowed = allowed

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Check the target, then let the stdlib build the follow-up request."""
        hops = len(getattr(req, "redirect_dict", ()))
        if hops >= MAX_REDIRECTS:
            raise HttpError("too many redirects")
        _check_url(newurl, self._allowed, previous=req.full_url)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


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
        """``proxies=None`` honours ``HTTP(S)_PROXY``; ``{}`` forces a direct connection."""
        self._user_agent = settings.user_agent or f"roboviva/{__version__}"
        self._proxies = None if proxies is None else dict(proxies)
        self._context: ssl.SSLContext | None = None
        self._lock = threading.Lock()

    def _tls_context(self) -> ssl.SSLContext:
        """The OS trust-store context, built on first use (``truststore`` is imported here)."""
        with self._lock:
            if self._context is None:
                import truststore

                self._context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            return self._context

    def _opener(self, allowed: frozenset[str]) -> urllib.request.OpenerDirector:
        """An opener with only the handlers a GET needs (no file, ftp or data handlers)."""
        opener = urllib.request.OpenerDirector()
        for handler in (
            urllib.request.ProxyHandler(self._proxies),
            urllib.request.HTTPHandler(),
            _LazyTlsHandler(self._tls_context),
            _GuardedRedirects(allowed),
            urllib.request.HTTPDefaultErrorHandler(),
            urllib.request.HTTPErrorProcessor(),
        ):
            opener.add_handler(handler)
        opener.addheaders = []  # no "Python-urllib" User-Agent
        return opener

    def get(self, request: HttpRequest) -> HttpResponse:
        """Perform the GET, or raise an ``HttpError``."""
        allowed = frozenset(host.lower() for host in request.allowed_hosts)
        if not allowed:
            raise HttpHostNotAllowed("allowed_hosts must not be empty")
        _check_url(request.url, allowed)
        deadline = time.monotonic() + request.total_timeout
        outgoing = urllib.request.Request(request.url, method="GET")  # noqa: S310 - checked above
        outgoing.add_header("User-Agent", self._user_agent)
        outgoing.add_header("Accept-Encoding", "gzip")
        for name, value in request.headers.items():
            outgoing.add_header(name, value)
        try:
            try:
                reply: Any = self._opener(allowed).open(outgoing, timeout=request.timeout)
            except urllib.error.HTTPError as status:  # a status is a response, not an error
                reply = status
            with reply:
                return self._read(reply, request, deadline)
        except HttpError:
            raise
        except zlib.error as exc:
            raise HttpError("the compressed response is corrupt") from exc
        except http.client.HTTPException as exc:  # truncated or malformed reply
            raise HttpConnectionError("reset", "the connection broke mid-response") from exc
        except OSError as exc:  # includes URLError, timeouts, ssl and socket errors
            raise _transport_error(exc) from exc

    def _read(self, reply: Any, request: HttpRequest, deadline: float) -> HttpResponse:  # noqa: ANN401
        """Read the body under the size cap and the wall-clock budget."""
        headers: dict[str, str] = {}
        for name, value in reply.headers.items():
            key = name.lower()
            headers[key] = f"{headers[key]}, {value}" if key in headers else value
        encoding = headers.get("content-encoding", "").strip().lower()
        if encoding not in ("", "identity", *_GZIP):
            raise HttpError("the response uses an unsupported content encoding")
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
            if time.monotonic() > deadline:
                raise HttpTimeout("the time budget for the response was spent")
            chunk: bytes = reply.read1(_CHUNK)  # what has arrived, so the budget is checked
            if not chunk:
                break
            raw += len(chunk)
            if raw > request.max_bytes:
                raise HttpResponseTooLarge("the response is larger than the limit")
            data = chunk if decoder is None else _inflate(decoder, chunk, request.max_bytes - total)
            total += len(data)
            parts.append(data)
        if decoder is not None and raw and not decoder.eof:
            raise HttpConnectionError("reset", "the compressed response was cut short")
        for name in ("content-encoding", "content-length"):  # no longer true of the body
            headers.pop(name, None)
        return HttpResponse(status=int(reply.status), headers=headers, body=b"".join(parts))
