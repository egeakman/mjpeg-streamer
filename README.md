# mjpeg-streamer

[![PyPI](https://img.shields.io/pypi/v/mjpeg-streamer)](https://pypi.org/project/mjpeg-streamer/)
[![Python](https://img.shields.io/pypi/pyversions/mjpeg-streamer)](https://pypi.org/project/mjpeg-streamer/)
[![Tests](https://github.com/egeakman/mjpeg-streamer/actions/workflows/tests.yml/badge.svg)](https://github.com/egeakman/mjpeg-streamer/actions/workflows/tests.yml)
[![License](https://img.shields.io/pypi/l/mjpeg-streamer)](https://github.com/egeakman/mjpeg-streamer/blob/main/LICENSE)

Stream cameras, video files, network streams and numpy images to the browser as MJPEG over HTTP, from the command
line or from Python.

| Feature | |
|---|---|
| **One command** | Cameras, video files and RTSP/HTTP streams on a web page, with reconnects and looping |
| **Small library** | Hand frames to a `Stream` from any thread. A `Server` serves them on a background thread. |
| **Efficient** | Each frame is encoded once and shared by every viewer |
| **On-demand capture** | Read a camera only while someone watches, or close it between viewers |
| **Safe defaults** | Localhost only, viewer limits, optional password and HTTPS |

## Quick start

```bash
pip install "mjpeg-streamer[opencv]"
mjpeg-streamer --source 0
```

Open <http://localhost:8080/> and pick the stream. If you already have OpenCV, install plain `mjpeg-streamer`.
The [install page](https://mjpeg-streamer.readthedocs.io/en/stable/install/) has the details.

```python
from mjpeg_streamer import Server, Stream

stream = Stream("my_camera", size=(640, 480), quality=50, fps=30)
server = Server("localhost", 8080)
server.add_stream(stream)
server.start()

# from any thread, for every new frame:
# stream.set_frame(frame)
```

## Documentation

| Page | Covers |
|---|---|
| [Install](https://mjpeg-streamer.readthedocs.io/en/stable/install/) | OpenCV packages, Python versions, board builds |
| [Command line](https://mjpeg-streamer.readthedocs.io/en/stable/cli/) | Every option, sources, running as a service |
| [Library](https://mjpeg-streamer.readthedocs.io/en/stable/library/) | `Stream`, `ManagedStream`, `Server` with examples |
| [How it works](https://mjpeg-streamer.readthedocs.io/en/stable/how-it-works/) | Threads, encoding and delivery |
| [Security](https://mjpeg-streamer.readthedocs.io/en/stable/security/) | Defaults, passwords, HTTPS, exposing streams |
| [API reference](https://mjpeg-streamer.readthedocs.io/en/stable/api/) | Every public class and method |
| [Upgrading from 2024.2.8](https://mjpeg-streamer.readthedocs.io/en/stable/migration/) | Deprecated names and changed behavior |
| [Changelog](https://mjpeg-streamer.readthedocs.io/en/stable/changelog/) | Every release |
| [Contributing](https://mjpeg-streamer.readthedocs.io/en/stable/contributing/) | Setup, checks, benchmarks |

## License

[AGPL-3.0-or-later](https://github.com/egeakman/mjpeg-streamer/blob/main/LICENSE)
