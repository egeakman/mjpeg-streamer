"""Streams that read their own camera, video file or network stream."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import TypeVar
from urllib.parse import unquote, urlsplit

from ._cv2 import cv2
from .stream import Stream

__all__ = ["ManagedStream"]

log: logging.Logger = logging.getLogger(__name__)

_M = TypeVar("_M", bound="ManagedStream")

MODES = ("always", "fast-on-demand", "full-on-demand")
_RETRY_MIN, _RETRY_MAX = 0.5, 10.0
_USERINFO = re.compile(r"://[^/\s]*@")  # up to the last "@", so a password containing "@" is removed whole
_SECRET_PROPERTY = re.compile(r"""(?i)\b(user-?pw|user-?id|passw(?:or)?d|pwd|token|key)=("[^"]*"|'[^']*'|\S+)""")
_URL_QUERY = re.compile(r"(://[^\s\"'?#]*)[?#][^\s\"']*")


def _is_local_file(source: int | str) -> bool:
    return isinstance(source, str) and "://" not in source and os.path.isfile(source)


def safe_source(source: int | str) -> str:
    """Return `source` without credentials, for stream names and logs.

    URLs lose their user, password, query and fragment, and any path that holds parameters, because some
    cameras put `user=...&password=...` there.
    """
    if not (isinstance(source, str) and "://" in source):
        return str(source)
    parts = urlsplit(source)
    if not parts.netloc:  # a GStreamer pipeline or similar with a URL inside
        return _SECRET_PROPERTY.sub(r"\1=***", _URL_QUERY.sub(r"\1", _USERINFO.sub("://", source)))
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        port = ""
    path = "" if "=" in unquote(parts.path) else parts.path
    return f"{parts.scheme}://{parts.hostname or ''}{port}{path}"


