"""ManagedStream's capture thread, reconnects, file pacing and on-demand modes."""

import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Any

import cv2
import numpy as np
import pytest

import mjpeg_streamer.managed as managed_module
from mjpeg_streamer import ManagedStream, Server
from tests.helpers import Viewer


class FakeCapture:
    """Stand-in for cv2.VideoCapture that counts opens, reads, grabs and releases."""

    def __init__(self, behaviour: dict[str, Any]) -> None:
        self.behaviour = behaviour
        self.reads = 0
        self.grabs = 0
        self.released = False
        self.props: dict[int, float] = {}

    def isOpened(self) -> bool:
        return bool(self.behaviour.get("open_ok", True))

    def read(self):
        gate = self.behaviour.get("gate")
        if gate is not None:
            gate.wait()
        time.sleep(0.005)  # a camera delivering about 200 frames per second
        self.reads += 1
        if "error" in self.behaviour:
            raise self.behaviour["error"]
        if self.reads > self.behaviour.get("fail_after", 10**9):
            return False, None
        if self.behaviour.get("depth"):
            return True, np.full((48, 64), 1000 + self.reads, np.uint16)
        return True, np.full((48, 64, 3), self.reads % 255, np.uint8)

    def grab(self) -> bool:
        self.grabs += 1
        return True

    def get(self, prop) -> float:
        return float(self.behaviour.get("props", {}).get(prop, 0.0))

    def set(self, prop, value) -> bool:
        self.props[prop] = value
        return True

    def release(self) -> None:
        self.released = True


@pytest.fixture
def fake_cv2(monkeypatch):
    opened: list[FakeCapture] = []
    behaviour: dict[str, Any] = {}

    def video_capture(source):
        capture = FakeCapture(behaviour)
        opened.append(capture)
        return capture

    monkeypatch.setattr(managed_module.cv2, "VideoCapture", video_capture)
    return opened, behaviour


def wait_for(condition: Callable[[], object], timeout: float = 3.0) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return bool(condition())


def total_reads(opened) -> int:
    return sum(c.reads for c in opened)


def set_viewers(monkeypatch, stream: ManagedStream, viewers: int) -> None:
    monkeypatch.setattr(stream, "_viewer_count", lambda: viewers)
    stream._viewers_changed()


# Modes ------------------------------------------------------------------------------------------------------


def test_always_reads_without_viewers(fake_cv2):
    opened, _ = fake_cv2
    with ManagedStream("cam", 0, mode="always"):
        assert wait_for(lambda: total_reads(opened) > 10)
    assert opened[0].released


def test_fast_on_demand_opens_at_start_and_reads_only_while_watched(fake_cv2, monkeypatch):
    opened, _ = fake_cv2
    with ManagedStream("cam", 0, mode="fast-on-demand", warmup_frames=2) as stream:
        assert wait_for(lambda: len(opened) == 1), "the source opens right away"
        time.sleep(0.2)
        idle_reads = total_reads(opened)
        assert idle_reads <= 1, "at most one frame is read before anyone watches"
        set_viewers(monkeypatch, stream, 1)
        assert wait_for(lambda: total_reads(opened) > idle_reads + 10)
        assert opened[0].grabs >= 2, "frames buffered while idle are dropped on resume"
        set_viewers(monkeypatch, stream, 0)
        time.sleep(0.1)
        settled = total_reads(opened)
        time.sleep(0.2)
        assert total_reads(opened) <= settled + 1
        assert len(opened) == 1
        assert not opened[0].released, "fast-on-demand keeps the source open"


def test_full_on_demand_opens_with_viewers_and_closes_after_grace(fake_cv2, monkeypatch):
    opened, _ = fake_cv2
    with ManagedStream("cam", 0, mode="full-on-demand", grace=0.2) as stream:
        time.sleep(0.2)
        assert opened == [], "nothing is opened while nobody watches"
        set_viewers(monkeypatch, stream, 1)
        assert wait_for(lambda: len(opened) == 1 and opened[0].reads > 5)
        set_viewers(monkeypatch, stream, 0)
        assert wait_for(lambda: opened[0].released), "closed after the grace period"
        assert stream._frame is not None, "viewers keep seeing the last frame"
        set_viewers(monkeypatch, stream, 1)
        assert wait_for(lambda: len(opened) == 2 and opened[1].reads > 5), "reopened when a viewer returns"


