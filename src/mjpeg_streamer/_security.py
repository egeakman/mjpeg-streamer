"""Request checks and response headers for the server. Standard library and aiohttp only.

- Host allowlist: rejects requests whose Host header is not expected. On by default when the server only listens on
  loopback, which stops a web page from reading a local camera through DNS rebinding.
- HTTP Basic auth (opt-in): works with browsers, VLC, Home Assistant and OctoPrint, which cannot send other headers
  from an <img> tag.
- Security headers for the index page. Streams stay embeddable from other origins, so dashboards keep working.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import ipaddress
from collections.abc import Awaitable, Callable, Iterable

from aiohttp import web

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})

INDEX_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

STREAM_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "cross-origin",  # embeddable in dashboards on other origins
}


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def default_allowed_hosts(bind_hosts: Iterable[str]) -> frozenset[str] | None:
    """Loopback-only servers accept only loopback Host headers; others accept any unless configured."""
    hosts = list(bind_hosts)
    if hosts and all(is_loopback(h) for h in hosts):
        return LOOPBACK_NAMES | {h.lower() for h in hosts}
    return None


def check_auth(auth: object) -> tuple[bytes, bytes] | None:
    if auth is None:
        return None
    if (
        not isinstance(auth, (tuple, list))
        or len(auth) != 2
        or not all(isinstance(v, str) for v in auth)
    ):
        raise TypeError("auth must be None or a (username, password) pair of strings")
    username, password = auth
    if not username or ":" in username:
        raise ValueError("auth username must be non-empty and contain no ':'")
    if not password:
        raise ValueError("auth password must not be empty")
    return username.encode(), password.encode()


def middlewares(
    *, allowed_hosts: frozenset[str] | None, auth: tuple[bytes, bytes] | None
) -> list:
    result = []
    if allowed_hosts is not None:

        @web.middleware
        async def host_allowlist(
            request: web.Request, handler: Handler
        ) -> web.StreamResponse:
            try:
                host = (request.url.host or "").lower().strip("[]")
            except (
                ValueError
            ):  # e.g. a Host port out of range: a bad request, not a server error
                return web.Response(status=400, text="Invalid Host header")
            if host not in allowed_hosts:
                return web.Response(status=403, text="Unexpected Host header")
            return await handler(request)

        result.append(host_allowlist)

    if auth is not None:
        username, password = auth

        @web.middleware
        async def basic_auth(
            request: web.Request, handler: Handler
        ) -> web.StreamResponse:
            if not _credentials_match(
                request.headers.get("Authorization", ""), username, password
            ):
                return web.Response(
                    status=401,
                    text="Authentication required",
                    headers={
                        "WWW-Authenticate": 'Basic realm="mjpeg-streamer", charset="UTF-8"'
                    },
                )
            return await handler(request)

        result.append(basic_auth)
    return result


def _credentials_match(header: str, username: bytes, password: bytes) -> bool:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True)
    except (binascii.Error, ValueError):
        return False
    given_user, sep, given_password = decoded.partition(b":")
    # compare both parts every time, in constant time, so timing reveals neither
    user_ok = hmac.compare_digest(given_user, username)
    password_ok = hmac.compare_digest(given_password, password)
    return bool(sep) and user_ok and password_ok
