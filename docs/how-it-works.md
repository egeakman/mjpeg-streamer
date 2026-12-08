# How it works

```mermaid
flowchart LR
    producer["Your code<br>or a ManagedStream thread"] -- "set_frame()" --> stream["Stream<br>latest frame"]
    stream -- "new frame" --> pool["Encoder threads<br>resize + JPEG, once"]
    pool --> fanout["Delivery task<br>one per server loop"]
    fanout --> v1["Viewer"]
    fanout --> v2["Viewer"]
    fanout --> v3["Viewer"]
    subgraph server ["Server thread: aiohttp event loop"]
        fanout
        v1
        v2
        v3
    end
```

| Part | Behavior |
|---|---|
| `Server` | [aiohttp](https://docs.aiohttp.org/) on a background thread with its own event loop. `start()` returns once the server listens. `stop()` works from any thread and disconnects every viewer. |
| `Stream.set_frame()` | Returns at once from any thread. The array is used without a copy, so pass a new one each time. |
| Encoding | Each new frame is resized and encoded once, on up to 4 encoder threads, whatever the number of viewers or servers. |
| Delivery | A new frame goes out as soon as it arrives, at most `fps` times a second. Without new frames, the latest one is resent every second. |
| Slow viewers | They skip frames instead of falling behind. After `write_timeout` seconds without progress, the server disconnects them. |
| Before the first frame | Viewers get a black picture at the stream's size, or 320x240 without a size. |
| `ManagedStream` | One capture thread per stream. It sleeps without viewers in the on-demand modes. |