def test_a_late_viewer_notification_cannot_stop_capture(fake_cv2):
    opened, _ = fake_cv2
    with ManagedStream("cam", 0, mode="full-on-demand", grace=0.1) as stream, Server("127.0.0.1", 0) as server:
        server.add_stream(stream)
        v = Viewer(server.port, "/cam")
        v.next_part()
        assert wait_for(lambda: len(opened) == 1)
        stream._viewers_changed()  # as from a viewer that left another server's loop just before this one joined
        time.sleep(0.3)
        assert not opened[0].released
        v.close()


def test_start_raises_while_a_timed_out_stop_is_still_running(fake_cv2):
    opened, behaviour = fake_cv2
    gate = threading.Event()
    behaviour["gate"] = gate
    stream = ManagedStream("cam", 0)
    stream.start()
    assert wait_for(lambda: len(opened) == 1)
    stream.stop(timeout=0.1)
    with pytest.raises(RuntimeError, match="still stopping"):
        stream.start()
    gate.set()
    stream.stop()
    stream.start()
    assert wait_for(lambda: len(opened) == 2), "a finished stop lets the stream start again"
    stream.stop()


def test_frames_that_cannot_be_streamed_release_the_source_with_an_error(fake_cv2, caplog):
    opened, behaviour = fake_cv2
    behaviour["depth"] = True
    with caplog.at_level(logging.ERROR, logger="mjpeg_streamer"), ManagedStream("depth", 0):
        assert wait_for(lambda: len(opened) == 1 and opened[0].released)
        reads = opened[0].reads
        time.sleep(0.2)
        assert opened[0].reads == reads
        assert len(opened) == 1, "the source is not reopened"
    assert "uint16" in caplog.text
    assert "set_frame()" in caplog.text


def test_an_unexpected_error_in_the_capture_thread_is_logged(fake_cv2, caplog):
    opened, behaviour = fake_cv2
    behaviour["error"] = RuntimeError("driver crashed")
    stream = ManagedStream("cam", 0)
    with caplog.at_level(logging.ERROR, logger="mjpeg_streamer"):
        stream.start()
        assert wait_for(lambda: stream._capture is not None and not stream._capture.is_alive())
    assert "driver crashed" in caplog.text
    assert opened[0].released
    del behaviour["error"]
    stream.start()
    assert wait_for(lambda: total_reads(opened) > 5), "the stream can start again"
    stream.stop()


def test_full_on_demand_keeps_the_source_if_a_viewer_returns_within_grace(fake_cv2, monkeypatch):
    opened, _ = fake_cv2
    with ManagedStream("cam", 0, mode="full-on-demand", grace=1.0) as stream:
        set_viewers(monkeypatch, stream, 1)
        assert wait_for(lambda: len(opened) == 1)
        set_viewers(monkeypatch, stream, 0)
        time.sleep(0.2)
        set_viewers(monkeypatch, stream, 1)
        time.sleep(0.3)
        assert len(opened) == 1
        assert not opened[0].released


# Failures ---------------------------------------------------------------------------------------------------


def test_lost_live_source_reconnects(fake_cv2):
    opened, behaviour = fake_cv2
    behaviour["fail_after"] = 5
    with ManagedStream("cam", 0):
        assert wait_for(lambda: len(opened) >= 2), "a new capture is opened after the old one fails"
        assert opened[0].released


def test_a_source_that_cannot_reopen_keeps_its_last_frame(fake_cv2):
    opened, behaviour = fake_cv2
    behaviour["fail_after"] = 5
    with ManagedStream("cam", 0) as stream:
        assert wait_for(lambda: stream._frame is not None)
        behaviour["open_ok"] = False  # unplugged, so reopening fails
        assert wait_for(lambda: len(opened) >= 2), "a reopen was attempted"
        assert stream._frame is not None, "viewers keep seeing the last frame"


