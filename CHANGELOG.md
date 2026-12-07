# Changelog

Versions use calendar versioning (`YYYY.M.D`, the release date).

## Unreleased

The first release since `2024.2.8`: a rebuilt streaming core, server and command line, with the old API kept working.
See [MIGRATION.md](MIGRATION.md) for upgrading.

### Breaking changes

- Python 3.10 or newer is required. pip installs `2024.2.8` on Python 3.6 to 3.9.
- OpenCV is no longer installed automatically: mjpeg-streamer uses the OpenCV you have. Install
  `mjpeg-streamer[opencv]` to add `opencv-python-headless` (OpenCV without window functions). A pip upgrade keeps
  the `opencv-python` that `2024.2.8` installed; uv and other lock-file tools remove it, and fresh installs never
  get it, so depend on the extra or list your OpenCV package (see MIGRATION.md).
- `stop()` stops the server and returns instead of raising `GracefulExit` in the calling thread.
- `start()` returns once the server is listening and raises start-up errors (such as a port in use) in the caller.
- Stream names must be 1-64 characters of `a-z`, `0-9`, `_` or `-` after lower-casing and replacing spaces with `_`.
- Invalid sizes, qualities, frame rates, hosts and frames raise `TypeError` or `ValueError` immediately; `fps` must be
  above 0.
- `get_bandwidth()` returns bytes per second actually sent to all viewers over the last second (#24).
- Before the first frame, viewers get a black picture at the stream's size (320x240 when none is set) instead of a
  240x320 single-channel image.
- `HEAD` requests to a stream get 405. A server that listens only on localhost answers requests for other host
  names with 403, and any server answers a malformed `Host` header with 400.
- The library logs through `logging` instead of printing.

### Deprecated (removed in the first release on or after 2028-01-01)

- `MjpegServer`: use `Server`.
- `Stream.get_frame()`: use `Stream.latest_frame()`.
- `Stream.get_frame_processed()`: use `Stream.latest_jpeg()`.

### Added

- `ManagedStream`: reads a camera, video file or URL on its own thread, reconnects with back-off, plays files at
  their own frame rate and can loop them. Cameras capture at the stream's size, so a Mac camera no longer runs at
  full HD for a 640x480 stream (capture CPU 24% to 10% on an M4).
- On-demand capture modes: `always`, `fast-on-demand` (source open but only read while watched) and
  `full-on-demand` (source opened for viewers and closed after a grace period) (#5).
- Streams can be added and removed while the server runs, a stopped server can be restarted, and servers work as
  context managers (#27).
- `Server` options: viewer limits (HTTP 503 above them), a write timeout for stalled viewers, opt-in HTTP Basic auth,
  HTTPS through `ssl_context`, and a Host allowlist that is on by default for servers listening only on localhost.
- Security headers on the index page; streams stay embeddable in dashboards on other sites.
- `Stream.latest_frame()`, `Stream.latest_jpeg()`, `Server.remove_stream()`, `Server.streams`, `Server.urls()`, and
  `size`, `quality` and `fps` settable while streaming.
- CLI options `--mode`, `--grace`, `--loop`, `--auth` (or `MJPEG_STREAMER_AUTH`), `--tls-cert`, `--tls-key`,
  `--log-level` and `--version`.
- Complete type hints (`py.typed`), checked with ty and `pyright --verifytypes`, and a test suite that needs no
  camera.

### Fixed

- Each frame is encoded once and shared by all viewers instead of once per viewer (#12, #13).
- Viewers receive the stream's full frame rate; before, each viewer drifted below it.
- No stutter from cameras slower than the stream's fps (common in dim light): each frame is sent as it arrives, at
  most `fps` times a second, instead of on a fixed clock that held some frames for two ticks. An unchanged frame is
  re-sent once a second instead of `fps` times.
- Capture happens on its own thread, apart from the server (#17).
- The index page links work from any address (relative links; thanks to the author of #30).
- Disconnecting viewers no longer log errors.
- The CLI keeps the order of sources, does not spin the CPU while idle, exits with status 0 on Ctrl+C or SIGTERM
  (Docker, systemd) after releasing every source, and leaves passwords and query strings out of stream names, the
  page and its log. Sources that would share a stream name get `_2`, `_3` instead of stopping the CLI.

### Removed

- The `netifaces` dependency: listening on `0.0.0.0` binds every interface directly (#29).

### Performance

640x480 at quality 50 and 30 fps, both versions run back to back on one machine (M4, Python 3.15, OpenCV 5.1) with
`benchmarks/bench.py`:

| Viewers | 2024.2.8 fps | Now fps | 2024.2.8 CPU | Now CPU | 2024.2.8 latency p95 | Now latency p95 |
|---|---|---|---|---|---|---|
| 1 | 26.7 | 30.2 | 14% | 16% | 36 ms | 14 ms |
| 5 | 26.8 | 30.1 | 51% | 19% | 36 ms | 21 ms |
| 20 | 28.2 | 30.1 | 73% | 20% | 34 ms | 16 ms |

At 20 viewers the server uses about a quarter of the CPU and every viewer gets the full frame rate. 1280x720 at
quality 80 and 1920x1080 at quality 95 also hold 30 fps with 20 viewers. With nobody watching, the on-demand modes use
no CPU.

### Development

- `src/` layout built with `uv_build`; uv with a lock file; ruff for formatting and linting.
- CI runs the tests on Python 3.10 to 3.15 on Linux, macOS and Windows, plus the compatibility tests against the
  `2024.2.8` release.
