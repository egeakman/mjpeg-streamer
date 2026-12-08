"""The HTTP server that serves streams to viewers."""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import math
import socket
import ssl
import threading
import warnings
from collections.abc import Callable, Sequence
from typing import TypeVar

from aiohttp import web

from . import _security
from .stream import BOUNDARY, REMOVAL_DATE, Stream

__all__ = ["MjpegServer", "Server"]

log: logging.Logger = logging.getLogger(__name__)

_S = TypeVar("_S", bound="Server")

CONTENT_TYPE = f"multipart/x-mixed-replace;boundary={BOUNDARY}"
_WILDCARDS = frozenset({"0.0.0.0", "::", ""})
# Viewers are ended by on_shutdown; this only bounds what is left.
_SHUTDOWN_TIMEOUT = 1.0


def _check_hosts(host: object) -> list[str]:
    if isinstance(host, str):
        return [host]
    if (
        isinstance(host, Sequence)
        and not isinstance(host, (bytes, bytearray))
        and len(host) > 0
        and all(isinstance(h, str) for h in host)
    ):
        return list(dict.fromkeys(host))
    raise TypeError(f"host must be a string or a non-empty list of strings, got {host!r}")


def _check_port(port: object) -> int:
    if not isinstance(port, int) or isinstance(port, bool):
        raise TypeError(f"port must be an int, got {port!r}")
    if not 0 <= port <= 65535:
        raise ValueError(f"port must be between 0 and 65535, got {port}")
    return port


