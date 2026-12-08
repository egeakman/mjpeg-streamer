"""Request checks and response headers for the server."""

from __future__ import annotations

import base64
import binascii
import hmac
import ipaddress
import socket
from collections.abc import Iterable

from aiohttp import web
from aiohttp.typedefs import Handler, Middleware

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
    "Cross-Origin-Resource-Policy": "cross-origin",  # lets dashboards on other origins embed the stream
}


def is_loopback(host: str) -> bool:
    """Return whether every address that `host` resolves to is a loopback address."""
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_loopback for info in infos)


def default_allowed_hosts(bind_hosts: Iterable[str]) -> frozenset[str] | None:
    """Loopback-only servers accept only loopback Host headers; others accept any unless configured."""
    hosts = list(bind_hosts)
    if hosts and all(is_loopback(h) for h in hosts):
        return LOOPBACK_NAMES | {h.lower() for h in hosts}
    return None


def check_auth(auth: object) -> tuple[bytes, bytes] | None:
    if auth is None:
        return None
    error = TypeError("auth must be None or a (username, password) pair of strings")
    if not isinstance(auth, (tuple, list)) or len(auth) != 2:
        raise error
    username, password = auth
    if not isinstance(username, str) or not isinstance(password, str):
        raise error
    if not username or ":" in username:
        raise ValueError("auth username must be non-empty and contain no ':'")
    if not password:
        raise ValueError("auth password must not be empty")
    return username.encode(), password.encode()


def middlewares(*, allowed_hosts: frozenset[str] | None, auth: tuple[bytes, bytes] | None) -> list[Middleware]:
    result: list[Middleware] = []
    if allowed_hosts is not None:

        @web.middleware
        async def host_allowlist(request: web.Request, handler: Handler) -> web.StreamResponse:
            try:
                host = (request.url.host or "").lower().strip("[]")
            except ValueError:  # a malformed Host header, such as a port out of range
                return web.Response(status=400, text="Invalid Host header")
            if host not in allowed_hosts:
                return web.Response(status=403, text="Unexpected Host header")
            return await handler(request)

        result.append(host_allowlist)

    if auth is not None:
        username, password = auth

        @web.middleware
        async def basic_auth(request: web.Request, handler: Handler) -> web.StreamResponse:
            if not _credentials_match(request.headers.get("Authorization", ""), username, password):
                return web.Response(
                    status=401,
                    text="Authentication required",
                    headers={"WWW-Authenticate": 'Basic realm="mjpeg-streamer", charset="UTF-8"'},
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
