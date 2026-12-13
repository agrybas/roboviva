# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The urllib client against loopback servers: the guarantees of 02 section 3.1."""

import gzip
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler

import pytest
from roboviva_testing.loopback import LoopbackServer, reply

from roboviva import __version__
from roboviva.net import default_http_client
from roboviva.net.urllib_client import MAX_REDIRECTS, UrllibHttpClient, _check_url
from roboviva.ports import (
    HttpConnectionError,
    HttpError,
    HttpHostNotAllowed,
    HttpRequest,
    HttpResponseTooLarge,
    HttpTimeout,
)
from roboviva.settings import Settings

LOOPBACK = frozenset({"127.0.0.1"})


def make_client(**env: str) -> UrllibHttpClient:
    return UrllibHttpClient(Settings.from_env(env), proxies={})


def request(url: str, **fields: object) -> HttpRequest:
    fields.setdefault("allowed_hosts", LOOPBACK)
    return HttpRequest.model_validate({"url": url, **fields})


def test_default_http_client_is_the_urllib_client() -> None:
    assert isinstance(default_http_client(Settings.from_env({})), UrllibHttpClient)


def test_a_response_carries_status_headers_and_body() -> None:
    with LoopbackServer(lambda h: reply(h, 200, b"hello", {"ETag": 'W/"x"'})) as server:
        response = make_client().get(request(server.url("/a?b=1")))
    assert (response.status, response.body, response.header("etag")) == (200, b"hello", 'W/"x"')
    assert server.requests[0][0] == "/a?b=1"


def test_transport_headers_are_added_and_request_headers_are_sent() -> None:
    with LoopbackServer(lambda h: reply(h, 200)) as server:
        make_client().get(request(server.url(), headers={"If-None-Match": 'W/"c"'}))
    seen = server.requests[0][1]
    assert seen["user-agent"] == f"roboviva/{__version__}"
    assert seen["accept-encoding"] == "gzip"
    assert seen["if-none-match"] == 'W/"c"'
    assert "python-urllib" not in seen["user-agent"].lower()


def test_the_user_agent_setting_wins() -> None:
    with LoopbackServer(lambda h: reply(h, 200)) as server:
        make_client(ROBOVIVA_USER_AGENT="custom/1").get(request(server.url()))
    assert server.requests[0][1]["user-agent"] == "custom/1"


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_redirects_are_followed_and_keep_if_none_match(status: int) -> None:
    with (
        LoopbackServer(lambda h: reply(h, 200, b"final")) as target,
        LoopbackServer(
            lambda h: reply(h, status, headers={"Location": target.url("/there")})
        ) as origin,
    ):
        response = make_client().get(
            request(origin.url("/here"), headers={"If-None-Match": 'W/"c"'})
        )
    assert response.body == b"final"
    assert target.requests[0][0] == "/there"
    assert target.requests[0][1]["if-none-match"] == 'W/"c"'


def test_a_redirect_off_the_allow_list_is_refused_and_never_requested() -> None:
    with LoopbackServer(lambda h: reply(h, 200, b"secret")) as target:
        target_url = target.url("/x").replace("127.0.0.1", "localhost")
        redirect = LoopbackServer(lambda h: reply(h, 302, headers={"Location": target_url}))
        with redirect as origin, pytest.raises(HttpHostNotAllowed):
            make_client().get(request(origin.url()))
    assert target.requests == []


def test_redirects_stop_after_five_hops() -> None:
    def chain(h: BaseHTTPRequestHandler) -> None:
        hop = int(h.path.rsplit("/", 1)[1])
        if hop < 99:
            reply(h, 302, headers={"Location": f"/r/{hop + 1}"})
        else:
            reply(h, 200, b"end")

    with LoopbackServer(chain) as server:
        with pytest.raises(HttpError, match="too many redirects"):
            make_client().get(request(server.url("/r/0")))
        assert len(server.requests) == MAX_REDIRECTS + 1


def test_five_hops_are_allowed() -> None:
    def chain(h: BaseHTTPRequestHandler) -> None:
        hop = int(h.path.rsplit("/", 1)[1])
        if hop < MAX_REDIRECTS:
            reply(h, 301, headers={"Location": f"/r/{hop + 1}"})
        else:
            reply(h, 200, b"end")

    with LoopbackServer(chain) as server:
        assert make_client().get(request(server.url("/r/0"))).body == b"end"


