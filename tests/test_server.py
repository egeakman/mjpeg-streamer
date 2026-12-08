"""Server lifecycle, routing, hosts and names, where 2024.2.8 behaves differently."""

import asyncio
import http.client
import logging
import socket
import sys
import threading
import time
import warnings

import pytest

from mjpeg_streamer import MjpegServer, Server, Stream
from tests.helpers import Viewer, free_port, solid


def streaming(name: str = "cam", **kwargs) -> Stream:
    stream = Stream(name, **kwargs)
    stream.set_frame(solid(64, 48, (0, 255, 0)))
    return stream


def get(port: int, path: str, headers: dict[str, str] | None = None) -> http.client.HTTPResponse:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path, headers=headers or {})
    return conn.getresponse()


@pytest.fixture
def running():
    """Start a Server for the given streams on a free port, and stop it after the test."""
    servers = []

    def _start(*streams: Stream, **kwargs) -> Server:
        server = Server("127.0.0.1", 0, **kwargs)
        for stream in streams:
            server.add_stream(stream)
        server.start()
        servers.append(server)
        return server

    yield _start
    for server in servers:
        server.stop()


# Lifecycle ---------------------------------------------------------------------------------------------------


def test_start_returns_once_listening(running):
    server = running(streaming())
    assert server.is_running()
    assert server.port != 0
    assert get(server.port, "/cam").status == 200


def test_bind_error_is_raised_in_the_caller(running):
    taken = running(streaming())
    clash = Server("127.0.0.1", taken.port)
    with pytest.raises(OSError):
        clash.start()
    assert not clash.is_running()


def test_stop_disconnects_viewers_and_returns_quickly(running):
    stream = streaming()
    server = running(stream)
    viewers = [Viewer(server.port, "/cam") for _ in range(3)]
    for v in viewers:
        v.next_part()
    port = server.port
    thread = server._run.thread
    start = time.perf_counter()
    server.stop()
    assert time.perf_counter() - start < 2.0, "stop() must not wait out aiohttp's shutdown timeout"
    assert not server.is_running()
    for v in viewers:
        with pytest.raises((EOFError, ConnectionError, http.client.IncompleteRead)):
            for _ in range(100):
                v.next_part()
    # Nothing listens any more. Windows keeps retrying a refused connection for a while, so the timeout ends first.
    refused = (ConnectionRefusedError, TimeoutError) if sys.platform == "win32" else ConnectionRefusedError
    with pytest.raises(refused):
        socket.create_connection(("127.0.0.1", port), timeout=1)
    assert stream._viewer_count() == 0
    assert stream._fanouts == {}, "no fan-out may outlive its event loop"
    assert thread is not None
    assert not thread.is_alive(), "the server's own thread has ended"


def test_stop_is_harmless_when_not_running():
    Server("127.0.0.1", 0).stop()


def test_restart_after_stop(running):
    server = running(streaming())
    server.stop()
    server.start()
    assert get(server.port, "/cam").status == 200


def test_context_manager():
    with Server("127.0.0.1", 0) as server:
        server.add_stream(streaming())
        assert get(server.port, "/cam").status == 200
    assert not server.is_running()


def test_library_prints_nothing(running, capsys):
    server = running(streaming())
    server.stop()
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


# Streams while running ---------------------------------------------------------------------------


def test_add_and_remove_streams_while_running(running):
    server = running()
    assert get(server.port, "/late").status == 404
    late = streaming("late")
    server.add_stream(late)
    assert get(server.port, "/late").status == 200
    v = Viewer(server.port, "/late")
    v.next_part()
    server.remove_stream("late")
    with pytest.raises((EOFError, ConnectionError, http.client.IncompleteRead)):
        for _ in range(100):
            v.next_part()
    assert get(server.port, "/late").status == 404
    with pytest.raises(KeyError):
        server.remove_stream("late")


def test_remove_stream_takes_the_given_name_or_the_url_name():
    server = Server("127.0.0.1", 0)
    for name in ("Front Door", "front_door"):
        server.add_stream(Stream("Front Door"))
        server.remove_stream(name)
        assert server.streams == []
    server.add_stream(Stream("Front Door"))
    for name in ("front door", "FRONT DOOR", "Front_Door", "front-door"):
        with pytest.raises(KeyError):
            server.remove_stream(name)
    assert len(server.streams) == 1


