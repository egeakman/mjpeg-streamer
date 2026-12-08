"""MJPEG parts: JPEG encoding on worker threads, and the multipart framing around each frame."""

from __future__ import annotations

import concurrent.futures
import os
import queue
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, TypeVar

from ._cv2 import cv2

if TYPE_CHECKING:
    from cv2.typing import MatLike

_T = TypeVar("_T")

BOUNDARY = "image-boundary"
_PART_HEADER = b"--" + BOUNDARY.encode() + b"\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
PART_TRAILER = b"\r\n\r\n"  # an extra CRLF after each part, as existing clients have always received


class _EncoderPool:
    """Daemon threads that encode JPEGs.

    `concurrent.futures.ThreadPoolExecutor` refuses new work once the interpreter starts shutting down, which
    happens while a user's non-daemon capture loop and the daemon server thread still run. These workers live
    as long as the server thread.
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
            except BaseException as exc:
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
    _pool, _pool_lock = None, threading.Lock()  # a forked child has none of the parent's worker threads


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_pool_after_fork)


def encoder_pool() -> _EncoderPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = _EncoderPool(min(4, os.cpu_count() or 1))
        return _pool


def jpeg_part(frame: MatLike, quality: int) -> bytes | None:
    """Return the frame as one multipart part, or None if OpenCV cannot encode it."""
    try:
        ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    except cv2.error:
        return None
    if not ok or jpeg is None:
        return None
    body = jpeg.tobytes()
    return (_PART_HEADER % len(body)) + body + PART_TRAILER
