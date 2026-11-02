"""Benchmark ManagedStream modes: idle cost, time to first frame, and delivery with viewers.

    uv run python benchmarks/ondemand.py [--size 640x480] [--quality 50] [--modes always fast-on-demand full-on-demand]

For each mode it starts a server (in its own process, so its CPU is measured alone) whose ManagedStream reads a
generated, looping 30 fps video file, then measures:
- idle CPU: server CPU with nobody watching (full-on-demand should be close to zero: the file is closed)
- first frame: time from a viewer connecting until it has received a frame from the source (the black placeholder
  sent while a closed source reopens does not count)
- fps and CPU with 1 and 5 viewers
"""

import argparse
import http.client
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import psutil

BOUNDARY = b"--image-boundary"


def make_video(
    path: Path, width: int, height: int, seconds: int = 10, fps: int = 30
) -> None:
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (width, height)
    )
    rng = np.random.default_rng(0)
    y, x = np.mgrid[0:height, 0:width]
    for i in range(seconds * fps):
        base = np.dstack(
            [
                (x * 255 / width + i * 4) % 256,
                (y * 255 / height + i * 3) % 256,
                (x + y + i) % 256,
            ]
        )
        writer.write(
            np.clip(base + rng.normal(0, 6, base.shape), 0, 255).astype(np.uint8)
        )
    writer.release()


def serve(args: argparse.Namespace) -> None:
    from mjpeg_streamer import ManagedStream, Server

    width, height = (int(v) for v in args.size.split("x"))
    stream = ManagedStream(
        "bench",
        args.video,
        size=(width, height),
        quality=args.quality,
        mode=args.mode,
        loop=True,
        grace=1.0,
    )
    with stream, Server("127.0.0.1", args.port) as server:
        server.add_stream(stream)
        threading.Event().wait()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_port(port: int) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise TimeoutError(port)


def cpu_over(proc: psutil.Process, seconds: float) -> float:
    start, t0 = proc.cpu_times(), time.monotonic()
    time.sleep(seconds)
    end = proc.cpu_times()
    return (
        100
        * ((end.user + end.system) - (start.user + start.system))
        / (time.monotonic() - t0)
    )


def watch(port: int, seconds: float, out: dict, placeholder: bytes = b"") -> None:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    started = time.monotonic()
    conn.request("GET", "/bench")
    response = conn.getresponse()
    buffer, frames, first = b"", 0, None
    until = started + seconds
    while time.monotonic() < until:
        chunk = response.read1(65536)
        if not chunk:
            break
        buffer += chunk
        while True:
            start = buffer.find(BOUNDARY)
            head_end = buffer.find(b"\r\n\r\n", start)
            if start < 0 or head_end < 0:
                break
            length = int(
                buffer[start:head_end]
                .lower()
                .split(b"content-length:")[1]
                .split(b"\r\n")[0]
            )
            if len(buffer) < head_end + 4 + length:
                break
            frames += 1
            body = buffer[head_end + 4 : head_end + 4 + length]
            if first is None and body != placeholder:
                first = time.monotonic() - started
            buffer = buffer[head_end + 4 + length :]
    conn.close()
    out.update(frames=frames, first=first, elapsed=time.monotonic() - started)


def run_mode(mode: str, video: Path, size: str, quality: int) -> dict:
    from mjpeg_streamer import Stream

    width, height = (int(v) for v in size.split("x"))
    placeholder = Stream("p", size=(width, height), quality=quality).latest_jpeg()
    port = free_port()
    server = subprocess.Popen(
        [
            sys.executable,
            __file__,
            "--serve",
            "--video",
            str(video),
            "--port",
            str(port),
            "--mode",
            mode,
            "--size",
            size,
            "--quality",
            str(quality),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_port(port)
        proc = psutil.Process(server.pid)
        time.sleep(1.5)  # let start-up settle (and full-on-demand stay closed)
        result = {"mode": mode, "idle_cpu": cpu_over(proc, 3.0)}
        first: dict = {}
        watch(port, 3.0, first, placeholder)
        result["first_frame_ms"] = (
            1000 * first["first"] if first.get("first") is not None else None
        )
        time.sleep(
            1.5
        )  # full-on-demand: past the 1 s grace, so the next viewer starts cold again
        for viewers in (1, 5):
            outs = [{} for _ in range(viewers)]
            threads = [
                threading.Thread(target=watch, args=(port, 4.0, o)) for o in outs
            ]
            for t in threads:
                t.start()
            time.sleep(1.0)
            cpu = cpu_over(proc, 2.5)
            for t in threads:
                t.join()
            result[f"fps_{viewers}"] = min(o["frames"] / o["elapsed"] for o in outs)
            result[f"cpu_{viewers}"] = cpu
        return result
    finally:
        server.kill()
        server.wait()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--video", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--mode", help=argparse.SUPPRESS)
    parser.add_argument("--size", default="640x480")
    parser.add_argument("--quality", type=int, default=50)
    parser.add_argument(
        "--modes", nargs="+", default=["always", "fast-on-demand", "full-on-demand"]
    )
    args = parser.parse_args()
    if args.serve:
        serve(args)
        return
    width, height = (int(v) for v in args.size.split("x"))
    with tempfile.TemporaryDirectory() as tmp:
        video = Path(tmp) / "source.avi"
        make_video(video, width, height)
        print(f"ManagedStream from a 30 fps {args.size} file, quality {args.quality}")
        print(
            "| Mode | Idle CPU | First frame | fps (1 / 5 viewers) | CPU (1 / 5 viewers) |"
        )
        print("|---|---|---|---|---|")
        for mode in args.modes:
            r = run_mode(mode, video, args.size, args.quality)
            first = (
                f"{r['first_frame_ms']:.0f} ms"
                if r["first_frame_ms"] is not None
                else "n/a"
            )
            print(
                f"| {mode} | {r['idle_cpu']:.1f}% | {first} | {r['fps_1']:.1f} / {r['fps_5']:.1f} "
                f"| {r['cpu_1']:.0f}% / {r['cpu_5']:.0f}% |",
                flush=True,
            )


if __name__ == "__main__":
    main()
