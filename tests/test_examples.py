"""Every script in examples/ runs against a synthetic camera, and every stream it creates is served.

cv2.VideoCapture yields generated frames, and each port that an example asks for maps to a free one. Once the
example's own loop has read a few frames, or the managed example waits for Enter, the test fetches every stream
of every server over HTTP. Then the camera reports no more frames, or Enter is pressed, which ends the example.
The example must have stopped its servers by then.
"""

import builtins
import re
import runpy
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import mjpeg_streamer
import mjpeg_streamer.stream as stream_module
from tests.helpers import Viewer, free_port

EXAMPLES = sorted((Path(__file__).parent.parent / "examples").glob("*.py"))


class FakeCamera:
    @staticmethod
    def on_main_thread_frames(frames: int) -> bool:
        """Called with the frame count when the example's own loop reads on the main thread. Each test replaces it."""
        return True

    def __init__(self, source) -> None:
        self.frames = 0

    def isOpened(self) -> bool:
        return True

    def read(self):
        time.sleep(1 / 60)
        self.frames += 1
        if threading.current_thread() is threading.main_thread() and not FakeCamera.on_main_thread_frames(self.frames):
            return False, None  # the camera "ends", so the example's loop stops
        frame = np.zeros((480, 640, 3), np.uint8)
        frame[:, :, 1] = self.frames % 256
        return True, frame

    def grab(self) -> bool:
        return True

    def get(self, prop) -> float:
        return 0.0

    def set(self, prop, value) -> bool:
        return False

    def release(self) -> None:
        pass


@pytest.mark.parametrize("path", EXAMPLES, ids=[p.stem for p in EXAMPLES])
def test_example_serves_every_stream_it_creates(path, monkeypatch):
    servers: list[mjpeg_streamer.Server] = []
    created: list[mjpeg_streamer.Stream] = []
    ports: dict[int, int] = {}
    checked: list[str] = []

    class TestServer(mjpeg_streamer.Server):
        def __init__(self, host="localhost", port=8080, **kwargs) -> None:
            super().__init__(host, ports.setdefault(port, free_port()), **kwargs)
            servers.append(self)

    stream_init = stream_module.Stream.__init__

    def record_stream(self, *args, **kwargs) -> None:
        stream_init(self, *args, **kwargs)
        created.append(self)

    def check_and_quit() -> None:
        assert servers, "the example started no server"
        served = {id(s) for server in servers for s in server.streams}
        missing = [s.name for s in created if id(s) not in served]
        assert not missing, f"streams created but never served: {missing}"
        for server in servers:
            assert server.is_running()
            for stream in server.streams:
                viewer = Viewer(server.port, f"/{stream.name}")
                assert viewer.next_part()["body"].startswith(b"\xff\xd8"), "a JPEG"
                viewer.conn.close()
                checked.append(stream.name)

    def keep_reading(frames: int) -> bool:
        if frames < 10:  # let a few frames through first
            return True
        if not checked:
            check_and_quit()
        return False

    def enter(prompt: str = "") -> str:
        time.sleep(0.3)  # let the capture thread deliver a frame
        check_and_quit()
        return ""

    monkeypatch.setattr(mjpeg_streamer, "Server", TestServer)
    monkeypatch.setattr(stream_module.Stream, "__init__", record_stream)
    monkeypatch.setattr(cv2, "VideoCapture", FakeCamera)
    monkeypatch.setattr(FakeCamera, "on_main_thread_frames", staticmethod(keep_reading))
    monkeypatch.setattr(builtins, "input", enter)

    runpy.run_path(str(path), run_name="__main__")

    assert checked, "the example never read frames or waited for Enter, so nothing was checked"
    assert not any(server.is_running() for server in servers), "every server is stopped at the end"


ROOT = Path(__file__).parent.parent
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


@pytest.mark.parametrize("doc", DOCS, ids=[str(d.relative_to(ROOT)) for d in DOCS])
def test_python_snippets_in_the_docs_compile(doc):
    text = doc.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, re.DOTALL)
    for number, block in enumerate(blocks, 1):
        compile(block, f"{doc} python block {number}", "exec")
