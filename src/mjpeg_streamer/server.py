"""The HTTP server that serves streams.

Lifecycle
---------
Each `start()` creates a run: one thread with its own event loop. `start()` returns once every address is
listening and raises bind errors in the caller. `stop()` may be called from any other thread, also while the server
is still starting: the run notices the request as soon as its loop exists. Stopping ends every viewer's handler
(aiohttp cannot end endless streaming responses by itself), cleans up the runner and joins the thread. A stopped
server can be started again. Streams are looked up by name on each request, so they can be added and removed at
any time.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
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

log = logging.getLogger(__name__)

_S = TypeVar("_S", bound="Server")

CONTENT_TYPE = f"multipart/x-mixed-replace;boundary={BOUNDARY}"
_WILDCARDS = frozenset(
    {"0.0.0.0", "::", ""}
)  # binding every interface is what these mean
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
        return list(dict.fromkeys(host))  # a copy: the caller's list is never changed
    raise TypeError(
        f"host must be a string or a non-empty list of strings, got {host!r}"
    )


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
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise ValueError(
            f"write_timeout must be a positive number or None, got {value!r}"
        )
    return float(value)


class _Run:
    """One start of a server. Fields marked (lock) are guarded by the server's lock."""

    def __init__(self, target: Callable[[_Run], None]) -> None:
        self.thread = threading.Thread(
            target=target, args=(self,), name="mjpeg-server", daemon=True
        )
        self.ready = (
            threading.Event()
        )  # set once serving, or once the attempt failed or was stopped
        self.error: BaseException | None = None
        self.loop: asyncio.AbstractEventLoop | None = None  # (lock)
        self.stop_event: asyncio.Event | None = None  # (lock)
        self.stop_requested = False  # (lock)
        self.port: int | None = None  # (lock) set once every address is listening
        self.viewers: dict[
            Stream, set[asyncio.Task]
        ] = {}  # this run's loop thread only

    def request_stop(self) -> None:
        """Ask the run to stop; call with the server's lock held."""
        self.stop_requested = True
        if self.loop is not None and self.stop_event is not None:
            try:
                self.loop.call_soon_threadsafe(self.stop_event.set)
            except RuntimeError:  # the loop already ended
                pass


_RUN_KEY = web.AppKey("mjpeg_run", _Run)