@pytest.mark.parametrize(
    ("previous", "target"),
    [
        ("https://a.test/", "http://a.test/"),  # downgrade
        ("http://a.test/", "ftp://a.test/"),
        ("http://a.test/", "file:///etc/passwd"),
        ("http://a.test/", "http://evil.test/"),
        ("http://a.test/", "http://a.test.evil.test/"),
        ("http://a.test/", "http://a.test@evil.test/"),
        ("http://a.test/", "//evil.test/"),
        ("http://a.test/", "/relative"),
    ],
)
def test_check_url_refuses(previous: str, target: str) -> None:
    with pytest.raises(HttpHostNotAllowed):
        _check_url(target, frozenset({"a.test"}), previous=previous)


def test_check_url_allows_https_to_https_and_http_to_https() -> None:
    allowed = frozenset({"a.test"})
    _check_url("https://A.test/x", allowed, previous="https://a.test/")
    _check_url("https://a.test/x", allowed, previous="http://a.test/")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://127.0.0.1/", "http://other.test/"])
def test_the_initial_url_must_be_an_allowed_http_url(url: str) -> None:
    with pytest.raises(HttpHostNotAllowed):
        make_client().get(request(url))


def test_an_empty_allow_list_refuses_everything() -> None:
    with LoopbackServer(lambda h: reply(h, 200)) as server, pytest.raises(HttpHostNotAllowed):
        make_client().get(request(server.url(), allowed_hosts=frozenset()))
    assert server.requests == []


def test_a_body_over_the_cap_is_refused_by_content_length_before_reading() -> None:
    with (
        LoopbackServer(lambda h: reply(h, 200, b"x" * 5000)) as server,
        pytest.raises(HttpResponseTooLarge),
    ):
        make_client().get(request(server.url(), max_bytes=1000))


def test_a_body_over_the_cap_without_content_length_is_cut_off() -> None:
    def stream(h: BaseHTTPRequestHandler) -> None:
        h.send_response(200)
        h.end_headers()
        h.wfile.write(b"x" * 5000)

    with LoopbackServer(stream) as server, pytest.raises(HttpResponseTooLarge):
        make_client().get(request(server.url(), max_bytes=1000))


def test_a_body_exactly_at_the_cap_is_returned() -> None:
    with LoopbackServer(lambda h: reply(h, 200, b"x" * 1000)) as server:
        assert len(make_client().get(request(server.url(), max_bytes=1000)).body) == 1000


def test_gzip_is_decoded_and_the_encoding_headers_dropped() -> None:
    payload = gzip.compress(b'{"a": 1}' * 100)
    with LoopbackServer(lambda h: reply(h, 200, payload, {"Content-Encoding": "gzip"})) as server:
        response = make_client().get(request(server.url()))
    assert response.body == b'{"a": 1}' * 100
    assert response.header("content-encoding") is None
    assert response.header("content-length") is None


def test_a_gzip_bomb_is_cut_off_at_the_cap() -> None:
    bomb = gzip.compress(b"\0" * 20_000_000)
    assert len(bomb) < 100_000
    with LoopbackServer(lambda h: reply(h, 200, bomb, {"Content-Encoding": "gzip"})) as server:
        started = time.monotonic()
        with pytest.raises(HttpResponseTooLarge):
            make_client().get(request(server.url(), max_bytes=1_000_000))
    assert time.monotonic() - started < 5


def test_gzip_exactly_at_the_cap_is_returned() -> None:
    payload = gzip.compress(b"y" * 2000)
    with LoopbackServer(lambda h: reply(h, 200, payload, {"Content-Encoding": "gzip"})) as server:
        assert len(make_client().get(request(server.url(), max_bytes=2000)).body) == 2000


def test_a_truncated_gzip_body_is_a_connection_error() -> None:
    payload = gzip.compress(b"z" * 5000)[:-10]
    with (
        LoopbackServer(lambda h: reply(h, 200, payload, {"Content-Encoding": "gzip"})) as server,
        pytest.raises(HttpConnectionError) as info,
    ):
        make_client().get(request(server.url()))
    assert info.value.kind == "reset"


