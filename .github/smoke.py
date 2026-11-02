"""Smoke test of an installed mjpeg-streamer: import it, serve one frame and read it back over HTTP.

python .github/smoke.py [expected version]
"""

import sys
import urllib.request

import numpy as np

import mjpeg_streamer
from mjpeg_streamer import ManagedStream, Server, Stream

expected = sys.argv[1] if len(sys.argv) > 1 else None
print("mjpeg-streamer", mjpeg_streamer.__version__, "from", mjpeg_streamer.__file__)
if expected and mjpeg_streamer.__version__ != expected:
    sys.exit(f"expected version {expected}, got {mjpeg_streamer.__version__}")

stream = Stream("smoke", size=(320, 240), quality=60)
stream.set_frame(np.full((480, 640, 3), 128, np.uint8))
with Server("127.0.0.1", 0) as server:
    server.add_stream(stream)
    with urllib.request.urlopen(
        f"http://127.0.0.1:{server.port}/smoke", timeout=10
    ) as response:
        assert (
            response.headers["Content-Type"]
            == "multipart/x-mixed-replace;boundary=image-boundary"
        )
        data = b""
        while b"\xff\xd9" not in data:  # read until the end of the first JPEG
            chunk = response.read1(65536)
            assert chunk, "the stream ended before the first frame"
            data += chunk
assert b"\xff\xd8" in data, "no JPEG in the stream"
assert ManagedStream("camera", 0).mode == "always"
print("ok: served and read one frame")
