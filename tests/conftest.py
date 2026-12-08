"""Fixtures shared by all tests.

The contract tests in tests/contract also run against the 2024.2.8 release, so these fixtures use only the API both
versions share. Servers are never stopped, because 2024.2.8's stop() raises SystemExit in the caller. Each test uses
its own port, and the server thread is a daemon.
"""

import pytest

from mjpeg_streamer import Stream

try:  # 2024.2.8 has only MjpegServer
    from mjpeg_streamer import Server
except ImportError:
    from mjpeg_streamer import MjpegServer as Server
from tests.helpers import Viewer, free_port, wait_for_port


@pytest.fixture(autouse=True)
def quick_repeats(monkeypatch):
    """Repeat still frames every 0.2 s instead of every second, so tests that read several parts stay fast.

    Tests of the repeat itself set the real value. 2024.2.8 has no such setting.
    """
    try:
        import mjpeg_streamer.stream as stream_module
    except ImportError:
        return
    monkeypatch.setattr(stream_module, "_REPEAT_AFTER", 0.2, raising=False)


@pytest.fixture
def serve():
    """Start a server for the given streams on a free loopback port and return the port."""

    def _serve(*streams: Stream) -> int:
        port = free_port()
        server = Server("127.0.0.1", port)
        for stream in streams:
            server.add_stream(stream)
        server.start()
        wait_for_port(port)
        return port

    return _serve


@pytest.fixture
def viewer():
    opened = []

    def _viewer(port: int, path: str) -> Viewer:
        v = Viewer(port, path)
        opened.append(v)
        return v

    yield _viewer
    for v in opened:
        v.close()