class ManagedStream(Stream):
    """A `Stream` that reads its own frames from a camera, video file or network stream.

    A background thread reads the source with OpenCV. Cameras and network streams reconnect with back-off
    after errors. Local video files play at their own frame rate. Remote video files and image sequences play as
    fast as they decode and start over when they end. If a source gives frames that are not 8-bit images, such as
    a depth camera, the stream closes it and logs an error.

    | `mode` | Source | Read |
    |---|---|---|
    | `"always"` | open | all the time |
    | `"fast-on-demand"` | open | only while someone watches |
    | `"full-on-demand"` | opened for the first viewer, closed `grace` s after the last | only while someone watches |

    Call `start()` to begin capturing and `stop()` to release the source, or use it as a context manager.

    Args:
        name: As for `Stream`.
        source: Camera index, video file path, device path, or any URL or pipeline OpenCV can open.
        size: As for `Stream`. Cameras are also asked to capture at this size.
        quality: As for `Stream`.
        fps: As for `Stream`.
        mode: `"always"`, `"fast-on-demand"` or `"full-on-demand"`.
        loop: Restart a local video file from the beginning when it ends.
        grace: Seconds without viewers before `"full-on-demand"` closes the source.
        warmup_frames: Frames dropped after a live source opens or resumes.

    Raises:
        TypeError: An argument has the wrong type.
        ValueError: An argument is out of range.
    """

    def __init__(
        self,
        name: str,
        source: int | str,
        *,
        size: tuple[int, int] | None = None,
        quality: int = 50,
        fps: float = 30,
        mode: str = "always",
        loop: bool = False,
        grace: float = 5.0,
        warmup_frames: int = 2,
    ) -> None:
        super().__init__(name, size=size, quality=quality, fps=fps)
        if isinstance(source, bool) or not isinstance(source, (int, str)):
            raise TypeError(f"source must be a camera index or a path/URL string, got {source!r}")
        if (isinstance(source, int) and source < 0) or (isinstance(source, str) and not source):
            raise ValueError(f"source must be a camera index >= 0 or a non-empty string, got {source!r}")
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}, got {mode!r}")
        if not isinstance(grace, (int, float)) or isinstance(grace, bool) or not 0 <= grace <= threading.TIMEOUT_MAX:
            raise ValueError(f"grace must be between 0 and {threading.TIMEOUT_MAX:.0f} seconds, got {grace!r}")
        if not isinstance(warmup_frames, int) or isinstance(warmup_frames, bool) or warmup_frames < 0:
            raise ValueError(f"warmup_frames must be an int >= 0, got {warmup_frames!r}")
        self._source = source
        self._shown = safe_source(source)
        self._is_file = _is_local_file(source)
        self._is_camera = isinstance(source, int) or source.startswith("/dev/")
        self._mode = mode
        self._loop = bool(loop)
        self._grace = float(grace)
        self._warmup = warmup_frames
        self._cond = threading.Condition()
        self._demand = 0  # viewers (cond)
        self._stopping = False  # (cond)
        self._capture: threading.Thread | None = None  # (cond)

    @property
    def source(self) -> int | str:
        return self._source

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def is_file(self) -> bool:
        """Whether the source is a local video file, which plays at its own frame rate.

        The stream checks this each time it opens the source.
        """
        return self._is_file

    def start(self) -> None:
        """Start the capture thread. Does nothing if it is running.

        Raises:
            RuntimeError: An earlier `stop()` has not finished, for example because a blocked read has not returned.
        """
        with self._cond:
            if self._capture is not None and self._capture.is_alive():
                if self._stopping:
                    raise RuntimeError("the stream is still stopping; call stop() again before starting it")
                return
            self._stopping = False
            self._capture = threading.Thread(target=self._capture_loop, name=f"mjpeg-capture:{self.name}", daemon=True)
            self._capture.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Stop capturing and release the source.

        Args:
            timeout: Seconds to wait for a blocked read to return.
        """
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
            thread = self._capture
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
            if thread.is_alive():
                log.warning("Stream %r: the source did not release within %s s", self.name, timeout)

    def __enter__(self: _M) -> _M:  # noqa: PYI019 - typing.Self needs Python 3.11
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    def _viewers_changed(self) -> None:
        # Servers on different event loops report viewer changes after they release the stream lock, so the reports
        # can arrive out of order. Reading the current count makes the last report correct. This takes the stream
        # lock inside _cond, so code that holds the stream lock must never wait for _cond.
        with self._cond:
            self._demand = self._viewer_count()
            self._cond.notify_all()

    def _wanted(self) -> bool:
        return self._mode == "always" or self._demand > 0

    def _wait(self, seconds: float) -> bool:
        """Sleep up to `seconds` and return whether a stop was requested."""
        with self._cond:
            return self._cond.wait_for(lambda: self._stopping, timeout=seconds)

    def _wait_until_wanted(self, capture: cv2.VideoCapture | None) -> tuple[bool, cv2.VideoCapture | None, bool]:
        """Block until frames are wanted. Returns (keep going, capture, resumed after an idle period)."""
        resumed = False
        while True:
            with self._cond:
                if self._stopping:
                    return False, capture, resumed
                if self._wanted() or (capture is None and self._mode == "fast-on-demand"):
                    return True, capture, resumed  # fast-on-demand opens right away and then idles open
                resumed = True
                if capture is not None and self._mode == "full-on-demand":
                    if self._cond.wait_for(lambda: self._stopping or self._wanted(), timeout=self._grace):
                        continue
                    release = True  # nobody came back within the grace period
                else:
                    self._cond.wait_for(lambda: self._stopping or self._wanted())
                    continue
            if release:
                capture.release()
                capture = None
                log.info("Stream %r: no viewers for %s s; source closed", self.name, self._grace)

    def _open(self) -> cv2.VideoCapture | None:
        self._is_file = _is_local_file(self._source)
        capture = cv2.VideoCapture(self._source)
        if not capture.isOpened():
            capture.release()
            return None
        size = self.size
        if size is not None and self._is_camera:
            # Cameras often open at their largest mode. Capturing at the stream's size is much cheaper; the camera picks
            # its nearest mode and frames are resized anyway.
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
        return capture

    def _capture_loop(self) -> None:
        capture: cv2.VideoCapture | None = None
        delay = _RETRY_MIN
        failures = 0
        frame_interval = 0.0
        next_frame_at = 0.0
        rewound = False  # no frame read since the last rewind
        try:
            while True:
                keep_going, capture, resumed = self._wait_until_wanted(capture)
                if not keep_going:
                    return
                if capture is None:
                    capture = self._open()
                    if capture is None:
                        failures += 1
                        log.log(
                            logging.WARNING if failures == 1 else logging.DEBUG,
                            "Stream %r: cannot open %r; retrying in %.1f s",
                            self.name,
                            self._shown,
                            delay,
                        )
                        if self._wait(delay):
                            return
                        delay = min(delay * 2, _RETRY_MAX)
                        continue
                    if failures:
                        log.info("Stream %r: source opened after %d failed attempts", self.name, failures)
                    failures, resumed = 0, True
                    native_fps = capture.get(cv2.CAP_PROP_FPS) if self.is_file else 0
                    # A broken header can report 0, NaN, infinity or a clock rate such as 90000 as the frame rate.
                    frame_interval = 1 / native_fps if 0 < native_fps <= 1000 else 1 / self.fps
                    next_frame_at = time.monotonic()
                    rewound = False
                if resumed and not self.is_file:
                    for _ in range(self._warmup):  # stale buffered frames, or a camera still adjusting
                        capture.grab()
                ok, frame = capture.read()
                if not ok or frame is None:
                    if self.is_file:
                        if self._loop and not rewound and capture.set(cv2.CAP_PROP_POS_FRAMES, 0):
                            rewound = True  # a read failing right after this is the end, not a loop
                            continue
                        log.info("Stream %r: %r ended; showing its last frame", self.name, self._shown)
                        with self._cond:
                            self._cond.wait_for(lambda: self._stopping)
                        return
                    # Opened but unreadable, like a camera busy in another app. Back off as after a failed open.
                    log.log(
                        logging.WARNING if delay == _RETRY_MIN else logging.DEBUG,
                        "Stream %r: lost %r; reconnecting in %.1f s",
                        self.name,
                        self._shown,
                        delay,
                    )
                    capture.release()
                    capture = None
                    if self._wait(delay):
                        return
                    delay = min(delay * 2, _RETRY_MAX)
                    continue
                delay = _RETRY_MIN  # the source works again
                rewound = False
                try:
                    self.set_frame(frame)
                except ValueError as exc:  # for example the 16-bit frames of a depth camera
                    log.error(
                        "Stream %r: %r gives frames that JPEG cannot hold (%s); source closed. Read it in your own "
                        "code, convert the frames to 8-bit images and pass them to Stream.set_frame().",
                        self.name,
                        self._shown,
                        exc,
                    )
                    capture.release()
                    capture = None
                    with self._cond:
                        self._cond.wait_for(lambda: self._stopping)
                    return
                if self.is_file:  # play at the file's own frame rate, not as fast as it decodes
                    next_frame_at += frame_interval
                    lag = next_frame_at - time.monotonic()
                    if lag < -1.0:  # fell far behind, so resume from now
                        next_frame_at = time.monotonic()
                    elif lag > 0 and self._wait(lag):
                        return
        except Exception:
            log.exception("Stream %r: capture stopped by an unexpected error", self.name)
            with self._cond:
                # With _stopping set, a start() during this thread's exit raises instead of returning with no thread.
                self._stopping = True
        finally:
            if capture is not None:
                capture.release()
