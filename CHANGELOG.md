# Changelog

Versions are release dates, `YYYY.M.D`.

## 2026.12.8

The first release since `2024.2.8`, with a new streaming core, server and command line. Code written for `2024.2.8`
keeps working. See [Upgrading from 2024.2.8](https://mjpeg-streamer.readthedocs.io/stable/migration/).

The license changes from AGPL-3.0-or-later to Apache-2.0. Releases up to `2024.2.8` stay under AGPL-3.0-or-later.

### Breaking

| Area | `2024.2.8` | Now |
|---|---|---|
| Python | 3.6 and newer | 3.10 and newer. [pip](https://pip.pypa.io/) installs `2024.2.8` on 3.6 to 3.9. |
| [OpenCV](https://opencv.org/) | `opencv-python` installed | Not installed. `mjpeg-streamer[opencv]` adds `opencv-python-headless`. |
| `stop()` | Raised `GracefulExit` in the caller | Stops the server and returns |
| `start()` | Returned at once | Returns once listening, raises start-up errors such as a taken port |
| Stream names | Anything | 1 to 64 characters of `a-z`, `0-9`, `_`, `-` after lower-casing |
| Arguments | Unchecked | `TypeError` or `ValueError`, and `fps` must be above 0 |
| Frames that are not 8-bit, such as a depth camera's | Encoded, 16-bit ones as an all-white picture | `set_frame()` raises `ValueError`. `ManagedStream` and the CLI close the source and log an error. |
| `aiohttp` and `numpy` | Any version on Python 3.9 and newer | `aiohttp` 3.14.4 or newer, `numpy` 1.24 or newer |
| `get_bandwidth()` | Size of the last 30 frames | Bytes per second sent to all viewers ([#24](https://github.com/egeakman/mjpeg-streamer/issues/24)) |
| Before the first frame | 240x320 single-channel image | Black image at the stream's size |
| `HEAD` on a stream | 200 | 405 |
| Unexpected Host header, localhost-only server | Served | 403, or 400 for a malformed Host |
| Messages | Printed | Logged |

### Deprecated

Removed in the first release on or after 2028-01-01.

| Old | New |
|---|---|
| `MjpegServer` | `Server` |
| `Stream.get_frame()` | `Stream.latest_frame()` |
| `Stream.get_frame_processed()` | `Stream.latest_jpeg()` |

### Added

- `ManagedStream` reads a camera, video file or URL on its own thread, reconnects with back-off, plays files at their
  frame rate and can loop them. Cameras capture at the stream's size.
- On-demand capture modes `fast-on-demand` and `full-on-demand` ([#5](https://github.com/egeakman/mjpeg-streamer/issues/5)).
- Adding and removing streams while the server runs, restarting a stopped server, servers as context managers ([#27](https://github.com/egeakman/mjpeg-streamer/issues/27)).
- `Server` options for viewer limits, a write timeout, HTTP Basic auth, HTTPS and a Host allowlist.
- Security headers on the index page.
- `Stream.latest_frame()`, `Stream.latest_jpeg()`, `Server.remove_stream()`, `Server.streams`, and `Server.urls()`.
- `size`, `quality`, and `fps` settable while streaming.
- CLI options `--mode`, `--grace`, `--loop`, `--auth`, `--allowed-hosts`, `--tls-cert`, `--tls-key`, `--log-level`, `--version`.
- Complete type hints (`py.typed`).
- [Documentation site](https://mjpeg-streamer.readthedocs.io/) with an API reference.

### Fixed

- Each frame is encoded once for all viewers instead of once per viewer ([#12](https://github.com/egeakman/mjpeg-streamer/issues/12), [#13](https://github.com/egeakman/mjpeg-streamer/issues/13)).
- Each viewer gets the full frame rate. Before, each viewer drifted below it.
- Cameras slower than `fps` play smoothly, because each frame goes out as it arrives instead of on a fixed clock.
- A still frame is resent once a second instead of `fps` times.
- Capture runs on its own thread ([#17](https://github.com/egeakman/mjpeg-streamer/issues/17)).
- Index links work from any address ([#30](https://github.com/egeakman/mjpeg-streamer/pull/30)).
- Disconnecting viewers no longer log errors.
- The CLI keeps the order of sources, idles without CPU, exits with status 0 on Ctrl+C or SIGTERM after releasing
  every source, and keeps passwords and query strings out of names, the page and the log.

### Removed

- The `netifaces` dependency. `0.0.0.0` binds every interface directly ([#29](https://github.com/egeakman/mjpeg-streamer/issues/29)).

### Performance

`2024.2.8` and this release, back to back on one machine, streaming at 30 fps:

| Stream | Viewers | fps, `2024.2.8` | fps, now | Server CPU, `2024.2.8` | Server CPU, now | Latency p95, `2024.2.8` | Latency p95, now |
|---|---|---|---|---|---|---|---|
| 640x480, quality 50 | 1 | 26.9 | 30.1 | 14% | 15% | 35 ms | 9 ms |
| 640x480, quality 50 | 5 | 27.2 | 30.1 | 42% | 16% | 35 ms | 11 ms |
| 640x480, quality 50 | 20 | 28.3 | 30.1 | 70% | 19% | 34 ms | 13 ms |
| 1280x720, quality 80 | 20 | 27.8 | 30.0 | 75% | 20% | 35 ms | 21 ms |
| 1920x1080, quality 95 | 20 | 11.5 | 30.0 | 154% | 32% | 40 ms | 26 ms |

`ManagedStream` is new, so its modes have no `2024.2.8` numbers:

| Mode | Server CPU, no viewers | First frame | Server CPU, 5 viewers |
|---|---|---|---|
| `always` | 8.1% | 6 ms | 16% |
| `fast-on-demand` | 0.0% | 7 ms | 16% |
| `full-on-demand` | 0.0% | 10 ms | 16% |

| Setup | |
|---|---|
| Machine | MacBook Air, Apple M4 with 4 performance and 6 efficiency cores, 16 GB, macOS 27.3. On AC power, only a terminal open. |
| Software | Python 3.15.2, OpenCV 5.1.0, [aiohttp](https://docs.aiohttp.org/) 3.14.5 and [numpy](https://numpy.org/) 2.5.5 for both versions |
| [`benchmarks/bench.py`](https://github.com/egeakman/mjpeg-streamer/blob/main/benchmarks/bench.py) | A producer thread sets 1280x720 frames 30 times a second, resized to the stream's size. Viewer threads read over `127.0.0.1` from the server in its own process: 2 s warm-up, then 10 s measured. |
| [`benchmarks/ondemand.py`](https://github.com/egeakman/mjpeg-streamer/blob/main/benchmarks/ondemand.py) | A `ManagedStream` reads a looping 30 fps 640x480 video file at quality 50. The server runs in its own process. |
| Server CPU | CPU time of the server process, frame producer included, as a share of one core |
| Latency | From `set_frame()` to the viewer having decoded the frame, sampled on every 5th frame |
| First frame | From a viewer connecting to its first frame from the source. `full-on-demand` opens the file at that moment. |

### Thank yous

Thank you to the people whose ideas are in this release:

- [@lapociampi](https://github.com/lapociampi), whose on-demand code inspired the `fast-on-demand` and `full-on-demand`
  modes ([#5](https://github.com/egeakman/mjpeg-streamer/issues/5)).
- [@truher](https://github.com/truher), who suggested dropping the `netifaces` dependency, which doesn't ship wheels for any Python version we support
  ([#29](https://github.com/egeakman/mjpeg-streamer/issues/29)).
- [@scorbett123](https://github.com/scorbett123), who proposed relative links on the index page ([#30](https://github.com/egeakman/mjpeg-streamer/pull/30)).

Thanks also to the [FIRST](https://www.firstinspires.org/) robotics teams using mjpeg-streamer on their robots. I wrote it for my own team's Jetson Nano years ago, and figured it was worth maintaining if teams are still running it :)
