"""Behavior Contract: server defaults, routing and serving (RULE-001, RULE-015, RULE-018, RULE-022, RULE-023)."""

import http.client
import inspect
import socket

import pytest

from mjpeg_streamer import MjpegServer, Stream
from tests.helpers import free_port, solid, wait_for_port

pytestmark = pytest.mark.contract


def test_rule_001_name_becomes_the_lower_case_route(serve, viewer):
    stream = Stream("Front Door Cam")
    stream.set_frame(solid(32, 32, (0, 255, 0)))
    assert stream.name == "front_door_cam"
    port = serve(stream)
    assert viewer(port, "/front_door_cam").next_part()["body"].startswith(b"\xff\xd8")


def lan_address() -> str | None:
    """This machine's address on its default route (no packet is sent), or None when there is none."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))  # TEST-NET-1: never routed
            address = sock.getsockname()[0]
        except OSError:
            return None
    return None if address.startswith("127.") else address


def test_rule_018_wildcard_host_serves_every_interface():
    stream = Stream("cam")
    stream.set_frame(solid(32, 32, (0, 0, 255)))
    port = free_port()
    server = MjpegServer("0.0.0.0", port)  # never stopped: see tests/conftest.py
    server.add_stream(stream)
    server.start()
    wait_for_port(port)
    addresses = ["127.0.0.1"] + ([lan] if (lan := lan_address()) else [])
    for address in addresses:
        conn = http.client.HTTPConnection(address, port, timeout=5)
        conn.request("GET", "/")
        assert conn.getresponse().status == 200, address
        conn.close()


def test_rule_015_default_bind_is_localhost_8080():
    params = inspect.signature(MjpegServer).parameters
    assert params["host"].default == "localhost"
    assert params["port"].default == 8080


def test_rule_022_duplicate_route_rejected():
    server = MjpegServer("127.0.0.1", 0)
    server.add_stream(Stream("Front Door"))
    with pytest.raises(ValueError, match="already exists"):
        server.add_stream(Stream("front_door"))


def test_rule_022_same_stream_on_two_servers_is_allowed():
    stream = Stream("cam")
    MjpegServer("127.0.0.1", 0).add_stream(stream)
    MjpegServer("127.0.0.1", 0).add_stream(stream)


def test_rule_023_streams_and_index_served_together(serve):
    a, b = Stream("Cam A"), Stream("cam_b")
    a.set_frame(solid(32, 32, (0, 0, 255)))
    b.set_frame(solid(32, 32, (255, 0, 0)))
    port = serve(a, b)

    for path in ("/cam_a", "/cam_b"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path)
        response = conn.getresponse()
        assert response.status == 200
        assert response.getheader("Content-Type", "").startswith(
            "multipart/x-mixed-replace"
        )
        conn.close()

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/")
    index = conn.getresponse()
    assert index.status == 200
    assert index.getheader("Content-Type", "").startswith("text/html")
    page = index.read().decode()
    assert "/cam_a" in page
    assert "/cam_b" in page
    conn.close()