def test_viewer_leaving_does_not_affect_others_on_the_same_server(running):
    server = running(streaming())
    stay = Viewer(server.port, "/cam")
    for _ in range(5):
        leave = Viewer(server.port, "/cam")
        leave.next_part()
        leave.close()
    for _ in range(10):
        stay.next_part()


# Hosts, names, index ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("host", [8080, None, ("127.0.0.1", 5), b"localhost", []])
def test_bad_host_types_are_rejected(host):
    with pytest.raises(TypeError, match="host"):
        Server(host)


def test_host_list_is_copied_not_changed():
    hosts = ["127.0.0.1", "0.0.0.0", "127.0.0.1"]
    Server(hosts, 0)
    assert hosts == ["127.0.0.1", "0.0.0.0", "127.0.0.1"]


@pytest.mark.parametrize("write_timeout", [0, -1, float("inf"), float("nan")])
def test_write_timeout_must_be_a_finite_positive_number(write_timeout):
    with pytest.raises(ValueError, match="write_timeout"):
        Server("127.0.0.1", 0, write_timeout=write_timeout)


def test_wildcard_binds_directly():
    with Server("0.0.0.0", 0) as server:
        server.add_stream(streaming())
        assert get(server.port, "/cam").status == 200
        assert "http://localhost:" in server.urls()[0]


@pytest.mark.parametrize("name", ["a/b", "{x}", "", "x" * 65, "a.b", "café", "a?b"])
def test_unsafe_stream_names_are_rejected(name):
    with pytest.raises(ValueError, match="stream name"):
        Stream(name)


def test_stream_name_must_be_a_string():
    with pytest.raises(TypeError):
        Stream(42)  # type: ignore[ty:invalid-argument-type]


def test_index_links_are_relative_and_escaped(running):
    server = running(streaming("front_door"), streaming("b-2"))
    response = get(server.port, "/")
    page = response.read().decode()
    assert "<a href='/b-2'>/b-2</a>" in page
    assert "<a href='/front_door'>/front_door</a>" in page
    assert "http://" not in page
    assert response.getheader("Content-Security-Policy", "").startswith("default-src 'none'")
    assert response.getheader("X-Content-Type-Options") == "nosniff"


def test_mjpegserver_is_a_deprecated_alias():
    with pytest.warns(DeprecationWarning, match="use Server"):
        server = MjpegServer("127.0.0.1", 0)
    assert isinstance(server, Server)


def test_server_itself_does_not_warn():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Server("127.0.0.1", 0)


def test_free_port_helper_still_usable():
    port = free_port()
    with Server("127.0.0.1", port) as server:
        assert server.port == port


# Lifecycle races -------------------------------------------------------


@pytest.fixture
def slow_bind(monkeypatch):
    """Make every site take `delay` seconds to start listening."""
    from aiohttp import web

    real_start = web.TCPSite.start
    delay = {"s": 0.3}

    async def slow_start(self):
        await asyncio.sleep(delay["s"])
        await real_start(self)

    monkeypatch.setattr(web.TCPSite, "start", slow_start)
    return delay


def test_stop_during_start_is_not_lost(slow_bind):
    server = Server("127.0.0.1", 0)
    server.add_stream(streaming())
    starter = threading.Thread(target=server.start)
    starter.start()
    time.sleep(0.05)  # start() is waiting for the slow bind
    begin = time.perf_counter()
    server.stop()
    assert time.perf_counter() - begin < 2.0, "stop() must not wait out its timeout"
    starter.join(5)
    assert not starter.is_alive()
    assert not server.is_running()
    assert server._run is None
    server.start()  # and it can start normally afterwards
    try:
        assert get(server.port, "/cam").status == 200
    finally:
        server.stop()


def test_start_timeout_is_honoured_and_leaks_nothing(slow_bind):
    slow_bind["s"] = 1.0
    server = Server("127.0.0.1", 0)
    begin = time.perf_counter()
    with pytest.raises(TimeoutError):
        server.start(timeout=0.2)
    abandoned = [t for t in threading.enumerate() if t.name == "mjpeg-server"][-1]
    assert time.perf_counter() - begin < 1.0
    assert not server.is_running()
    time.sleep(1.5)  # the abandoned attempt finishes binding, notices the stop, and ends
    assert not abandoned.is_alive(), "the abandoned start ended by itself"
    slow_bind["s"] = 0
    server.start()
    try:
        assert server.is_running()
    finally:
        server.stop()


