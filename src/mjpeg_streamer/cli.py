"""The `mjpeg-streamer` command."""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import signal
import ssl
import sys
import threading
from collections.abc import Sequence

from . import __version__
from ._security import safe_source
from .managed import MODES, ManagedStream
from .server import Server

_UNSAFE = re.compile(r"[^0-9a-zA-Z]+")
_MAX_NAME = 64


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mjpeg-streamer", description="Serve cameras, video files and network streams as MJPEG over HTTP."
    )
    parser.add_argument("--host", action="append", help="Address to listen on (repeatable; default localhost)")
    parser.add_argument(
        "--allowed-hosts",
        nargs="+",
        action="extend",
        metavar="HOST",
        help="Host names to accept, such as a reverse proxy's domain",
    )
    parser.add_argument("--port", type=int, default=8080, help="Port to listen on (default 8080)")
    parser.add_argument("--prefix", type=str, default="source", help="Name prefix for the streams")
    parser.add_argument(
        "--source",
        "-s",
        action="append",
        nargs="+",
        help="Camera index, video file or URL to stream (repeatable; default camera 0)",
    )
    parser.add_argument("--width", type=int, default=640, help="Stream width in pixels (default 640)")
    parser.add_argument("--height", type=int, default=480, help="Stream height in pixels (default 480)")
    parser.add_argument("--quality", "-q", type=int, default=50, help="JPEG quality, 1-100 (default 50)")
    parser.add_argument("--fps", type=int, default=30, help="Frames per second sent to viewers (default 30)")
    parser.add_argument(
        "--show-bandwidth", action="store_true", help="Show the bandwidth used by each stream in kilobytes per second"
    )
    parser.add_argument(
        "--mode",
        choices=MODES,
        default="always",
        help="When sources are read: always, or only while watched (fast keeps them open, full closes them)",
    )
    parser.add_argument("--loop", action="store_true", help="Restart local video files when they end")
    parser.add_argument(
        "--grace", type=float, default=5.0, help="Seconds without viewers before full-on-demand closes a source"
    )
    parser.add_argument(
        "--auth",
        metavar="USER:PASSWORD",
        default=os.environ.get("MJPEG_STREAMER_AUTH"),
        help="Require HTTP Basic auth (or set MJPEG_STREAMER_AUTH, which keeps it out of the process list)",
    )
    parser.add_argument("--tls-cert", metavar="PATH", help="Serve HTTPS with this certificate (PEM)")
    parser.add_argument("--tls-key", metavar="PATH", help="Private key for --tls-cert (PEM)")
    parser.add_argument("--log-level", choices=["debug", "info", "warning", "error"], default="warning")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def parse_source(raw: str | int) -> int | str:
    """Return a camera index for an all-digit source, otherwise the source unchanged."""
    if isinstance(raw, int):
        return raw
    return int(raw) if raw.isascii() and raw.isdigit() else raw


def stream_name(prefix: str, source: int | str) -> str:
    """Return `<prefix>_<source>` with punctuation as `_`, without URL credentials, queries or fragments."""
    shown = safe_source(source)
    name = f"{_UNSAFE.sub('_', prefix)}_{_UNSAFE.sub('_', shown)}".lower()
    if len(name) > _MAX_NAME:  # keep it a valid stream name, still distinct per source
        digest = hashlib.sha1(shown.encode()).hexdigest()[:8]
        name = f"{name[: _MAX_NAME - 9]}_{digest}"
    return name


def unique_names(prefix: str, sources: Sequence[int | str]) -> dict[str, int | str]:
    """Map a unique stream name to each source, in order.

    Sources that would share a name get `_2`, `_3` and so on.
    """
    names: dict[str, int | str] = {}
    for source in sources:
        base = name = stream_name(prefix, source)
        number = 1
        while name in names:
            number += 1
            suffix = f"_{number}"
            name = base[: _MAX_NAME - len(suffix)] + suffix
        names[name] = source
    return names


def print_banner(server: Server) -> None:
    names = [stream.name for stream in server.streams]
    for index in server.urls():
        print(f"\nStreams index: {index}")
        print("Available streams:\n")
        for name in names:
            print(f"{index}{name}")
        print("--------------------------------\n")
    print("\nPress Ctrl+C to stop the server\n", flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    raw_sources = [item for group in args.source or [["0"]] for item in group]
    sources = list(dict.fromkeys(parse_source(s) for s in raw_sources))  # keeps the order given
    names = unique_names(args.prefix, sources)

    auth = None
    if args.auth is not None:
        user, sep, password = args.auth.partition(":")
        if not sep:
            parser.error("--auth and MJPEG_STREAMER_AUTH must look like USER:PASSWORD")
        auth = (user, password)
    ssl_context = None
    if args.tls_cert or args.tls_key:
        if not (args.tls_cert and args.tls_key):
            parser.error("--tls-cert and --tls-key go together")
        ssl_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ssl_context.load_cert_chain(args.tls_cert, args.tls_key)

    try:
        server = Server(
            args.host or ["localhost"],
            args.port,
            auth=auth,
            allowed_hosts=args.allowed_hosts,
            ssl_context=ssl_context,
        )
        streams = [
            ManagedStream(
                name,
                source,
                size=(args.width, args.height),
                quality=args.quality,
                fps=args.fps,
                mode=args.mode,
                loop=args.loop,
                grace=args.grace,
            )
            for name, source in names.items()
        ]
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))
    for stream in streams:
        server.add_stream(stream)

    # Shut down on SIGTERM as on Ctrl+C. As PID 1 in a container, a process without a handler ignores SIGTERM.
    on_main_thread = threading.current_thread() is threading.main_thread()  # signal.signal() works only there
    previous_handler = signal.signal(signal.SIGTERM, signal.default_int_handler) if on_main_thread else None
    done = threading.Event()
    try:
        for stream in streams:
            stream.start()
        try:
            server.start()
        except OSError as exc:
            print(f"mjpeg-streamer: cannot listen on port {args.port}: {exc}", file=sys.stderr)
            return 1
        print_banner(server)
        while not done.wait(1.0):  # sleeps; Ctrl+C interrupts it
            if args.show_bandwidth:
                line = " | ".join(f"{s.name}: {round(s.get_bandwidth() / 1024, 2)} KB/s" for s in streams)
                print(f"{line}\x1b[K", end="\r", flush=True)
    except KeyboardInterrupt:
        print()
    finally:
        if on_main_thread:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)  # a repeated SIGTERM must not cut the cleanup short
        server.stop()
        _stop_all(streams)
        if on_main_thread:
            signal.signal(signal.SIGTERM, previous_handler if previous_handler is not None else signal.SIG_DFL)
    return 0


def _stop_all(streams: Sequence[ManagedStream]) -> None:
    """Stop the streams in parallel, so one stuck source cannot hold up the others."""
    stoppers = [threading.Thread(target=stream.stop, name=f"mjpeg-stop:{stream.name}") for stream in streams]
    for stopper in stoppers:
        stopper.start()
    for stopper in stoppers:
        stopper.join()


if __name__ == "__main__":
    sys.exit(main())
