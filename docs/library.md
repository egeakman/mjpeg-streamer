# Library

| Class | Use it when |
|---|---|
| [`Stream`](api.md#mjpeg_streamer.Stream) | Your code produces the frames, for example after running a detector |
| [`ManagedStream`](api.md#mjpeg_streamer.ManagedStream) | mjpeg-streamer should read the camera, file or URL itself |
| [`Server`](api.md#mjpeg_streamer.Server) | Always: it serves one or more streams |

## Stream frames you produce

```python
import cv2

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)  # capture at the size you stream
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
stream = Stream("my_camera", size=(640, 480), quality=50, fps=30)

server = Server("localhost", 8080)
server.add_stream(stream)
server.start()

try:
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        stream.set_frame(frame)
except KeyboardInterrupt:
    pass
finally:
    server.stop()
    cap.release()
```

The stream plays at <http://localhost:8080/my_camera>. The index at <http://localhost:8080/> lists every stream.

## Let mjpeg-streamer read the source

```python
from mjpeg_streamer import ManagedStream, Server

stream = ManagedStream("camera", source=0, size=(640, 480), mode="full-on-demand")

with stream, Server("localhost", 8080) as server:
    server.add_stream(stream)
    input("Press Enter to stop\n")
```

## On-demand capture

| `mode` | Source without viewers | First frame for a new viewer | Good for |
|---|---|---|---|
| `"always"`, the default | open and read | immediate | lowest latency |
| `"fast-on-demand"` | open, not read | immediate | no CPU while idle |
| `"full-on-demand"` | closed after `grace` seconds | once the source reopens | freeing the camera, saving power |

Both on-demand modes use no CPU while nobody watches.

## Common tasks

| Task | How |
|---|---|
| Serve on the LAN | `Server("0.0.0.0", 8080)`, and read [Security](security.md) first |
| Several addresses | `Server(["127.0.0.1", "::1"], 8080)` |
| Several servers, one stream | Add the same `Stream` to each server. It is still encoded once per frame. |
| Add or remove streams while running | `server.add_stream(s)`, `server.remove_stream(s)` |
| Change size, quality or fps while running | `stream.size = (1280, 720)`, `stream.quality = 80`, `stream.fps = 15` |
| Bandwidth | `stream.get_bandwidth()`, in bytes per second over the last second, all viewers |
| Latest frame or JPEG | `stream.latest_frame()`, `stream.latest_jpeg()` |
| Random free port | `Server("127.0.0.1", 0)`, then `server.port` after `start()`. Use an IP address, because `localhost` gets a different port on each of its addresses. |

The [examples](https://github.com/egeakman/mjpeg-streamer/tree/main/examples) directory has a runnable script for
each of these. Every example runs in CI against a simulated camera.
