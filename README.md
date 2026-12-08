# mjpeg-streamer

[![PyPI](https://img.shields.io/pypi/v/mjpeg-streamer)](https://pypi.org/project/mjpeg-streamer/)
[![Downloads](https://img.shields.io/pepy/dt/mjpeg-streamer)](https://pepy.tech/projects/mjpeg-streamer)
[![Tests](https://github.com/egeakman/mjpeg-streamer/actions/workflows/tests.yml/badge.svg)](https://github.com/egeakman/mjpeg-streamer/actions/workflows/tests.yml)
[![License](https://img.shields.io/pypi/l/mjpeg-streamer)](https://github.com/egeakman/mjpeg-streamer/blob/main/LICENSE)

Stream cameras, video files, network streams and [numpy](https://numpy.org/) images to the browser as MJPEG over HTTP, from the command
line or from Python. Use it to watch a robot's camera on a dashboard, check a computer-vision pipeline from your
laptop, follow a 3D print or a lab experiment, or put a single-board computer's camera on a web page.

| Feature | |
|---|---|
| **One command** | Cameras, video files and RTSP/HTTP streams on a web page, with reconnects and looping |
| **Small library** | Hand frames to a `Stream` from any thread. A `Server` serves them on a background thread. |
| **Efficient** | Each frame is encoded once and shared by every viewer |
| **On-demand capture** | Read a camera only while someone watches, or close it between viewers |
| **Safe defaults** | Localhost only, viewer limits, optional password and HTTPS |

Streams play in browsers through `<img src="...">`, in [VLC](https://www.videolan.org/vlc/), [Home Assistant](https://www.home-assistant.io/), [OctoPrint](https://octoprint.org/), and anything else that
reads MJPEG.

## Quick start

```bash
pip install "mjpeg-streamer[opencv]"
mjpeg-streamer --source 0
```

Open <http://localhost:8080/> and pick the stream. If you already have [OpenCV](https://opencv.org/), install plain `mjpeg-streamer`.
The [install page](https://mjpeg-streamer.readthedocs.io/stable/install/) has the details.

From Python, with frames from your own code:

```python
import cv2
from mjpeg_streamer import Server, Stream

capture = cv2.VideoCapture(0)
stream = Stream("edges", size=(640, 480))

with Server("localhost", 8080) as server:
    server.add_stream(stream)
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        stream.set_frame(cv2.Canny(frame, 100, 200))  # or any processing of your own
```

Or let mjpeg-streamer read the camera:

```python
from mjpeg_streamer import ManagedStream, Server

stream = ManagedStream("camera", source=0, size=(640, 480))

with stream, Server("localhost", 8080) as server:
    server.add_stream(stream)
    input("Streaming at http://localhost:8080/camera, press Enter to stop\n")
```

## Documentation

| Page | Covers |
|---|---|
| [Install](https://mjpeg-streamer.readthedocs.io/stable/install/) | OpenCV packages, Python versions, board builds |
| [Command line](https://mjpeg-streamer.readthedocs.io/stable/cli/) | Every option, sources, running as a service |
| [Library](https://mjpeg-streamer.readthedocs.io/stable/library/) | `Stream`, `ManagedStream`, `Server` with examples |
| [How it works](https://mjpeg-streamer.readthedocs.io/stable/how-it-works/) | Threads, encoding and delivery |
| [Security](https://mjpeg-streamer.readthedocs.io/stable/security/) | Defaults, passwords, HTTPS, exposing streams |
| [API reference](https://mjpeg-streamer.readthedocs.io/stable/api/) | Every public class and method |
| [Upgrading from 2024.2.8](https://mjpeg-streamer.readthedocs.io/stable/migration/) | Deprecated names and changed behavior |
| [Changelog](https://mjpeg-streamer.readthedocs.io/stable/changelog/) | Every release |
| [Contributing](https://mjpeg-streamer.readthedocs.io/stable/contributing/) | Setup, checks, benchmarks |

## License

Copyright 2023 Ege Akman

Licensed under [Apache-2.0](https://github.com/egeakman/mjpeg-streamer/blob/main/LICENSE).
Releases up to `2024.2.8` are under AGPL-3.0-or-later.
