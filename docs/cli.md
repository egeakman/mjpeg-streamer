# Command line

```bash
mjpeg-streamer -s 0 -s "video file.mp4" --prefix "ender 3 pro" --quality 75 --fps 24 --show-bandwidth
```

```text
Streams index: http://localhost:8080/
Available streams:

http://localhost:8080/ender_3_pro_0
http://localhost:8080/ender_3_pro_video_file_mp4
```

## Options

| Option | Default | |
|---|---|---|
| `-s`, `--source` | `0` | Camera index, video file, device path or URL. Repeat for more sources. |
| `--host` | `localhost` | Address to listen on. Repeat for more. `0.0.0.0` listens on every address. |
| `--allowed-hosts` | off | Host names to accept, such as a reverse proxy's domain: `--allowed-hosts cam.example.com cam.lan`. See [Security](security.md). |
| `--port` | `8080` | Port to listen on |
| `--prefix` | `source` | Start of each stream name |
| `--width`, `--height` | `640`, `480` | Size of the streamed picture |
| `-q`, `--quality` | `50` | JPEG quality, 1 to 100 |
| `--fps` | `30` | Most frames per second sent to each viewer |
| `--mode` | `always` | `always`, `fast-on-demand` or `full-on-demand`, see [on-demand capture](library.md#on-demand-capture) |
| `--grace` | `5` | Seconds without viewers before `full-on-demand` closes a source |
| `--loop` | off | Restart local video files when they end |
| `--auth USER:PASSWORD` | off | Require HTTP Basic authentication. `MJPEG_STREAMER_AUTH` works too and stays out of the process list. |
| `--tls-cert`, `--tls-key` | off | Serve HTTPS with this certificate and key, in PEM format |
| `--show-bandwidth` | off | Show each stream's outgoing bandwidth |
| `--log-level` | `warning` | `debug`, `info`, `warning` or `error` |
| `--version` | | Print the version |

## Sources and stream names

| Source | Example | Behavior |
|---|---|---|
| Camera index | `0`, `1` | Captured at `--width` x `--height`. Reopened after errors. |
| Device path | `/dev/video2` | Like a camera index |
| Local video file | `clip.mp4` | Plays at its own frame rate. `--loop` restarts it. |
| Remote video file, image sequence | `https://host/clip.mp4`, `img_%04d.png` | Plays as fast as it decodes and starts over when it ends |
| URL or pipeline | `rtsp://user:pass@cam/live` | Reopened after errors |

- Streams are named `<prefix>_<source>`, with punctuation as `_`, so `-s 0 --prefix cam` serves `/cam_0`.
- Passwords, query strings and fragments stay out of names, the index page and the log.
- Sources that would share a name get `_2`, `_3` and so on.
- Failed sources are retried after 0.5 s, doubling up to 10 s.

## Run as a service

Ctrl+C and SIGTERM both release every source and exit with status 0.

| Supervisor | Note |
|---|---|
| [systemd](https://systemd.io/) | Works as is |
| [Docker](https://www.docker.com/) | Use the exec form `CMD ["mjpeg-streamer", ...]`, or `docker run --init`, so the process gets SIGTERM |

```ini
# /etc/systemd/system/mjpeg-streamer.service
[Unit]
Description=mjpeg-streamer
After=network-online.target

[Service]
ExecStart=/usr/local/bin/mjpeg-streamer --host 0.0.0.0 -s 0
Environment=MJPEG_STREAMER_AUTH=viewer:change-me
Restart=on-failure

[Install]
WantedBy=multi-user.target
```