def test_unopenable_source_retries_with_back_off(fake_cv2, caplog):
    opened, behaviour = fake_cv2
    behaviour["open_ok"] = False
    with (
        caplog.at_level(logging.DEBUG, logger="mjpeg_streamer.managed"),
        ManagedStream("cam", "rtsp://camera.invalid/live") as stream,
    ):
        time.sleep(1.7)  # attempts at about 0, 0.5 and 1.5 s
        stream.stop()
    assert 2 <= len(opened) <= 4
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, "the first failure warns, retries stay quiet"


def test_unreadable_source_backs_off(fake_cv2, caplog):
    opened, behaviour = fake_cv2
    behaviour["fail_after"] = 0  # opens, but every read fails, like a camera busy in another app
    with caplog.at_level(logging.DEBUG, logger="mjpeg_streamer.managed"), ManagedStream("cam", 0) as stream:
        time.sleep(1.7)  # attempts at about 0, 0.5 and 1.5 s
        stream.stop()
    assert 2 <= len(opened) <= 4
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, "the first loss warns, retries stay quiet"


def test_logs_never_show_credentials(fake_cv2, caplog):
    _, behaviour = fake_cv2
    behaviour["open_ok"] = False
    with (
        caplog.at_level(logging.DEBUG, logger="mjpeg_streamer.managed"),
        ManagedStream("cam", "rtsp://admin:hunter2@camera.invalid/live?token=abc"),
    ):
        time.sleep(0.2)
    assert "camera.invalid/live" in caplog.text
    assert "hunter2" not in caplog.text
    assert "abc" not in caplog.text


def test_only_existing_files_count_as_files(tmp_path):
    clip = tmp_path / "clip.avi"
    clip.write_bytes(b"")
    assert ManagedStream("f", str(clip)).is_file
    assert not ManagedStream("d", "/dev/video0").is_file
    assert not ManagedStream("g", "v4l2src ! videoconvert ! appsink").is_file
    assert not ManagedStream("u", "rtsp://camera/live").is_file
    assert not ManagedStream("c", 0).is_file


def test_unreadable_looping_file_does_not_spin(fake_cv2, tmp_path):
    opened, behaviour = fake_cv2
    behaviour["fail_after"] = 3  # every read after the third fails, even after a rewind
    clip = tmp_path / "clip.avi"
    clip.write_bytes(b"")
    with ManagedStream("clip", str(clip), loop=True):
        time.sleep(0.3)
    assert total_reads(opened) == 5, "three frames, one failed read, one rewind, then the end"


def test_cameras_capture_at_the_stream_size(fake_cv2):
    opened, _ = fake_cv2
    with ManagedStream("cam", 0, size=(640, 480)):
        assert wait_for(lambda: opened)
    assert opened[0].props == {cv2.CAP_PROP_FRAME_WIDTH: 640, cv2.CAP_PROP_FRAME_HEIGHT: 480}


def test_urls_and_unsized_cameras_keep_their_own_size(fake_cv2):
    opened, _ = fake_cv2
    with ManagedStream("url", "rtsp://camera/live", size=(640, 480)), ManagedStream("native", 0):
        assert wait_for(lambda: len(opened) == 2)
    assert all(not capture.props for capture in opened)


def test_stop_is_prompt_while_idle(fake_cv2):
    stream = ManagedStream("cam", 0, mode="full-on-demand")
    stream.start()
    time.sleep(0.1)
    begin = time.perf_counter()
    stream.stop()
    assert time.perf_counter() - begin < 0.5
    assert stream._capture is not None
    assert not stream._capture.is_alive()


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"source": 0, "mode": "sometimes"}, ValueError),
        ({"source": -1}, ValueError),
        ({"source": ""}, ValueError),
        ({"source": 1.5}, TypeError),
        ({"source": True}, TypeError),
        ({"source": 0, "grace": -1}, ValueError),
        ({"source": 0, "grace": float("inf")}, ValueError),
        ({"source": 0, "grace": float("nan")}, ValueError),
        ({"source": 0, "grace": 1e10}, ValueError),
        ({"source": 0, "warmup_frames": -1}, ValueError),
    ],
)
def test_invalid_arguments(kwargs, error):
    with pytest.raises(error):
        ManagedStream("cam", **kwargs)


