# Changelog

Versions are release dates, `YYYY.M.D`.

## Unreleased

The first release since `2024.2.8`, with a new streaming core, server and command line. Code written for `2024.2.8`
keeps working. See [Upgrading from 2024.2.8](https://github.com/egeakman/mjpeg-streamer/blob/main/docs/migration.md).

### Breaking

| Area | `2024.2.8` | Now |
|---|---|---|
| Python | 3.6 and newer | 3.10 and newer. pip installs `2024.2.8` on 3.6 to 3.9. |
| OpenCV | `opencv-python` installed | Not installed. `mjpeg-streamer[opencv]` adds `opencv-python-headless`. |
| `stop()` | Raised `GracefulExit` in the caller | Stops the server and returns |
| `start()` | Returned at once | Returns once listening, raises start-up errors such as a taken port |
| Stream names | Anything | 1 to 64 characters of `a-z`, `0-9`, `_`, `-` after lower-casing |
| Arguments | Unchecked | `TypeError` or `ValueError`, and `fps` must be above 0 |
| `get_bandwidth()` | Size of the last 30 frames | Bytes per second sent to all viewers (#24) |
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
- On-demand capture modes `fast-on-demand` and `full-on-demand` (#5).
- Adding and removing streams while the server runs, restarting a stopped server, servers as context managers (#27).
- `Server` options for viewer limits, a write timeout, HTTP Basic auth, HTTPS and a Host allowlist.
- Security headers on the index page.
- `Stream.latest_frame()`, `Stream.latest_jpeg()`, `Server.remove_stream()`, `Server.streams`, and `Server.urls()`.
- `size`, `quality`, and `fps` settable while streaming.
- CLI options `--mode`, `--grace`, `--loop`, `--auth`, `--tls-cert`, `--tls-key`, `--log-level`, `--version`.
- Complete type hints (`py.typed`).
- [Documentation site](https://github.com/egeakman/mjpeg-streamer/blob/main/docs/index.md) with an API reference.

### Fixed

- Each frame is encoded once for all viewers instead of once per viewer (#12, #13).
- Each viewer gets the full frame rate. Before, each viewer drifted below it.
- Cameras slower than `fps` play smoothly, because each frame goes out as it arrives instead of on a fixed clock.
- A still frame is resent once a second instead of `fps` times.
- Capture runs on its own thread (#17).
- Index links work from any address (thanks to the author of #30).
- Disconnecting viewers no longer log errors.
- The CLI keeps the order of sources, idles without CPU, exits with status 0 on Ctrl+C or SIGTERM after releasing
  every source, and keeps passwords and query strings out of names, the page and the log.

### Removed

- The `netifaces` dependency. `0.0.0.0` binds every interface directly (#29).

### Performance

640x480 at quality 50 and 30 fps, `benchmarks/bench.py`, both versions back to back on one machine:

| Viewers | fps, `2024.2.8` | fps, now | Server CPU, `2024.2.8` | Server CPU, now | Latency p95, `2024.2.8` | Latency p95, now |
|---|---|---|---|---|---|---|
| 1 | 26.7 | 30.2 | 14% | 16% | 36 ms | 14 ms |
| 5 | 26.8 | 30.1 | 51% | 19% | 36 ms | 21 ms |
| 20 | 28.2 | 30.1 | 73% | 20% | 34 ms | 16 ms |
