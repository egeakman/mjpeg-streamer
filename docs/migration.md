# Upgrading from 2024.2.8

Code written for `2024.2.8` keeps working. Run it with `python -W error::DeprecationWarning` to find every
deprecated call.

## Deprecated names

Removed in the first release on or after **2028-01-01**.

| 2024.2.8 | Use instead | Difference |
|---|---|---|
| `MjpegServer(host, port)` | `Server(host, port)` | Same arguments, plus keyword-only options |
| `await stream.get_frame()` | `stream.latest_frame()` | Not a coroutine, and works from any thread |
| `await stream.get_frame_processed()` | `stream.latest_jpeg()` | Returns `bytes` instead of a [numpy](https://numpy.org/) array |

`from mjpeg_streamer.mjpeg_streamer import ...` still works and is not deprecated. New names exist only in
`mjpeg_streamer`.

## OpenCV

`2024.2.8` installed `opencv-python`. This release installs no [OpenCV](https://opencv.org/).

| How you upgrade | Result | Action |
|---|---|---|
| `pip install -U mjpeg-streamer` | `opencv-python` stays | none |
| [uv](https://docs.astral.sh/uv/), or another tool that syncs to a lock file | `opencv-python` is removed | depend on `mjpeg-streamer[opencv]` or your OpenCV package |
| Fresh install, [Docker](https://www.docker.com/), CI | no OpenCV | same |

Code that imports `cv2` itself needs OpenCV listed as its own dependency too.

## Changed behavior

| Area | 2024.2.8 | Now |
|---|---|---|
| Python | 3.6 and newer | 3.10 and newer. Older Pythons keep getting `2024.2.8`. |
| `start()` | Returned at once, and errors stayed on the server thread | Returns once listening, and raises `OSError` when the port is taken |
| `stop()` | Raised `GracefulExit`, which usually ended the program | Stops the server and returns. The server can start again. |
| Streams while running | `add_stream()` raised `RuntimeError` | `add_stream()` and `remove_stream()` work |
| Stream names | Anything | Lower-cased, spaces as `_`, then 1 to 64 characters of `a-z`, `0-9`, `_`, `-` |
| Bad arguments | Accepted | `TypeError` or `ValueError` at once. `fps` must be above 0. |
| `set_frame()` | Any object | A non-empty `uint8` numpy image |
| `get_bandwidth()` | Size of the last 30 frames | Bytes per second sent, last second, all viewers |
| Delivery | Every viewer encoded every frame on a fixed clock | Each frame is encoded once and sent as it arrives. A still frame is resent once a second. |
| Before the first frame | 240x320 single-channel image | Black image at the stream's size, 320x240 without one |
| `netifaces` | Required | Gone. `0.0.0.0` binds every interface, and index links are relative. |
| Limits | None | 256 viewers, 64 per stream, a 10 s write timeout, and a Host check on localhost. See [Security](security.md). |
| Messages | Printed | Logged to the `mjpeg_streamer` logger |
| License | AGPL-3.0-or-later | Apache-2.0 |

## Command line

All `2024.2.8` options still work.

| Area | Now |
|---|---|
| Stream names of URLs | Without passwords or query strings. Names that would clash get `_2`, `_3`, and so on. |
| Lost cameras and streams | Reopened automatically |
| Local video files | Play at their own frame rate. `--loop` restarts them. |
| Ctrl+C, SIGTERM | Release every source and exit with status 0 |
| Sources whose frames are not 8-bit, such as depth cameras | Closed with an error in the log. `2024.2.8` streamed them as an all-white picture. |
| New options | `--mode`, `--grace`, `--loop`, `--auth`, `--allowed-hosts`, `--tls-cert`, `--tls-key`, `--log-level`, `--version` |