def test_concurrent_starts_share_one_server(slow_bind):
    server = Server("127.0.0.1", 0)
    server.add_stream(streaming())
    results = []

    def start():
        server.start()
        results.append(get(server.port, "/cam").status)

    threads = [threading.Thread(target=start) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    try:
        assert results == [200, 200, 200], "every caller returns only once the server is listening"
    finally:
        server.stop()


def test_head_on_a_stream_is_not_allowed(running):
    stream = streaming()
    server = running(stream)
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    conn.request("HEAD", "/cam")
    assert conn.getresponse().status == 405
    assert stream._viewer_count() == 0


def test_bad_host_port_is_a_bad_request(running, caplog):
    server = running(streaming())
    with caplog.at_level(logging.ERROR):
        assert get(server.port, "/", {"Host": "localhost:99999"}).status == 400
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_a_joining_callers_timeout_does_not_cancel_the_start(slow_bind):
    slow_bind["s"] = 0.5
    server = Server("127.0.0.1", 0)
    first = threading.Thread(target=server.start)
    first.start()
    time.sleep(0.05)
    with pytest.raises(TimeoutError):
        server.start(timeout=0.05)  # joins the running start, gives up waiting
    first.join(5)
    try:
        assert server.is_running(), "the first caller's start must not be cancelled"
    finally:
        server.stop()


def test_retry_on_the_same_port_after_an_abandoned_start(slow_bind):
    port = free_port()
    slow_bind["s"] = 0.6
    server = Server("127.0.0.1", port)
    with pytest.raises(TimeoutError):
        server.start(timeout=0.1)
    server.stop()  # joins the abandoned run, which is still tracked
    slow_bind["s"] = 0
    server.start()
    try:
        assert server.is_running()
        assert server.port == port
    finally:
        server.stop()


def test_restart_after_a_stop_that_timed_out(slow_bind):
    slow_bind["s"] = 0.5
    server = Server("127.0.0.1", 0)
    starter = threading.Thread(target=server.start)
    starter.start()
    time.sleep(0.05)
    server.stop(timeout=0.01)  # gives up before the run has ended
    starter.join(5)
    time.sleep(0.8)  # the run ends by itself
    slow_bind["s"] = 0
    server.start()
    try:
        assert server.is_running()
    finally:
        server.stop()


def test_viewer_registry_drops_streams_without_viewers(running):
    stream = streaming()
    server = running(stream)
    v = Viewer(server.port, "/cam")
    v.next_part()
    assert stream in server._run.viewers
    v.close()
    deadline = time.perf_counter() + 3
    while time.perf_counter() < deadline and stream in server._run.viewers:
        time.sleep(0.05)
    assert stream not in server._run.viewers


def test_a_joiner_of_an_abandoned_start_raises(slow_bind):
    slow_bind["s"] = 0.5
    server = Server("127.0.0.1", 0)
    outcome = {}

    def join():
        try:
            server.start(timeout=5)
            outcome["result"] = "returned"
        except RuntimeError as exc:
            outcome["result"] = str(exc)

    starter_error = {}

    def start():
        try:
            server.start(timeout=0.1)
        except TimeoutError:
            starter_error["timeout"] = True

    a = threading.Thread(target=start)
    a.start()
    time.sleep(0.02)
    b = threading.Thread(target=join)
    b.start()
    a.join(5)
    b.join(5)
    server.stop()
    assert starter_error == {"timeout": True}
    assert "stopped or abandoned" in outcome["result"]


def test_rejected_viewer_leaves_no_registry_entry():
    with Server("127.0.0.1", 0, max_viewers=1) as server:
        server.add_stream(streaming("a"))
        server.add_stream(streaming("b"))
        holding = Viewer(server.port, "/a")
        holding.next_part()
        assert get(server.port, "/b").status == 503
        assert server._run is not None
        assert [s.name for s in server._run.viewers] == ["a"]
