# mjpeg-streamer

Stream cameras, video files, network streams or any OpenCV/numpy image to the browser as MJPEG over HTTP, from the
command line or from your own Python code.

- **One command** to put cameras, files and RTSP/HTTP streams on a web page, with reconnects and file looping.
- **A small library**: hand frames to a `Stream` from any thread; a `Server` serves them on a background thread.
- **Efficient**: each new frame is encoded once and shared by every viewer, so 20 viewers cost about the same CPU
  as one.
- **On-demand capture**: read the camera only while someone watches, or even close it between viewers.
- **Safe defaults** for home and small networks: localhost only by default, viewer limits, optional password and
  HTTPS.

Works with any viewer that understands MJPEG: browsers (`<img src="...">`), VLC, Home Assistant, OctoPrint and
similar tools.

## Installation

```bash
pip install "mjpeg-streamer[opencv]"
# or, with uv
uv add "mjpeg-streamer[opencv]"
```

The `opencv` extra adds `opencv-python-headless`: OpenCV without its window functions, which streaming does not
need. Keep the quotes; zsh, the default shell on macOS, rejects the command without them.

mjpeg-streamer needs Python 3.10 or newer. On Python 3.6 to 3.9, pip installs `2024.2.8`, the last release for those
versions, automatically (useful on older boards such as a Jetson Nano with JetPack 4).

### About OpenCV