def test_a_corrupt_gzip_body_is_an_http_error() -> None:
    with (
        LoopbackServer(
            lambda h: reply(h, 200, b"not gzip at all", {"Content-Encoding": "gzip"})
        ) as server,
        pytest.raises(HttpError, match="corrupt"),
    ):
        make_client().get(request(server.url()))


def test_an_unknown_content_encoding_is_refused() -> None:
    with (
        LoopbackServer(lambda h: reply(h, 200, b"x", {"Content-Encoding": "br"})) as server,
        pytest.raises(HttpError, match="unsupported"),
    ):
        make_client().get(request(server.url()))


def test_an_empty_gzip_encoded_304_is_fine() -> None:
    with LoopbackServer(lambda h: reply(h, 304, b"", {"Content-Encoding": "gzip"})) as server:
        assert make_client().get(request(server.url())).status == 304


def test_a_server_that_never_answers_times_out() -> None:
    release = threading.Event()

    def hang(h: BaseHTTPRequestHandler) -> None:
        release.wait(5)

    with LoopbackServer(hang) as server:
        started = time.monotonic()
        with pytest.raises(HttpTimeout):
            make_client().get(request(server.url(), timeout=0.3))
        release.set()
    assert time.monotonic() - started < 3


def test_a_slow_drip_exhausts_the_total_budget_not_the_socket_timeout() -> None:
    def drip(h: BaseHTTPRequestHandler) -> None:
        h.send_response(200)
        h.send_header("Content-Length", "100")
        h.end_headers()
        for _ in range(100):
            h.wfile.write(b"x")
            h.wfile.flush()
            time.sleep(0.05)

    with LoopbackServer(drip) as server:
        started = time.monotonic()
        with pytest.raises(HttpTimeout, match="budget"):
            make_client().get(request(server.url(), timeout=2, total_timeout=0.4))
    assert time.monotonic() - started < 3


def test_dns_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise socket.gaierror(socket.EAI_NONAME, "no such host")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(HttpConnectionError) as info:
        make_client().get(
            request("http://example.test/", allowed_hosts=frozenset({"example.test"}))
        )
    assert info.value.kind == "dns"


def test_connection_refused() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(HttpConnectionError) as info:
        make_client().get(request(f"http://127.0.0.1:{port}/"))
    assert info.value.kind == "connect"


def test_a_connection_reset_mid_exchange() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def slam() -> None:
            conn, _ = listener.accept()
            conn.recv(1024)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            conn.close()  # sends RST

        thread = threading.Thread(target=slam, daemon=True)
        thread.start()
        with pytest.raises(HttpConnectionError) as info:
            make_client().get(request(f"http://127.0.0.1:{port}/", timeout=2))
        thread.join(timeout=5)
    assert info.value.kind == "reset"


def test_a_tls_failure_is_a_tls_error() -> None:
    """An https URL on a plain-text server fails the handshake (no certificate needed)."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def garbage() -> None:
            conn, _ = listener.accept()
            conn.recv(4096)
            conn.sendall(b"HTTP/1.0 200 OK\r\n\r\nnot tls\r\n")
            conn.close()

        thread = threading.Thread(target=garbage, daemon=True)
        thread.start()
        with pytest.raises(HttpConnectionError) as info:
            make_client().get(request(f"https://127.0.0.1:{port}/", timeout=2))
        thread.join(timeout=5)
    assert info.value.kind == "tls"


def test_proxies_default_to_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """With ``proxies`` unset, a proxy variable routes the request through the proxy."""
    with LoopbackServer(lambda h: reply(h, 200, b"via proxy")) as proxy:
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("http_proxy", proxy.url())
        client = UrllibHttpClient(Settings.from_env({}))
        response = client.get(
            request("http://upstream.test/routes/1", allowed_hosts=frozenset({"upstream.test"}))
        )
    assert response.body == b"via proxy"
    assert proxy.requests[0][0] == "http://upstream.test/routes/1"


def test_the_tls_context_uses_the_os_trust_store_and_is_reused() -> None:
    client = make_client()
    first = client._tls_context()
    assert client._tls_context() is first
    assert type(first).__module__.startswith("truststore")


def test_importing_the_client_module_does_not_import_truststore() -> None:
    import subprocess
    import sys

    code = "import sys, roboviva.net.urllib_client; sys.exit('truststore' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
