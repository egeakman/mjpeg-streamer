"""Camera-free helpers shared by all tests. They import as `tests.helpers` with either release installed."""

import http.client
import socket
import time
from typing import TypedDict

import cv2
import numpy as np
import numpy.typing as npt

BOUNDARY = b"--image-boundary"


class Part(TypedDict):
    header: bytes  # raw header bytes, boundary line included
    headers: dict[str, str]  # lower-cased names
    body: bytes
    gap: bytes  # everything between the end of the body and the next boundary


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def wait_for_port(port: int, timeout: float = 10.0) -> None:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise TimeoutError(f"nothing is listening on port {port}")


def solid(width: int, height: int, bgr: tuple[int, int, int]) -> npt.NDArray[np.uint8]:
    return np.full((height, width, 3), bgr, dtype=np.uint8)


def decode(jpeg: bytes) -> npt.NDArray[np.uint8]:
    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_UNCHANGED)
    assert image is not None, "part body is not a decodable image"
    return np.asarray(image, dtype=np.uint8)


class Viewer:
    """Read one MJPEG stream as a browser does, over chunked HTTP/1.1, and split it into parts."""

    def __init__(self, port: int, path: str) -> None:
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.conn.request("GET", path)
        self.response = self.conn.getresponse()
        self.buffer = b""

    def _fill(self) -> None:
        chunk = self.response.read1(65536)
        if not chunk:
            raise EOFError("stream ended")
        self.buffer += chunk

    def next_part(self) -> Part:
        while BOUNDARY not in self.buffer:
            self._fill()
        start = self.buffer.index(BOUNDARY)
        while b"\r\n\r\n" not in self.buffer[start:]:
            self._fill()
        header_end = self.buffer.index(b"\r\n\r\n", start) + 4
        header = self.buffer[start:header_end]
        headers: dict[str, str] = {}
        for line in header.split(b"\r\n")[1:]:
            if b":" in line:
                key, value = line.split(b":", 1)
                headers[key.strip().lower().decode()] = value.strip().decode()
        length = int(headers["content-length"])
        while BOUNDARY not in self.buffer[header_end + length :]:
            self._fill()
        body = self.buffer[header_end : header_end + length]
        next_start = self.buffer.index(BOUNDARY, header_end + length)
        gap = self.buffer[header_end + length : next_start]
        self.buffer = self.buffer[next_start:]
        return {"header": header, "headers": headers, "body": body, "gap": gap}

    def close(self) -> None:
        self.conn.close()
