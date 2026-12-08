"""Argument checks for Stream, ManagedStream and Server."""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Sequence
from numbers import Real
from typing import cast

import numpy as np
import numpy.typing as npt

_MAX_SIDE = 16384
_NAME = re.compile(r"[a-z0-9_-]{1,64}")


def check_name(name: object) -> str:
    """Return the stream name as a URL path segment, lower-cased with spaces as underscores."""
    if not isinstance(name, str):
        raise TypeError(f"name must be a string, got {type(name).__name__}")
    normalized = name.lower().casefold().replace(" ", "_")
    if not _NAME.fullmatch(normalized):
        raise ValueError(
            f"stream name {name!r} becomes {normalized!r}; it must be 1-64 characters of a-z, 0-9, '_' or '-'"
        )
    return normalized


def check_size(size: object) -> tuple[int, int] | None:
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


def check_quality(quality: object) -> int:
    if not isinstance(quality, Real) or isinstance(quality, bool):
        raise TypeError(f"quality must be a number, got {quality!r}")
    return max(1, min(round(float(quality)), 100))


def check_fps(fps: object) -> float:
    if not isinstance(fps, Real) or isinstance(fps, bool):
        raise TypeError(f"fps must be a number, got {fps!r}")
    value = float(fps)
    if not 0 < value <= 1000:
        raise ValueError(f"fps must be greater than 0 and at most 1000, got {fps!r}")
    return value


def check_frame(frame: object) -> npt.NDArray[np.uint8]:
    if not isinstance(frame, np.ndarray):
        raise TypeError(f"frame must be a numpy array, got {type(frame).__name__}")
    if frame.size == 0 or frame.ndim not in (2, 3) or (frame.ndim == 3 and frame.shape[2] not in (1, 3, 4)):
        raise ValueError(f"frame must be a non-empty HxW, HxWx1, HxWx3 or HxWx4 image, got shape {frame.shape}")
    if frame.dtype != np.uint8:
        raise ValueError(f"frame must have dtype uint8, got {frame.dtype}")
    return cast("npt.NDArray[np.uint8]", frame)


def check_hosts(host: object) -> list[str]:
    if isinstance(host, str):
        return [host]
    if (
        isinstance(host, Sequence)
        and not isinstance(host, (bytes, bytearray))
        and len(host) > 0
        and all(isinstance(h, str) for h in host)
    ):
        return list(dict.fromkeys(host))
    raise TypeError(f"host must be a string or a non-empty list of strings, got {host!r}")


def check_port(port: object) -> int:
    if not isinstance(port, int) or isinstance(port, bool):
        raise TypeError(f"port must be an int, got {port!r}")
    if not 0 <= port <= 65535:
        raise ValueError(f"port must be between 0 and 65535, got {port}")
    return port


def check_count(name: str, value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive int, got {value!r}")
    return value


def check_timeout(value: object) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not (value > 0 and math.isfinite(value)):
        raise ValueError(f"write_timeout must be a positive finite number or None, got {value!r}")
    return float(value)


def check_source(source: object) -> int | str:
    if isinstance(source, bool) or not isinstance(source, (int, str)):
        raise TypeError(f"source must be a camera index or a path/URL string, got {source!r}")
    if (isinstance(source, int) and source < 0) or (isinstance(source, str) and not source):
        raise ValueError(f"source must be a camera index >= 0 or a non-empty string, got {source!r}")
    return source


def check_mode(mode: object, modes: Sequence[str]) -> str:
    if not isinstance(mode, str) or mode not in modes:
        raise ValueError(f"mode must be one of {', '.join(modes)}, got {mode!r}")
    return mode


def check_grace(grace: object) -> float:
    if not isinstance(grace, (int, float)) or isinstance(grace, bool) or not 0 <= grace <= threading.TIMEOUT_MAX:
        raise ValueError(f"grace must be between 0 and {threading.TIMEOUT_MAX:.0f} seconds, got {grace!r}")
    return float(grace)


def check_warmup_frames(warmup_frames: object) -> int:
    if not isinstance(warmup_frames, int) or isinstance(warmup_frames, bool) or warmup_frames < 0:
        raise ValueError(f"warmup_frames must be an int >= 0, got {warmup_frames!r}")
    return warmup_frames
