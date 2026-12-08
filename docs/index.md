# mjpeg-streamer

Stream cameras, video files, network streams and [numpy](https://numpy.org/) images to the browser as MJPEG over HTTP, from the command
line or from Python.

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
The [install page](install.md) has the details.

From Python:

```python
from mjpeg_streamer import ManagedStream, Server

stream = ManagedStream("camera", source=0, size=(640, 480))

with stream, Server("localhost", 8080) as server:
    server.add_stream(stream)
    input("Streaming at http://localhost:8080/camera, press Enter to stop\n")
```

## Where to go next

| Page | Covers |
|---|---|
| [Install](install.md) | OpenCV packages, Python versions, board builds |
| [Command line](cli.md) | Every option, sources, running as a service |
| [Library](library.md) | `Stream`, `ManagedStream`, `Server` with examples |
| [How it works](how-it-works.md) | Threads, encoding and delivery |
| [Security](security.md) | Defaults, passwords, HTTPS, exposing streams |
| [API reference](api.md) | Every public class and method |
| [Upgrading from 2024.2.8](migration.md) | Deprecated names and changed behavior |