OpenCV publishes several pip packages that all provide the same `cv2` module: `opencv-python`,
`opencv-python-headless` and their `-contrib` versions. [OpenCV asks you to install only one of them](https://github.com/opencv/opencv-python#installation-and-usage);
two at once leave a broken `cv2`. So mjpeg-streamer does not depend on OpenCV: it uses the one you have, and the
`opencv` extra is there for when you have none.

| Your setup | Install |
|---|---|
| New setup | `pip install "mjpeg-streamer[opencv]"` |
| OpenCV already installed: any of its pip packages, or a build from your system's packages, conda or your board's vendor | `pip install mjpeg-streamer` |
| Upgrading from `2024.2.8` with pip, which keeps its `opencv-python` | `pip install -U mjpeg-streamer` |
| Upgrading from `2024.2.8` with uv or a lock file, which drops it | `uv add "mjpeg-streamer[opencv]"`, or add the OpenCV package you use |
| New setup, and you want OpenCV to open windows on your screen too | `pip install mjpeg-streamer opencv-python` |
| Only the command-line tool | `uv tool install "mjpeg-streamer[opencv]"` or `pipx install "mjpeg-streamer[opencv]"` |

- An OpenCV installed with your system's package manager is invisible inside a virtual environment, unless the
  environment was created with `--system-site-packages` (`python -m venv --system-site-packages .venv`, or
  `uv venv --system-site-packages`).
- Without any OpenCV, `import mjpeg_streamer` and the `mjpeg-streamer` command stop with a message that gives the
  install command.
- If `import cv2` fails or `cv2.imshow` says the function is not implemented, check `pip list | grep -i opencv`: more
  than one OpenCV package means you should uninstall them all and reinstall one.

## Command line

```bash
mjpeg-streamer -s 0 -s "video file.mp4" --prefix "ender 3 pro" --quality 75 --fps 24 --show-bandwidth
```

```text
Streams index: http://localhost:8080/
Available streams:

http://localhost:8080/ender_3_pro_0
http://localhost:8080/ender_3_pro_video_file_mp4
--------------------------------

Press Ctrl+C to stop the server

ender_3_pro_0: 824.44 KB/s | ender_3_pro_video_file_mp4: 599.28 KB/s
```

Open the index in a browser to see every stream. Sources can be camera indexes (`0`, `1`), video files, or URLs that
OpenCV can open (`rtsp://...`, `http://...`). Streams are named `<prefix>_<source>`; passwords, query strings and
other secrets in URLs are left out of the names, the page and the log.

| Option | Default | What it does |
|---|---|---|
| `-s`, `--source` | `0` | Camera index, file or URL; repeat for more sources |
| `--host` | `localhost` | Address to listen on; repeat for more; `0.0.0.0` for every address |
| `--port` | `8080` | Port to listen on |
| `--prefix` | `source` | Start of each stream's name |
| `--width`, `--height` | `640`, `480` | Size of the streamed picture |
| `-q`, `--quality` | `50` | JPEG quality, 1-100 |
| `--fps` | `30` | Most frames per second sent to viewers |
| `--mode` | `always` | `always`, `fast-on-demand` or `full-on-demand` (see [on-demand capture](#on-demand-capture)) |
| `--grace` | `5` | Seconds without viewers before `full-on-demand` closes a source |
| `--loop` | off | Restart video files when they end |
| `--auth USER:PASSWORD` | off | Require a password (or set `MJPEG_STREAMER_AUTH`, which keeps it out of the process list) |
| `--tls-cert`, `--tls-key` | off | Serve HTTPS with this certificate and key (PEM) |
| `--show-bandwidth` | off | Show each stream's outgoing bandwidth |
| `--log-level` | `warning` | `debug`, `info`, `warning` or `error` |

Video files play at their own frame rate. Cameras and network streams that drop are reopened automatically, waiting a
little longer after each failed attempt (up to 10 seconds). Ctrl+C releases every source and exits with status 0.

## Library

### Stream frames you produce

Use a `Stream` when your code already has the frames, for example after running a detector on them:

```python
import cv2

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)  # capture at the size you stream: much cheaper than full HD
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
stream = Stream("my_camera", size=(640, 480), quality=50, fps=30)

server = Server("localhost", 8080)
server.add_stream(stream)
server.start()  # returns once the server is listening; raises OSError if the port is taken

try:
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        stream.set_frame(frame)  # any HxW or HxWx3 uint8 numpy image, from any thread
except KeyboardInterrupt:  # Ctrl+C
    pass
finally:
    server.stop()
    cap.release()
```

Open <http://localhost:8080/my_camera> for the stream or <http://localhost:8080/> for the list of streams.

### Let mjpeg-streamer read the source

`ManagedStream` opens the camera, file or URL itself on its own thread, reconnects when it drops, and plays files at
their own frame rate:

```python
from mjpeg_streamer import ManagedStream, Server

camera = ManagedStream("camera", 0, size=(640, 480), mode="full-on-demand")

with camera, Server("localhost", 8080) as server:
    server.add_stream(camera)
    input("Press Enter to stop\n")
```

### On-demand capture

| Mode | Source while nobody watches | First frame for a new viewer | Use it when |
|---|---|---|---|
| `always` (default) | open and read | immediate | the camera is dedicated to streaming, or you need the lowest latency |
| `fast-on-demand` | open, not read | immediate | you want no CPU use while idle but an instant picture |
| `full-on-demand` | closed after `grace` seconds | after the source reopens (the last frame shows meanwhile) | you want to free the camera or save power between viewers |

With nobody watching, both on-demand modes use no CPU at all (the capture thread sleeps until a viewer arrives).

### More examples

The [examples](https://github.com/egeakman/mjpeg-streamer/tree/main/examples) directory covers several sources, several servers, several addresses, bandwidth display
and `ManagedStream`. Each one runs in CI against a simulated camera.

## How it works

- `Server.start()` runs an [aiohttp](https://docs.aiohttp.org/) server on a background thread with its own event
  loop, so it works the same from scripts, GUI apps and robotics loops. `stop()` can be called from any thread and
  disconnects every viewer; a stopped server can be started again.
- `Stream.set_frame()` is safe to call from any thread and returns immediately; it never waits for viewers. Pass a
  new array each time rather than changing one in place, because the array is used without a copy.
- Each new frame is resized and JPEG-encoded once, on a small pool of encoder threads (up to 4), and the same bytes
  go to every viewer of that stream.
- Each new frame is sent as soon as it arrives, at most `fps` times a second, so a camera that runs slower than
  `fps` (as many do in dim light) plays evenly at its own pace. Without new frames, the latest one is sent again
  once a second, which keeps still images and idle connections alive.
- A slow viewer skips frames instead of falling behind, and one that stops reading for `write_timeout` seconds is
  disconnected.
- Until the first frame arrives, viewers get a black placeholder at the stream's size.
- Streams can be added and removed while the server runs, and one stream can be served by several servers.

## Security

mjpeg-streamer is made for home and small networks. The defaults:

- **Localhost only**: `Server()` and the CLI listen on `localhost`, so other machines cannot connect. Pass a LAN
  address or `0.0.0.0` (`--host 0.0.0.0`) to share streams; anyone who can reach that address can then watch. When
  you do, set a password (below) or `allowed_hosts` (the addresses and names you open it by): otherwise a web page
  visited on your network could read the stream through a DNS rebinding trick.
- **Host check**: a server that listens only on localhost rejects requests for other host names, which stops web
  pages from reading your camera through DNS rebinding. Set `allowed_hosts` to add names.
- **Limits**: at most 256 viewers in total and 64 per stream (more get HTTP 503), and stalled viewers are dropped
  after 10 seconds.
- **Password (opt-in)**: `Server(auth=("user", "password"))` or `--auth` turns on HTTP Basic authentication for every
  page. Browsers, VLC, Home Assistant and OctoPrint support it.
- **HTTPS (opt-in)**: pass an `ssl.SSLContext` as `ssl_context`, or `--tls-cert` and `--tls-key`. Basic auth sends
  the password readably over plain HTTP, so combine it with HTTPS outside your own network.

For anything wider than a home network (the internet, many users, single sign-on), put mjpeg-streamer behind a
reverse proxy such as Caddy or nginx that handles HTTPS and logins, and keep mjpeg-streamer on localhost.

## API

### `Stream(name, size=None, quality=50, fps=30)`

- `name`: becomes the URL path; lower-cased, spaces become `_`, and it must then be 1-64 characters of `a-z`,
  `0-9`, `_` or `-`.
- `size`: `(width, height)` of the streamed picture, or `None` to keep each frame's own size.
- `quality`: JPEG quality, 1-100. `fps`: most frames per second sent to viewers (above 0).
- `size`, `quality` and `fps` can be changed at any time.
- `set_frame(frame)`: make `frame` (a `uint8` numpy image) the latest frame.
- `latest_frame()`: the latest frame (or the placeholder). `latest_jpeg()`: the latest frame as JPEG bytes.
- `get_bandwidth()`: bytes per second sent to all viewers of this stream over the last second.

### `ManagedStream(name, source, *, size=None, quality=50, fps=30, mode="always", loop=False, grace=5.0, warmup_frames=2)`

A `Stream` that reads `source` (camera index, file path or URL) itself. `start()` / `stop()`, or use it as a context
manager. With a `size`, cameras are asked to capture at that size (on a Mac this more than halves the capture cost
compared with the camera's default full HD). `warmup_frames` are dropped after opening or resuming a camera (stale or
still adjusting).

### `Server(host="localhost", port=8080, *, max_viewers=256, max_viewers_per_stream=64, write_timeout=10.0, auth=None, allowed_hosts=None, ssl_context=None)`

- `host`: an address or a list of addresses; `"0.0.0.0"`, `"::"` or `""` listen on every interface.
- `port`: `0` picks a free port; read it from `server.port` after `start()`.
- `add_stream(stream)`, `remove_stream(stream_or_name)`, `streams`: manage streams, also while running.
- `start(timeout=10)`, `stop(timeout=10)`, `is_running()`, or use the server as a context manager.
- `urls()`: the index URL for each address; a stream's URL is the index URL plus its name.

## Upgrading from 2024.2.8

Old code keeps working: `MjpegServer`, `get_frame()` and `get_frame_processed()` still work but show a
`DeprecationWarning`. [MIGRATION.md](https://github.com/egeakman/mjpeg-streamer/blob/main/MIGRATION.md) lists every change and its replacement, and
[CHANGELOG.md](https://github.com/egeakman/mjpeg-streamer/blob/main/CHANGELOG.md) has the full list of changes.

## Development

```bash
uv sync                       # Python environment with the dev tools
uv run pytest                 # tests in parallel; no camera needed (-n 0 runs them one by one)
pre-commit run --all-files    # ruff and the other checks
uv run python benchmarks/bench.py --viewers 1 5 20   # fps, latency and CPU per viewer count
```

Contributions are welcome: please open an issue or a pull request.

## License

This project is licensed under the AGPL-3.0 License - see the [LICENSE](https://github.com/egeakman/mjpeg-streamer/blob/main/LICENSE) file for details.

***TL;DR: You can use, modify, and distribute this software for free or for profit, but you must make the source code available to your users and include a copy of [this license](https://github.com/egeakman/mjpeg-streamer/blob/main/LICENSE) in your project. Your modified work's license should also mention the original author and a link to this repository.***
