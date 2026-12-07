# Upgrading from 2024.2.8

Code written for `2024.2.8` keeps working. The names below still work but show a `DeprecationWarning`; they will be
removed in the first release on or after **2028-01-01**. Run your program with `python -W error::DeprecationWarning`
to find every use.

## Deprecated names

| 2024.2.8 | Use instead | Notes |
|---|---|---|
| `MjpegServer(host, port)` | `Server(host, port)` | Same arguments; `Server` adds keyword-only options (viewer limits, password, HTTPS). |
| `await stream.get_frame()` | `stream.latest_frame()` | No longer a coroutine: call it from any thread, no event loop needed. |
| `await stream.get_frame_processed()` | `stream.latest_jpeg()` | Returns the JPEG as `bytes` (the old call returned a numpy array of the same bytes). |
| `from mjpeg_streamer.mjpeg_streamer import ...` | `from mjpeg_streamer import ...` | The old module path still works and is not deprecated, but new names live only at the top level. |

Before:

```python
from mjpeg_streamer import MjpegServer, Stream

server = MjpegServer("localhost", 8080)
```

After:

```python
from mjpeg_streamer import Server, Stream

server = Server("localhost", 8080)
```

## Behavior changes to check

Most programs need no changes. These are the ones you might notice:

- **Python 3.10 or newer.** On 3.6 to 3.9, pip keeps installing `2024.2.8`.
- **mjpeg-streamer no longer installs OpenCV.** `2024.2.8` brought in `opencv-python`; this release brings none
  unless asked.
  - Upgrading with pip: nothing to do. pip never removes packages, so `opencv-python` stays.
  - Upgrading with uv or another tool that makes the environment match a lock file, or installing from scratch
    (Docker, CI): nothing requires OpenCV any more, so it is removed or never installed. Depend on
    `"mjpeg-streamer[opencv]"` (adds `opencv-python-headless`), or list the OpenCV package you want yourself. Do
    the same if your own code imports `cv2`.
- **`stop()` returns.** It used to raise `GracefulExit` in the calling thread, which usually ended the program. It now
  stops the server, disconnects the viewers and returns, so code after `stop()` runs, and the server can be started
  again.
- **`start()` waits until the server listens** and raises the error (for example `OSError` when the port is taken)
  in your code, instead of failing silently on the server thread.
- **Streams can be added and removed while the server runs** (`add_stream()` used to raise `RuntimeError` after
  `start()`), and `remove_stream()` is new.
- **Stream names are checked.** Names are still lower-cased with spaces turned into `_`; the result must be 1-64
  characters of `a-z`, `0-9`, `_` or `-`, otherwise `Stream()` raises `ValueError`.
- **Arguments are checked.** A bad `size`, `quality`, `fps` (it must be above 0), host or frame raises `TypeError` or
  `ValueError` right away. `set_frame()` needs a non-empty `uint8` numpy image.
- **`get_bandwidth()` measures what is sent:** bytes per second over the last second, summed over all viewers of the
  stream. In `2024.2.8` it returned the total size of the last 30 encoded frames, which was not a rate.
- **Each new frame is sent as it arrives, at most `fps` times a second**, encoded once for all viewers. An unchanged
  frame is sent again once a second instead of `fps` times a second, so a still image uses far less bandwidth. Before
  the first frame viewers see a black picture at the stream's size (320x240 when no size is set).
- **netifaces is gone.** Listening on `0.0.0.0` binds every interface directly, and the index page uses relative
  links, so it works from any address.
- **Limits and checks:** more than 256 viewers in total, or 64 on one stream, get HTTP 503; a viewer that stops
  reading for 10 seconds is disconnected; a server that listens only on localhost rejects requests addressed to
  other host names (HTTP 403). All of these can be changed with `Server` options.
- **The library logs instead of printing.** Use Python's `logging` (logger `mjpeg_streamer`) to see its messages;
  the command line still prints the stream URLs.

## Command line

All `2024.2.8` options work as before. Differences:

- Stream names of URLs leave out passwords and query strings, and two sources that would share a name get `_2`,
  `_3` and so on (in `2024.2.8` the CLI stopped with a `ValueError`).
- Cameras and network streams that drop are reopened automatically; files play at their own frame rate (`--loop`
  restarts them).
- Ctrl+C exits with status 0 after releasing every source.
- New options: `--mode`, `--grace`, `--loop`, `--auth`, `--tls-cert`, `--tls-key`, `--log-level`, `--version`.
