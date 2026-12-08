"""Viewer caps, write timeouts, the Host allowlist, Basic auth and TLS."""

import base64
import http.client
import shutil
import socket
import ssl
import subprocess
import time

import numpy as np
import pytest

from mjpeg_streamer import Server, Stream, _security
from tests.helpers import Viewer, free_port, solid


def streaming(name: str = "cam", **kwargs) -> Stream:
    stream = Stream(name, **kwargs)
    stream.set_frame(solid(64, 48, (0, 255, 0)))
    return stream


def get(port: int, path: str, headers: dict[str, str] | None = None, host: str = "127.0.0.1"):
    conn = http.client.HTTPConnection(host, port, timeout=5)
    conn.request("GET", path, headers=headers or {})
    return conn.getresponse()


def test_per_stream_viewer_cap_returns_503():
    with Server("127.0.0.1", 0, max_viewers_per_stream=2) as server:
        server.add_stream(streaming())
        first, second = Viewer(server.port, "/cam"), Viewer(server.port, "/cam")
        first.next_part()
        second.next_part()
        response = get(server.port, "/cam")
        assert response.status == 503
        assert response.getheader("Retry-After") == "5"


def test_total_viewer_cap_returns_503():
    with Server("127.0.0.1", 0, max_viewers=1) as server:
        server.add_stream(streaming("a"))
        server.add_stream(streaming("b"))
        holding = Viewer(server.port, "/a")  # kept referenced, because a collected viewer closes its connection
        holding.next_part()
        assert get(server.port, "/b").status == 503


def test_stalled_viewer_is_dropped_after_the_write_timeout():
    stream = Stream("cam", quality=95, fps=30)
    stream.set_frame(np.random.default_rng(0).integers(0, 256, (1080, 1920, 3), dtype=np.uint8))
    with Server("127.0.0.1", 0, write_timeout=0.5) as server:
        server.add_stream(stream)
        stalled = socket.socket()
        stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        stalled.connect(("127.0.0.1", server.port))
        stalled.sendall(b"GET /cam HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")  # then never read
        deadline = time.perf_counter() + 3
        while time.perf_counter() < deadline and stream._viewer_count() == 0:
            time.sleep(0.05)
        assert stream._viewer_count() == 1
        deadline = time.perf_counter() + 10
        while time.perf_counter() < deadline and stream._viewer_count() > 0:
            time.sleep(0.1)
        assert stream._viewer_count() == 0, "a viewer that stops reading is disconnected"
        stalled.close()


def test_stream_headers_allow_embedding_and_block_caching():
    with Server("127.0.0.1", 0) as server:
        server.add_stream(streaming())
        response = get(server.port, "/cam")
        assert response.getheader("Cross-Origin-Resource-Policy") == "cross-origin"
        assert "no-store" in response.getheader("Cache-Control", "")
        assert response.getheader("X-Frame-Options") is None, "streams must stay embeddable"


# Host allowlist -----------------------------------------------------------------------------------------------


def test_loopback_server_rejects_foreign_host_headers():
    with Server("127.0.0.1", 0) as server:
        server.add_stream(streaming())
        assert get(server.port, "/", {"Host": "evil.example"}).status == 403
        assert get(server.port, "/", {"Host": f"localhost:{server.port}"}).status == 200
        assert get(server.port, "/cam", {"Host": f"127.0.0.1:{server.port}"}).status == 200


@pytest.mark.parametrize(
    ("host", "loopback"),
    [
        ("localhost", True),
        ("LOCALHOST", True),
        ("127.0.0.1", True),
        ("::1", True),
        ("0.0.0.0", False),
        ("::", False),
        ("", False),
        ("192.168.1.10", False),
    ],
)
def test_loopback_is_what_the_host_resolves_to(host, loopback):
    assert _security.is_loopback(host) is loopback


def test_localhost_in_capitals_still_rejects_foreign_host_headers():
    with Server("LOCALHOST", free_port()) as server:
        server.add_stream(streaming())
        assert get(server.port, "/", {"Host": "evil.example"}).status == 403
        assert get(server.port, "/", {"Host": f"localhost:{server.port}"}).status == 200


def test_wildcard_server_accepts_any_host_by_default():
    with Server("0.0.0.0", 0) as server:
        server.add_stream(streaming())
        assert get(server.port, "/", {"Host": "camera.lan"}).status == 200


def test_explicit_allowed_hosts():
    with Server("0.0.0.0", 0, allowed_hosts=["camera.lan"]) as server:
        assert get(server.port, "/", {"Host": "camera.lan"}).status == 200
        assert get(server.port, "/", {"Host": "other.lan"}).status == 403
        for loopback in ("localhost", "127.0.0.1", "[::1]"):
            assert get(server.port, "/", {"Host": f"{loopback}:{server.port}"}).status == 200


# Basic auth ---------------------------------------------------------------------------------------------------


def _basic(user: str, password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_basic_auth():
    with Server("127.0.0.1", 0, auth=("viewer", "s3cret")) as server:
        server.add_stream(streaming())
        missing = get(server.port, "/cam")
        assert missing.status == 401
        assert missing.getheader("WWW-Authenticate", "").startswith("Basic ")
        assert get(server.port, "/cam", _basic("viewer", "wrong")).status == 401
        assert get(server.port, "/cam", _basic("other", "s3cret")).status == 401
        assert get(server.port, "/cam", {"Authorization": "Basic !!!"}).status == 401
        assert get(server.port, "/cam", _basic("viewer", "s3cret")).status == 200
        assert get(server.port, "/", _basic("viewer", "s3cret")).status == 200


@pytest.mark.parametrize(
    ("auth", "error"),
    [
        ("viewer", TypeError),
        (("", "x"), ValueError),
        (("a:b", "x"), ValueError),
        (("viewer", ""), ValueError),
    ],
)
def test_bad_auth_is_rejected(auth, error):
    with pytest.raises(error):
        Server("127.0.0.1", 0, auth=auth)


# TLS ----------------------------------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs the openssl command to make a test certificate")
def test_tls(tmp_path):
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    server_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ctx.load_cert_chain(cert, key)
    client_ctx = ssl.create_default_context(cafile=str(cert))
    client_ctx.check_hostname = False
    with Server("127.0.0.1", 0, ssl_context=server_ctx) as server:
        server.add_stream(streaming())
        assert server.urls()[0].startswith("https://")
        conn = http.client.HTTPSConnection("127.0.0.1", server.port, timeout=5, context=client_ctx)
        conn.request("GET", "/cam")
        response = conn.getresponse()
        assert response.status == 200
        assert response.read(16).startswith(b"--image-boundary")