class Server:
    """An MJPEG server: add streams, start it, and viewers open `http://host:port/<stream name>`.

    Args:
        host: Address, or list of addresses, to listen on. "0.0.0.0", "::" or "" listen on every interface.
        port: TCP port; 0 picks a free one (see `port` after `start()`). With 0 and a host that resolves to
            several addresses (e.g. "localhost" on IPv4 and IPv6), the OS may pick a different port for each;
            `port` is the first address's. Use a fixed port or a single address if that matters.
        max_viewers: Most viewers across all streams; more get HTTP 503.
        max_viewers_per_stream: Most viewers of one stream; more get HTTP 503.
        write_timeout: Seconds a viewer may take to accept one frame before it is disconnected, or None.
        auth: Optional (username, password) for HTTP Basic authentication on every page.
        allowed_hosts: Host header values to accept. Defaults to loopback names when listening only on loopback,
            otherwise any.
        ssl_context: An `ssl.SSLContext` to serve HTTPS.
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
        self._max_per_stream = _check_count(
            "max_viewers_per_stream", max_viewers_per_stream
        )
        self._write_timeout = _check_timeout(write_timeout)
        self._auth = _security.check_auth(auth)
        if allowed_hosts is not None:
            self._allowed_hosts: frozenset[str] | None = frozenset(
                h.lower() for h in _check_hosts(allowed_hosts)
            ) | frozenset(h.lower() for h in self._hosts if h not in _WILDCARDS)
        else:
            self._allowed_hosts = _security.default_allowed_hosts(self._hosts)
        if ssl_context is not None and not isinstance(ssl_context, ssl.SSLContext):
            raise TypeError("ssl_context must be an ssl.SSLContext or None")
        self._ssl_context = ssl_context
        self._lock = (
            threading.Lock()
        )  # guards _streams, _run and the (lock) fields of a run
        self._streams: dict[str, Stream] = {}
        self._run: _Run | None = None

    # Streams --------------------------------------------------------------------------------------------------

    def add_stream(self, stream: Stream) -> None:
        """Serve `stream` at /<stream.name>. Allowed while the server runs."""
        if not isinstance(stream, Stream):
            raise TypeError(f"expected a Stream, got {type(stream).__name__}")
        with self._lock:
            if stream.name in self._streams:
                raise ValueError(
                    f"A stream with the name /{stream.name} already exists"
                )
            self._streams[stream.name] = stream

    def remove_stream(self, stream: Stream | str) -> None:
        """Stop serving a stream (by object or name) and disconnect its viewers. Allowed while the server runs."""
        name = stream.name if isinstance(stream, Stream) else stream
        with self._lock:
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

    # Lifecycle ------------------------------------------------------------------------------------------------

    def is_running(self) -> bool:
        with self._lock:
            run = self._run
            return run is not None and run.port is not None and not run.stop_requested

    @property
    def port(self) -> int:
        """The port being served; after `start()` this is the real one when 0 was requested."""
        with self._lock:
            run = self._run
            if run is not None and run.port is not None:
                return run.port
            return self._requested_port

    def start(self, timeout: float = 10.0) -> None:
        """Start serving in the background. Returns once listening; raises bind errors (e.g. port in use).

        Calling it while the server is starting waits for that start; while it is running, does nothing.
        """
        with self._lock:
            run = self._run
            if run is not None and run.stop_requested:
                if run.thread.is_alive():
                    raise RuntimeError(
                        "the server is still stopping; call stop() again before starting it"
                    )
                run = self._run = (
                    None  # an earlier run that was stopped or abandoned has ended
                )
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
        except (
            BaseException
        ):  # e.g. Ctrl+C while waiting: do not leave a server running behind the caller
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
            raise RuntimeError(
                "the start this call was waiting for was stopped or abandoned"
            )
        if not stopped and starting_here:
            log.info("Serving %s", ", ".join(self.urls()))

    def stop(self, timeout: float = 10.0) -> None:
        """Disconnect every viewer, close the sockets and end the server thread.

        Safe to call from any thread except the server's own, also while `start()` is still running. Does
        nothing if the server is not running.
        """
        with self._lock:
            run = self._run
            if run is None:
                return
            if threading.current_thread() is run.thread:
                raise RuntimeError(
                    "stop() cannot be called from the server's own thread"
                )
            run.request_stop()
        run.thread.join(timeout)
        if run.thread.is_alive():
            log.warning(
                "The server thread did not end within %s s; call stop() again", timeout
            )
            return
        with self._lock:
            if self._run is run:
                self._run = None

    def __enter__(self: _S) -> _S:  # noqa: PYI019 - typing.Self needs 3.11, the floor is 3.10
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    def urls(self) -> list[str]:
        """The index URL for each address served; a stream's URL is this plus its name."""
        scheme = "https" if self._ssl_context is not None else "http"
        port = self.port
        names: list[str] = []
        for host in self._hosts:
            if host in _WILDCARDS:
                names += ["localhost", socket.gethostname()]
            else:
                names.append(f"[{host}]" if ":" in host else host)
        return [f"{scheme}://{name}:{port}/" for name in dict.fromkeys(names)]

    # Server thread --------------------------------------------------------------------------------------------

    def _thread_main(self, run: _Run) -> None:
        try:
            asyncio.run(self._main(run))
        except BaseException as exc:
            if not run.ready.is_set():
                run.error = exc
            else:
                log.exception("The server stopped unexpectedly")
                with self._lock:
                    run.stop_requested = (
                        True  # not running any more; start() may start it again
                    )
        finally:
            run.ready.set()

    async def _main(self, run: _Run) -> None:
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        with self._lock:  # publish the loop first, so stop() and remove_stream() can reach it from now on
            run.loop, run.stop_event = loop, stop_event
            if run.stop_requested:
                return
        app = web.Application(
            middlewares=_security.middlewares(
                allowed_hosts=self._allowed_hosts, auth=self._auth
            )
        )
        app[_RUN_KEY] = run
        app.router.add_get("/", self._index)
        app.router.add_get(
            "/{name}", self._stream, allow_head=False
        )  # an endless body cannot answer HEAD
        app.on_shutdown.append(self._disconnect_all)
        runner = web.AppRunner(
            app,
            handler_cancellation=True,
            access_log=None,
            shutdown_timeout=_SHUTDOWN_TIMEOUT,  # per runner since aiohttp 3.9 (was per site)
            # Close connections that send no complete request within 75 s (aiohttp's default is about an hour, which
            # lets one client exhaust a small board's file descriptors). Stays above common proxy keep-alives (60 s).
            keepalive_timeout=75,
        )
        await runner.setup()
        try:
            port = self._requested_port
            for host in self._hosts:
                site = web.TCPSite(
                    runner, host or None, port, ssl_context=self._ssl_context
                )
                await site.start()
                port = (
                    site.port
                )  # later hosts reuse the port the first one got (matters for port 0)
            with self._lock:
                run.port = port
            run.ready.set()
            await stop_event.wait()
        finally:
            await (
                runner.cleanup()
            )  # on_shutdown ends the viewers first, so this does not wait on them

    # Handlers (server loop) -----------------------------------------------------------------------------------

    async def _index(self, request: web.Request) -> web.Response:
        with self._lock:
            names = sorted(self._streams)
        links = "".join(
            f"<a href='/{html.escape(name, quote=True)}'>/{html.escape(name)}</a>\n<br>\n"
            for name in names
        )
        return web.Response(
            text="<h2>Available streams:</h2>" + links,
            content_type="text/html",
            headers=_security.INDEX_HEADERS,
        )

    async def _stream(self, request: web.Request) -> web.StreamResponse:
        run = request.app[_RUN_KEY]
        name = request.match_info["name"]
        with self._lock:
            stream = self._streams.get(name)
        if stream is None:
            raise web.HTTPNotFound(text=f"No stream named {name!r}")
        total = sum(len(v) for v in run.viewers.values())
        if (
            len(run.viewers.get(stream, ())) >= self._max_per_stream
            or total >= self._max_viewers
        ):
            return web.Response(
                status=503, text="Too many viewers", headers={"Retry-After": "5"}
            )
        viewers = run.viewers.setdefault(
            stream, set()
        )  # only after the caps: a 503 leaves no entry
        task = asyncio.current_task()
        if task is None:  # pragma: no cover - aiohttp always runs handlers in a task
            raise RuntimeError("handler is not running in a task")
        viewers.add(task)
        try:
            return await self._serve(request, stream)
        finally:
            viewers.discard(task)
            if not viewers and run.viewers.get(stream) is viewers:
                del run.viewers[
                    stream
                ]  # removed streams must not stay referenced for the whole run

    async def _serve(self, request: web.Request, stream: Stream) -> web.StreamResponse:
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={"Content-Type": CONTENT_TYPE, **_security.STREAM_HEADERS},
        )
        await response.prepare(request)
        loop = asyncio.get_running_loop()
        fanout = None
        try:
            fanout = stream._join()
            part = await stream._next_part()  # the first frame goes out right away
            while True:
                # A viewer that cannot take a frame within write_timeout is disconnected rather than kept.
                timer = None
                if self._write_timeout is not None and request.transport is not None:
                    timer = loop.call_later(
                        self._write_timeout, request.transport.abort
                    )
                try:
                    await response.write(part)
                finally:
                    if timer is not None:
                        timer.cancel()
                fanout.sent += len(part)
                part = (
                    await fanout.next_part()
                )  # then one part per tick, shared by every viewer
        except ConnectionError:
            log.debug("Viewer of %r disconnected (%s)", stream.name, request.remote)
        except (
            asyncio.CancelledError
        ):  # the viewer disconnected (handler_cancellation) or the server is stopping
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
    """Deprecated name of `Server`."""

    def __init__(
        self,
        host: str | Sequence[str] = "localhost",
        port: int = 8080,
        **kwargs: object,
    ) -> None:
        warnings.warn(
            f"MjpegServer is deprecated and will be removed in the first release on or after {REMOVAL_DATE}; "
            "use Server instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        super().__init__(host, port, **kwargs)  # type: ignore[arg-type]