# Files with real OpenCV ----------------------------------------------------------------------------------------


def write_video(path, frames: int, fps: float) -> str:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (64, 48))
    assert writer.isOpened()
    for i in range(frames):
        writer.write(np.full((48, 64, 3), (i * 9) % 255, np.uint8))
    writer.release()
    return str(path)


def test_a_file_created_after_the_stream_plays_as_a_file(tmp_path, caplog):
    path = tmp_path / "late.avi"
    stream = ManagedStream("late", str(path))
    assert not stream.is_file
    with caplog.at_level(logging.INFO, logger="mjpeg_streamer"), stream:
        time.sleep(0.2)
        os.replace(write_video(tmp_path / "writing.avi", frames=10, fps=20), path)
        assert wait_for(lambda: "ended; showing its last frame" in caplog.text, timeout=10)
        assert stream.is_file
    assert "reconnecting" not in caplog.text


@pytest.mark.parametrize("header_fps", [float("inf"), float("nan"), 90000.0])
def test_a_broken_file_frame_rate_falls_back_to_the_stream_fps(fake_cv2, tmp_path, header_fps):
    opened, behaviour = fake_cv2
    behaviour["props"] = {cv2.CAP_PROP_FPS: header_fps}
    path = tmp_path / "broken.avi"
    path.write_bytes(b"")
    with ManagedStream("clip", str(path), fps=10):
        assert wait_for(lambda: len(opened) == 1)
        time.sleep(0.5)
        reads = total_reads(opened)
    assert 2 <= reads <= 20, f"{reads} reads in 0.5 s at fps=10"


class Counting(ManagedStream):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.frames = 0

    def set_frame(self, frame) -> None:
        self.frames += 1
        super().set_frame(frame)


def test_file_plays_at_its_own_frame_rate(tmp_path):
    path = write_video(tmp_path / "clip.avi", frames=60, fps=15)
    with Counting("clip", path) as stream:
        time.sleep(1.0)
        played = stream.frames
    # Too many means the file plays faster than its own rate; a busy runner can only make it fewer.
    assert 8 <= played <= 19, f"{played} frames in 1 s from a 15 fps file"


def test_file_loops_only_when_asked(tmp_path):
    path = write_video(tmp_path / "short.avi", frames=6, fps=30)
    with Counting("once", path) as once, Counting("looped", path, loop=True) as looped:
        time.sleep(0.8)
    assert once.frames == 6
    assert looped.frames > 15


def test_full_on_demand_end_to_end(tmp_path):
    path = write_video(tmp_path / "clip.avi", frames=300, fps=30)
    stream = ManagedStream("clip", path, mode="full-on-demand", grace=0.2, loop=True)
    with stream, Server("127.0.0.1", 0) as server:
        server.add_stream(stream)
        v = Viewer(server.port, "/clip")
        bodies = {v.next_part()["body"] for _ in range(15)}
        assert len(bodies) > 1, "the viewer sees the file playing"
        v.close()
        assert wait_for(lambda: stream._viewer_count() == 0)
        thread = stream._capture
        assert thread is not None and thread.is_alive()


def test_viewer_hook_runs_outside_the_stream_lock():
    seen = []

    class Probe(ManagedStream):
        def _viewers_changed(self) -> None:
            seen.append(self._lock.locked())
            super()._viewers_changed()

    stream = Probe("probe", 0, mode="full-on-demand")
    stream.set_frame(np.zeros((48, 64, 3), np.uint8))
    with Server("127.0.0.1", 0) as server:
        server.add_stream(stream)
        v = Viewer(server.port, "/probe")
        v.next_part()
        v.close()
        assert wait_for(lambda: len(seen) >= 2)
    assert seen and not any(seen)


def test_capture_threads_are_daemons(fake_cv2):
    with ManagedStream("cam", 0) as stream:
        assert stream._capture is not None
        assert stream._capture.daemon
        assert any(t is stream._capture for t in threading.enumerate())
