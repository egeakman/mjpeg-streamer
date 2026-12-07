"""A stream: the latest frame, its cached JPEG part, and what was sent.

Threading model
---------------
`set_frame()` is called from any producer thread. Viewers run on one or more server event loops. Everything shared
is guarded by one `threading.Lock` and held only for a few assignments; encoding happens outside the lock.

A new frame is encoded once, by whichever viewer needs it first, on a shared worker pool (OpenCV releases the GIL
while encoding). Every other viewer, on any server, reuses the cached bytes, so cost no longer grows with the
number of viewers. Nothing is encoded while nobody is watching. Each server sends a new frame as soon as it arrives,
at most fps times a second, and repeats the latest one after a quiet second.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import functools
import logging
import os
import queue
import re
import threading
import time
import warnings
from collections import deque
from collections.abc import Callable
from numbers import Real
from typing import TYPE_CHECKING, Any, TypeAlias, TypeVar, cast

import numpy as np
import numpy.typing as npt

from ._cv2 import cv2

if TYPE_CHECKING:
    from cv2.typing import MatLike

__all__ = ["Stream"]

log: logging.Logger = logging.getLogger(__name__)

_T = TypeVar("_T")
_Image: TypeAlias = npt.NDArray[np.uint8]

BOUNDARY = "image-boundary"
_PART_HEADER = b"--" + BOUNDARY.encode() + b"\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
_PART_TRAILER = b"\r\n\r\n"  # the multipart CRLF, then the extra CRLF 2024.2.8 always sent (RULE-011)
_PLACEHOLDER_SIZE = (320, 240)  # width, height when no size is configured (RULE-004)
_MAX_SIDE = 16384


class _EncoderPool:
    """A few daemon threads that encode JPEGs.

    Not concurrent.futures.ThreadPoolExecutor: that pool refuses new work as soon as the interpreter starts shutting
    down, which happens while non-daemon threads (a user's capture loop) are still running and the daemon server
    is still serving. These workers live exactly as long as the server thread does.
    """

    def __init__(self, workers: int) -> None:
        self._jobs: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        for i in range(workers):
            threading.Thread(target=self._work, name=f"mjpeg-encode-{i}", daemon=True).start()

    def submit(self, fn: Callable[[], _T]) -> concurrent.futures.Future[_T]:
        future: concurrent.futures.Future[_T] = concurrent.futures.Future()

        def job() -> None:
            if not future.set_running_or_notify_cancel():
                return
            try:
                result = fn()
            except BaseException as exc:  # delivered to whoever awaits the future
                future.set_exception(exc)
            else:
                future.set_result(result)

        self._jobs.put(job)
        return future

    def _work(self) -> None:
        while True:
            self._jobs.get()()


_pool: _EncoderPool | None = None
_pool_lock = threading.Lock()


def _forget_pool_after_fork() -> None:
    global _pool, _pool_lock
    _pool, _pool_lock = None, threading.Lock()  # the parent's worker threads do not exist in the child


if hasattr(os, "register_at_fork"):  # Unix only
    os.register_at_fork(after_in_child=_forget_pool_after_fork)


def _encoder_pool() -> _EncoderPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = _EncoderPool(min(4, os.cpu_count() or 1))
        return _pool


REMOVAL_DATE = "2028-01-01"  # deprecated names go in the first release on or after this date


def _deprecated(old: str, new: str) -> None:
    warnings.warn(
        f"Stream.{old}() is deprecated and will be removed in the first release on or after {REMOVAL_DATE}; "
        f"use Stream.{new}() instead.",
        DeprecationWarning,
        stacklevel=3,
    )


_NAME = re.compile(r"[a-z0-9_-]{1,64}")


def _check_name(name: object) -> str:
    """Lower-cased, spaces to underscores (as in 2024.2.8), then it must be a safe URL path segment (RULE-001)."""
    if not isinstance(name, str):
        raise TypeError(f"name must be a string, got {type(name).__name__}")
    normalized = name.lower().casefold().replace(" ", "_")
    if not _NAME.fullmatch(normalized):
        raise ValueError(
            f"stream name {name!r} becomes {normalized!r}; it must be 1-64 characters of a-z, 0-9, '_' or '-'"
        )
    return normalized


def _check_size(size: object) -> tuple[int, int] | None:
    if size is None:
        return None
    if (
        not isinstance(size, (tuple, list))
        or len(size) != 2
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in size)
    ):
        raise TypeError(f"size must be None or a (width, height) pair of ints, got {size!r}")
    width, height = size
    if not (0 < width <= _MAX_SIDE and 0 < height <= _MAX_SIDE):
        raise ValueError(f"size must be between 1 and {_MAX_SIDE} on each side, got {size!r}")
    return int(width), int(height)


def _check_quality(quality: object) -> int:
    if not isinstance(quality, Real) or isinstance(quality, bool):
        raise TypeError(f"quality must be a number, got {quality!r}")
    return max(1, min(round(float(quality)), 100))  # clamped, as in 2024.2.8 (RULE-003)


def _check_fps(fps: object) -> float:
    if not isinstance(fps, Real) or isinstance(fps, bool):
        raise TypeError(f"fps must be a number, got {fps!r}")
    value = float(fps)
    if not 0 < value <= 1000:
        raise ValueError(f"fps must be greater than 0 and at most 1000, got {fps!r}")
    return value


def _check_frame(frame: object) -> _Image:
    if not isinstance(frame, np.ndarray):
        raise TypeError(f"frame must be a numpy array, got {type(frame).__name__}")
    if frame.size == 0 or frame.ndim not in (2, 3) or (frame.ndim == 3 and frame.shape[2] not in (1, 3, 4)):
        raise ValueError(f"frame must be a non-empty HxW, HxWx1, HxWx3 or HxWx4 image, got shape {frame.shape}")
    if frame.dtype != np.uint8:
        raise ValueError(f"frame must have dtype uint8, got {frame.dtype}")
    return cast("_Image", frame)


def _jpeg_part(frame: MatLike, quality: int) -> bytes | None:
    """The frame as a complete multipart part, or None if OpenCV could not encode it."""
    try:
        ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    except cv2.error:
        return None
    if not ok or jpeg is None:
        return None
    body = jpeg.tobytes()
    return (_PART_HEADER % len(body)) + body + _PART_TRAILER


class _RateMeter:
    """Bytes per second over a rolling window, safe to use from any thread."""

    def __init__(self, window: float = 1.0) -> None:
        self._window = window
        self._samples: deque[tuple[float, int]] = deque()
        self._total = 0
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        cutoff = now - self._window
        while self._samples and self._samples[0][0] <= cutoff:
            self._total -= self._samples.popleft()[1]

    def add(self, nbytes: int) -> None:
        now = time.monotonic()
        with self._lock:
            self._samples.append((now, nbytes))
            self._total += nbytes
            self._prune(now)

    def rate(self) -> float:
        with self._lock:
            self._prune(time.monotonic())
            return self._total / self._window


_REPEAT_AFTER = 1.0  # seconds without a new frame before the latest one is sent again


class _Fanout:
    """Delivery for one stream on one event loop.

    A single task sends each new frame as soon as it arrives, never more than `fps` times a second, by resolving one
    shared future that every viewer on the loop is waiting on. Viewers keep no timers of their own; one that is still
    writing when a frame goes out simply picks up the next one. `set_frame` wakes the task of every loop, and they all
    ask for the same frame at about the same moment, so it is encoded once. Without new frames the latest one is sent
    again every `_REPEAT_AFTER` seconds, so still images keep flowing and idle connections stay open. Lives on its
    loop's thread, except for the viewer count (stream lock).
    """

    def __init__(self, stream: Stream, loop: asyncio.AbstractEventLoop) -> None:
        self.stream = stream
        self.loop = loop
        self.viewers = 0
        self.sent = 0  # bytes written by this loop's viewers since the last flush
        self.encode_error_logged = False
        self.waiter: asyncio.Future[bytes | None] = loop.create_future()  # None: delivery stopped
        self.task: asyncio.Task[None] | None = None
        self.new_frame = asyncio.Event()

    def start(self) -> None:
        """Start delivering. Never call this holding the stream lock: an eager task factory runs it right away."""
        self.task = self.loop.create_task(self._run(), name=f"mjpeg-fanout:{self.stream.name}")

    async def _run(self) -> None:
        sent_at = float("-inf")  # when the last frame was due to go out
        try:
            while True:
                # A new frame, or else the latest one again after a quiet spell. A timer rather than wait_for:
                # before Python 3.12, wait_for could swallow the cancellation that ends this task.
                repeat = self.loop.call_later(_REPEAT_AFTER, self.new_frame.set)
                try:
                    await self.new_frame.wait()
                finally:
                    repeat.cancel()
                self.new_frame.clear()
                sent_at = await self._wait_for_turn(sent_at)
                try:
                    part = await self.stream._next_part()
                except Exception:
                    if not self.encode_error_logged:
                        log.exception("Stream %r: encoding failed; retrying with the next frame", self.stream.name)
                        self.encode_error_logged = True
                    continue
                waiter, self.waiter = self.waiter, self.loop.create_future()
                waiter.set_result(part)
                self.flush()
        except Exception:
            log.exception("Stream %r: frame delivery stopped", self.stream.name)
        finally:
            # However the task ends (cancelled when the last viewer leaves, or failed), nobody may be left waiting.
            self._stop()

    async def _wait_for_turn(self, sent_at: float) -> float:
        """Wait until 1/fps after the last send, rechecking fps so a change applies at once; returns the send time."""
        waited = False
        while (remaining := sent_at + 1 / self.stream.fps - self.loop.time()) > 0:
            waited = True
            await asyncio.sleep(min(remaining, 0.1))
        # After a wait, count from the planned time, so sleep overshoot does not lower the rate.
        return sent_at + 1 / self.stream.fps if waited else self.loop.time()

    def wake(self) -> None:
        self.new_frame.set()

    def _stop(self) -> None:
        # Resolved with None rather than failed: on Python 3.14.0-3.14.8 and 3.15.0, asyncio logs an error for an
        # exception in a shielded future whose waiter was cancelled, which is every viewer that just disconnected
        # (CPython gh-156321).
        if not self.waiter.done():
            self.waiter.set_result(None)

    async def next_part(self) -> bytes:
        # shield: a viewer that disconnects must not cancel the future the other viewers share
        part = await asyncio.shield(self.waiter)
        if part is None:
            raise ConnectionResetError(f"delivery of stream {self.stream.name!r} stopped")
        return part

    def flush(self) -> None:
        if self.sent:
            self.stream._sent.add(self.sent)
            self.sent = 0


class Stream:
    """One MJPEG stream: give it frames with `set_frame()` and add it to one or more servers.

    Args:
        name: Stream name. Lower-cased with spaces replaced by underscores; the result is its URL path and must be
            1-64 characters of a-z, 0-9, '_' or '-'.
        size: Output (width, height), or None to keep each frame's own size. Frames are not letterboxed.
        quality: JPEG quality, clamped to 1-100.
        fps: Most frames per second sent to each viewer. Each new frame goes out as soon as it arrives (sooner
            frames wait their turn, and only the latest is sent); without new frames the latest one is sent again
            every second.
    """

    def __init__(self, name: str, size: tuple[int, int] | None = None, quality: int = 50, fps: float = 30) -> None:
        self.name: str = _check_name(name)
        self._lock = threading.Lock()
        self._size = _check_size(size)
        self._quality = _check_quality(quality)
        self._fps = _check_fps(fps)
        self._params = 0  # bumped whenever size or quality changes, so cached JPEGs are re-encoded
        self._frame: _Image | None = None
        self._frame_seq = 0  # 0 means "no frame yet": the placeholder is served
        self._part: bytes | None = None  # cached multipart part for _part_key
        self._part_key: tuple[int, int] | None = None  # (frame_seq, params)
        self._pending: concurrent.futures.Future[bytes] | None = None
        self._pending_key: tuple[int, int] | None = None
        self._fanouts: dict[asyncio.AbstractEventLoop, _Fanout] = {}
        self._sent = _RateMeter()
        self._warned_encode_failure = False

    # Configuration --------------------------------------------------------------------------------------------

    @property
    def size(self) -> tuple[int, int] | None:
        return self._size

    @size.setter
    def size(self, value: tuple[int, int] | None) -> None:
        size = _check_size(value)
        with self._lock:
            self._size = size
            self._params += 1

    @property
    def quality(self) -> int:
        return self._quality

    @quality.setter
    def quality(self, value: int) -> None:
        quality = _check_quality(value)
        with self._lock:
            self._quality = quality
            self._params += 1

    @property
    def fps(self) -> float:
        return self._fps

    @fps.setter
    def fps(self, value: float) -> None:
        self._fps = _check_fps(value)

    # Producer side ----------------------------------------------------------------------------------------------

    def set_frame(self, frame: npt.NDArray[Any]) -> None:
        """Make `frame` the stream's latest frame. Safe to call from any thread.

        The array is used as is, without a copy: do not modify it afterwards.
        """
        frame = _check_frame(frame)
        with self._lock:
            self._frame = frame
            self._frame_seq += 1
            fanouts = list(self._fanouts.values())
        for fanout in fanouts:  # one wake-up per server loop, not per viewer
            with contextlib.suppress(RuntimeError):  # that loop has closed
                fanout.loop.call_soon_threadsafe(fanout.wake)

    def latest_frame(self) -> npt.NDArray[np.uint8]:
        """The latest frame, or the black placeholder if none was set yet."""
        with self._lock:
            frame, size = self._frame, self._size
        return frame if frame is not None else self._placeholder(size)

    def latest_jpeg(self) -> bytes:
        """The latest frame as JPEG bytes, encoded in the calling thread if it is not cached yet."""
        with self._lock:
            key = (self._frame_seq, self._params)
            part = self._part if self._part_key == key else None
            frame, size, quality = self._frame, self._size, self._quality
        if part is None:
            part = self._encode_part(key, frame, size, quality)  # leaves the pool's pending encode alone
        return part[part.index(b"\r\n\r\n") + 4 : -len(_PART_TRAILER)]

    def get_bandwidth(self) -> float:
        """Bytes per second sent to all viewers of this stream, over the last second."""
        return self._sent.rate()

    # Deprecated (2024.2.8 API) ------------------------------------------------------------------------------------

    async def get_frame(self) -> npt.NDArray[np.uint8]:
        """Deprecated: use `latest_frame()`."""
        _deprecated("get_frame", "latest_frame")
        return self.latest_frame()

    async def get_frame_processed(self) -> npt.NDArray[np.uint8]:
        """Deprecated: use `latest_jpeg()`. Returns the JPEG bytes as a uint8 array, as 2024.2.8 did."""
        _deprecated("get_frame_processed", "latest_jpeg")
        part = await self._next_part()
        body = part[part.index(b"\r\n\r\n") + 4 : -len(_PART_TRAILER)]
        return np.frombuffer(body, dtype=np.uint8)

    # Server side (used by the handler) ---------------------------------------------------------------------------

    async def _next_part(self) -> bytes:
        """The multipart part to send now: cached if current, otherwise encoded once on the worker pool.

        Each loop's fan-out calls this when it sends; calls for the same frame, from any loop, share one encode, so a
        frame is encoded at most once. With one server, encodes never exceed fps.
        """
        pool = _encoder_pool()  # created outside the stream lock: starting threads must not stall producers
        with self._lock:
            key = (self._frame_seq, self._params)
            if self._part is not None and self._part_key == key:
                return self._part
            if (
                self._pending is not None
                and self._pending_key == key
                and not self._pending.done()  # a failed or cancelled encode is retried, never reused
            ):
                future = self._pending
            else:
                frame, size, quality = self._frame, self._size, self._quality
                future = pool.submit(functools.partial(self._encode, key, frame, size, quality))
                self._pending, self._pending_key = future, key
        # shield: cancelling one caller (a viewer leaving, a server stopping) must not cancel the encode that
        # callers on other loops share
        return await asyncio.shield(asyncio.wrap_future(future))

    def _encode(self, key: tuple[int, int], frame: _Image | None, size: tuple[int, int] | None, quality: int) -> bytes:
        try:
            return self._encode_part(key, frame, size, quality)
        finally:
            with self._lock:
                if self._pending_key == key:
                    self._pending, self._pending_key = None, None

    def _encode_part(
        self, key: tuple[int, int], frame: _Image | None, size: tuple[int, int] | None, quality: int
    ) -> bytes:
        image: MatLike = frame if frame is not None else self._placeholder(size)
        target = size or (image.shape[1], image.shape[0])
        if (image.shape[1], image.shape[0]) != target:
            image = cv2.resize(image, target)
        part = _jpeg_part(image, quality)
        if part is not None:
            with self._lock:
                if self._part_key is None or key >= self._part_key:
                    self._part, self._part_key = part, key
            return part
        with self._lock:
            previous = self._part
            warn, self._warned_encode_failure = not self._warned_encode_failure, True
        if warn:
            log.warning("Stream %r: JPEG encoding failed; serving the previous frame", self.name)
        if previous is not None:
            return previous
        part = _jpeg_part(self._placeholder(size), quality)
        if part is None:
            raise RuntimeError("OpenCV cannot encode JPEG images")
        return part

    def _join(self) -> _Fanout:
        """Register a viewer on the running event loop and return that loop's fan-out."""
        loop = asyncio.get_running_loop()
        with self._lock:
            fanout = self._fanouts.get(loop)
            if fanout is None or fanout.task is None or fanout.task.done():
                fanout = self._fanouts[loop] = _Fanout(self, loop)
                new = True
            else:
                new = False
            fanout.viewers += 1
            viewers = sum(f.viewers for f in self._fanouts.values())
        if new:
            fanout.start()
        self._viewers_changed(viewers)
        return fanout

    def _leave(self, fanout: _Fanout) -> None:
        with self._lock:
            fanout.viewers -= 1
            if fanout.viewers == 0:
                if self._fanouts.get(fanout.loop) is fanout:
                    del self._fanouts[fanout.loop]
                if fanout.task is not None:
                    fanout.task.cancel()
            viewers = sum(f.viewers for f in self._fanouts.values())
        fanout.flush()
        self._viewers_changed(viewers)

    def _viewers_changed(self, viewers: int) -> None:
        """Called (outside the stream lock) whenever the number of viewers changes; for subclasses."""

    def _viewer_count(self) -> int:
        with self._lock:
            return sum(f.viewers for f in self._fanouts.values())

    @staticmethod
    def _placeholder(size: tuple[int, int] | None) -> _Image:
        width, height = size or _PLACEHOLDER_SIZE
        return np.zeros((height, width, 3), dtype=np.uint8)

    def __repr__(self) -> str:
        return f"Stream(name={self.name!r}, size={self._size!r}, quality={self._quality}, fps={self._fps})"