def _check_count(name: str, value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive int, got {value!r}")
    return value


def _check_timeout(value: object) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not (value > 0 and math.isfinite(value)):
        raise ValueError(f"write_timeout must be a positive finite number or None, got {value!r}")
    return float(value)


class _Run:
    """One start of a server. Fields marked (lock) are guarded by the server's lock."""

    def __init__(self, target: Callable[[_Run], None]) -> None:
        self.thread = threading.Thread(target=target, args=(self,), name="mjpeg-server", daemon=True)
        self.ready = threading.Event()  # set once serving, or once the attempt failed or was stopped
        self.error: BaseException | None = None
        self.loop: asyncio.AbstractEventLoop | None = None  # (lock)
        self.stop_event: asyncio.Event | None = None  # (lock)
        self.stop_requested = False  # (lock)
        self.port: int | None = None  # (lock) set once every address is listening
        self.viewers: dict[Stream, set[asyncio.Task[object]]] = {}  # this run's loop thread only

    def request_stop(self) -> None:
        """Ask the run to stop. The caller holds the server's lock."""
        self.stop_requested = True
        if self.loop is not None and self.stop_event is not None:
            with contextlib.suppress(RuntimeError):  # the loop already ended
                self.loop.call_soon_threadsafe(self.stop_event.set)


_RUN_KEY = web.AppKey("mjpeg_run", _Run)


class Server:
    """An HTTP server for MJPEG streams.

    `start()` runs it on a background thread with its own event loop and returns once it listens. Viewers open
    `http://host:port/<stream name>`, and the index page at `/` links every stream. Streams can be added and
    removed while it runs, a stopped server can be started again, and it works as a context manager.

    Args:
        host: Address, or list of addresses, to listen on. `"0.0.0.0"`, `"::"` and `""` listen on every
            interface.
        port: TCP port. 0 picks a free one. Read it from `port` after `start()`. With 0, listen on IP addresses.
            A host name such as `localhost` gets a different free port for each address it resolves to, and `port`
            reports only one of them.
        max_viewers: Most viewers across all streams. More get HTTP 503.
        max_viewers_per_stream: Most viewers of one stream. More get HTTP 503.
        write_timeout: Seconds a viewer may take to accept a frame before it is disconnected, or None for no
            limit.
        auth: `(username, password)` for HTTP Basic authentication on every page, or None.
        allowed_hosts: Host names to accept, such as a reverse proxy's domain. Loopback names and the `host`
            addresses are always accepted. Without this argument, a server that listens only on loopback addresses
            accepts only loopback names, and other servers accept any name.
        ssl_context: An `ssl.SSLContext` to serve HTTPS, or None.

    Raises:
        TypeError: An argument has the wrong type.
        ValueError: An argument is out of range.
    """

    def __init__(
        self,
        host: str | Sequence[str] = "localhost",
        port: int = 8080,
        *,
        max_viewers: int = 256,
        max_viewers_per_stream: int = 64,
        write_timeout: float | None = 10.0,
        auth: tuple[str, str] | None = None,
        allowed_hosts: Sequence[str] | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self._hosts = _check_hosts(host)
        self._requested_port = _check_port(port)
        self._max_viewers = _check_count("max_viewers", max_viewers)
        self._max_per_stream = _check_count("max_viewers_per_stream", max_viewers_per_stream)
        self._write_timeout = _check_timeout(write_timeout)
        self._auth = _security.check_auth(auth)
        if allowed_hosts is not None:
            self._allowed_hosts: frozenset[str] | None = (
                frozenset(h.lower() for h in _check_hosts(allowed_hosts))
                | frozenset(h.lower() for h in self._hosts if h not in _WILDCARDS)
                | _security.LOOPBACK_NAMES
            )
        else:
            self._allowed_hosts = _security.default_allowed_hosts(self._hosts)
        if ssl_context is not None and not isinstance(ssl_context, ssl.SSLContext):
            raise TypeError("ssl_context must be an ssl.SSLContext or None")
        self._ssl_context = ssl_context
        self._lock = threading.Lock()  # guards _streams, _run and the (lock) fields of a run
        self._streams: dict[str, Stream] = {}
        self._run: _Run | None = None

    def add_stream(self, stream: Stream) -> None:
        """Serve `stream` at `/<stream.name>`. Allowed while the server runs.

        Raises:
            TypeError: `stream` is not a `Stream`.
            ValueError: A stream with the same name is already served.
        """
        if not isinstance(stream, Stream):
            raise TypeError(f"expected a Stream, got {type(stream).__name__}")
        with self._lock:
            if stream.name in self._streams:
                raise ValueError(f"A stream with the name /{stream.name} already exists")
            self._streams[stream.name] = stream

    def remove_stream(self, stream: Stream | str) -> None:
        """Stop serving a stream and disconnect its viewers. Allowed while the server runs.

        Args:
            stream: The stream, or its name as given to `Stream` or as it appears in the URL.

        Raises:
            KeyError: No stream has that name.
        """
        with self._lock:
            if isinstance(stream, Stream):
                name = stream.name
            else:
                match = next((s.name for s in self._streams.values() if stream in (s.name, s._given_name)), None)
                name = stream if match is None else match
            removed = self._streams.pop(name, None)
            if removed is None:
                raise KeyError(f"no stream named {name!r}")
            run = self._run
            if run is not None and run.loop is not None:
                # If the loop is already ending, its viewers are being disconnected anyway.
                with contextlib.suppress(RuntimeError):
                    run.loop.call_soon_threadsafe(self._disconnect, run, removed)

    @property
    def streams(self) -> list[Stream]:
        with self._lock:
            return list(self._streams.values())

    def is_running(self) -> bool:
        """Return whether the server is listening."""
        with self._lock:
            run = self._run
            return run is not None and run.port is not None and not run.stop_requested

    @property
    def port(self) -> int:
        """The port being served. After `start()` it is the real port when 0 was requested."""
        with self._lock:
            run = self._run
            if run is not None and run.port is not None:
                return run.port
            return self._requested_port

    def start(self, timeout: float = 10.0) -> None:
        """Start serving in the background and return once listening.

        A call while a start is in progress waits for that start. A call while the server runs does nothing.

        Args:
            timeout: Seconds to wait for the server to listen.

        Raises:
            OSError: An address cannot be bound, for example because the port is in use.
            TimeoutError: The server did not listen within `timeout`.
            RuntimeError: The server is still stopping after an earlier `stop()`.
        """
        with self._lock:
            run = self._run
            if run is not None and run.stop_requested:
                if run.thread.is_alive():
                    raise RuntimeError("the server is still stopping; call stop() again before starting it")
                run = self._run = None  # an earlier run that was stopped or abandoned has ended
            starting_here = run is None
            if starting_here:
                run = self._run = _Run(self._thread_main)
                # Started under the lock, so stop() never sees a run whose thread is not started yet. The new
                # thread does not take this lock before Thread.start() returns, so this cannot deadlock.
                try:
                    run.thread.start()
                except BaseException:
                    # If the thread was launched anyway, it sees this as soon as it publishes its loop and ends
                    # before binding anything.
                    run.request_stop()
                    if run.thread.ident is None:
                        self._run = None
                    raise
        try:
            ready = run.ready.wait(timeout)
        except BaseException:  # Ctrl+C while waiting must not leave a server running behind the caller
            if starting_here:
                with self._lock:
                    run.request_stop()
            raise
        if not ready:
            if starting_here:  # only the caller that started a run may abandon it
                with self._lock:
                    # The run ends itself once its loop exists. It stays tracked until then, so stop() can
                    # still join it and a new start() waits for it instead of racing it for the port.
                    run.request_stop()
            raise TimeoutError(f"the server did not start within {timeout} s")
        if run.error is not None:
            run.thread.join()
            with self._lock:
                if self._run is run:
                    self._run = None
            if starting_here:
                raise run.error
            raise RuntimeError("the server failed to start") from run.error
        with self._lock:
            stopped = run.stop_requested
        if stopped and not starting_here:
            raise RuntimeError("the start this call was waiting for was stopped or abandoned")
        if not stopped and starting_here:
            log.info("Serving %s", ", ".join(self.urls()))

    def stop(self, timeout: float = 10.0) -> None:
        """Disconnect every viewer, close the sockets and end the server thread.

        Safe to call from any thread except the server's own, also while `start()` runs. Does nothing if the
        server is not running.

        Args:
            timeout: Seconds to wait for the server thread to end.
        """
        with self._lock:
            run = self._run
            if run is None:
                return
            if threading.current_thread() is run.thread:
                raise RuntimeError("stop() cannot be called from the server's own thread")
            run.request_stop()
        run.thread.join(timeout)
        if run.thread.is_alive():
            log.warning("The server thread did not end within %s s; call stop() again", timeout)
            return
        with self._lock:
            if self._run is run:
                self._run = None

    def __enter__(self: _S) -> _S:  # noqa: PYI019 - typing.Self needs Python 3.11
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    def urls(self) -> list[str]:
        """Return the index URL of each address served.

        A stream's URL is an index URL plus the stream's name.
        """
        scheme = "https" if self._ssl_context is not None else "http"
        port = self.port
        names: list[str] = []
        for host in self._hosts:
            if host in _WILDCARDS:
                names += ["localhost", socket.gethostname()]
            else:
                names.append(f"[{host}]" if ":" in host else host)
        return [f"{scheme}://{name}:{port}/" for name in dict.fromkeys(names)]

    def _thread_main(self, run: _Run) -> None:
        try:
            asyncio.run(self._main(run))
        except BaseException as exc:
            if not run.ready.is_set():
                run.error = exc
            else:
                log.exception("The server stopped unexpectedly")
                with self._lock:
                    run.stop_requested = True  # lets start() run the server again
        finally:
            run.ready.set()

    async def _main(self, run: _Run) -> None:
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        with self._lock:  # publish the loop first, so stop() and remove_stream() can reach it from now on
            run.loop, run.stop_event = loop, stop_event
            if run.stop_requested:
                return
        app = web.Application(middlewares=_security.middlewares(allowed_hosts=self._allowed_hosts, auth=self._auth))
        app[_RUN_KEY] = run
        app.router.add_get("/", self._index)
        app.router.add_get("/{name}", self._stream, allow_head=False)  # an endless body cannot answer HEAD
        app.on_shutdown.append(self._disconnect_all)
        runner = web.AppRunner(
            app,
            handler_cancellation=True,
            access_log=None,
            shutdown_timeout=_SHUTDOWN_TIMEOUT,
            # aiohttp's default of about an hour lets idle clients exhaust a small board's file descriptors. 75 s stays
            # above the 60 s keep-alive of common proxies.
            keepalive_timeout=75,
        )
        await runner.setup()
        try:
            port = self._requested_port
            for host in self._hosts:
                site = web.TCPSite(runner, host or None, port, ssl_context=self._ssl_context)
                await site.start()
                port = site.port  # later hosts reuse the first host's port, which matters for port 0
            with self._lock:
                run.port = port
            run.ready.set()
            await stop_event.wait()
        finally:
            await runner.cleanup()  # on_shutdown ends the viewers first, so this does not wait on them

    async def _index(self, request: web.Request) -> web.Response:
        with self._lock:
            names = sorted(self._streams)
        links = "".join(
            f"<a href='/{html.escape(name, quote=True)}'>/{html.escape(name)}</a>\n<br>\n" for name in names
        )
        return web.Response(
            text="<h2>Available streams:</h2>" + links, content_type="text/html", headers=_security.INDEX_HEADERS
        )

    async def _stream(self, request: web.Request) -> web.StreamResponse:
        run = request.app[_RUN_KEY]
        name = request.match_info["name"]
        with self._lock:
            stream = self._streams.get(name)
        if stream is None:
            raise web.HTTPNotFound(text=f"No stream named {name!r}")
        total = sum(len(v) for v in run.viewers.values())
        if len(run.viewers.get(stream, ())) >= self._max_per_stream or total >= self._max_viewers:
            return web.Response(status=503, text="Too many viewers", headers={"Retry-After": "5"})
        viewers = run.viewers.setdefault(stream, set())  # after the caps, so a 503 leaves no entry
        task = asyncio.current_task()
        if task is None:  # pragma: no cover - aiohttp always runs handlers in a task
            raise RuntimeError("handler is not running in a task")
        viewers.add(task)
        try:
            return await self._serve(request, stream)
        finally:
            viewers.discard(task)
            if not viewers and run.viewers.get(stream) is viewers:
                del run.viewers[stream]  # removed streams must not stay referenced for the whole run

    async def _serve(self, request: web.Request, stream: Stream) -> web.StreamResponse:
        response = web.StreamResponse(
            status=200, reason="OK", headers={"Content-Type": CONTENT_TYPE, **_security.STREAM_HEADERS}
        )
        await response.prepare(request)
        loop = asyncio.get_running_loop()
        fanout = None
        try:
            fanout = stream._join()
            part = await stream._next_part()  # the first frame goes out right away
            while True:
                timer = None
                if self._write_timeout is not None and request.transport is not None:
                    timer = loop.call_later(self._write_timeout, request.transport.abort)
                try:
                    await response.write(part)
                finally:
                    if timer is not None:
                        timer.cancel()
                fanout.sent += len(part)
                part = await fanout.next_part()  # shared by every viewer on this loop
        except ConnectionError:
            log.debug("Viewer of %r disconnected (%s)", stream.name, request.remote)
        except asyncio.CancelledError:  # the viewer disconnected or the server is stopping
            log.debug("Viewer of %r disconnected (%s)", stream.name, request.remote)
            if request.transport is not None:
                # A stalled viewer's socket would otherwise wait for its full send buffer to drain.
                request.transport.abort()
            raise
        finally:
            if fanout is not None:
                stream._leave(fanout)
        return response

    @staticmethod
    def _disconnect(run: _Run, stream: Stream) -> None:
        for task in list(run.viewers.get(stream, ())):
            task.cancel()

    @staticmethod
    async def _disconnect_all(app: web.Application) -> None:
        run = app[_RUN_KEY]
        tasks = [task for viewers in run.viewers.values() for task in viewers]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class MjpegServer(Server):
    """Deprecated alias of `Server`, removed in the first release on or after 2028-01-01."""

    def __init__(
        self,
        host: str | Sequence[str] = "localhost",
        port: int = 8080,
        *,
        max_viewers: int = 256,
        max_viewers_per_stream: int = 64,
        write_timeout: float | None = 10.0,
        auth: tuple[str, str] | None = None,
        allowed_hosts: Sequence[str] | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        warnings.warn(
            f"MjpegServer is deprecated and will be removed in the first release on or after {REMOVAL_DATE}; "
            "use Server instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        super().__init__(
            host,
            port,
            max_viewers=max_viewers,
            max_viewers_per_stream=max_viewers_per_stream,
            write_timeout=write_timeout,
            auth=auth,
            allowed_hosts=allowed_hosts,
            ssl_context=ssl_context,
        )
