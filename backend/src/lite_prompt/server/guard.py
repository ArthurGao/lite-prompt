"""Refuse requests a browser page could make (design §13).

Binding to loopback stops other machines, not the user's own browser: a page can POST to
127.0.0.1 (CSRF) or rebind its own domain to 127.0.0.1 and read the replies (DNS rebinding).
So every request needs a loopback Host and, when it has one, a loopback Origin; a write also
needs the viewer's own Origin, this process's token and a body of at most 4 KB (512 KB on the
paths the app names), counted as it arrives. No CORS headers are ever sent. Copied from
lite-eval `server/guard.py` (itself from llm-gateway's), with lite-prompt's header and limit.

Served mode (design §17.3) replaces the loopback rule: every request must carry the proxy's
shared secret (compared in constant time), the Host must be the configured public origin's and an
Origin, when present, that origin itself. The one exception is the container's own health probe:
`GET /api/health` from a loopback peer with a loopback Host and no Origin. Writes need the public
origin and the token, as in local mode.
"""

import ipaddress
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from lite_prompt.contracts import ErrorBody, ErrorInfo

MAX_BODY = 4 * 1024
MAX_LARGE_BODY = 512 * 1024  # the paths the app names as taking a large body (design §21.3)
TOKEN_HEADER = "x-lite-prompt-token"
PROXY_HEADER = "x-lite-prompt-proxy"
MIN_PROXY_SECRET = 32
HEALTH_PATH = "/api/health"
READ_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class Served:
    """Served mode's two settings: the origin the browser sees (https://host[:port], normalised
    by the deploy config) and the secret the proxy adds to every request."""

    public_origin: str
    proxy_secret: str = field(repr=False)
    # the page's origin when it runs elsewhere (Vercel, design §17.6): CORS for it alone, and its
    # writes need no page token (it has none; the credential travels as Authorization)
    cors_origin: str | None = None
    host: tuple[str, int] = field(init=False)  # public_origin's (hostname, port), parsed once

    def __post_init__(self) -> None:
        if len(self.proxy_secret) < MIN_PROXY_SECRET:
            raise ValueError(f"the proxy secret must be at least {MIN_PROXY_SECRET} characters")
        host = _netloc(self.public_origin)
        if host is None:
            raise ValueError(f"not an origin: {self.public_origin!r}")
        object.__setattr__(self, "host", host)


def _netloc(netloc_or_url: str, default_port: int = 443) -> tuple[str, int] | None:
    """(hostname, port) with the scheme's default port filled in; None when unparsable."""
    url = netloc_or_url if "//" in netloc_or_url else f"//{netloc_or_url}"
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname:
        return None
    return parts.hostname, port if port is not None else default_port


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host(netloc_or_url: str) -> str | None:
    # urlsplit strips the port and IPv6 brackets ("[::1]:8780") and lowercases the name.
    url = netloc_or_url if "//" in netloc_or_url else f"//{netloc_or_url}"
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def _loopback(netloc_or_url: str) -> bool:
    host = _host(netloc_or_url)
    return host is not None and is_loopback(host)


def error_body(message: str, code: str) -> bytes:
    return ErrorBody(error=ErrorInfo(code=code, message=message)).model_dump_json().encode()


async def _reply(send: Send, status: int, message: str, code: str) -> None:
    body = error_body(message, code)
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class Guard:
    """Pure ASGI middleware enforcing design §13. `origins`: the viewer's own origins, e.g.
    {"http://127.0.0.1:8780"}; `token`: this process's write token; `served`: served mode's
    settings (then the public origin is the only write origin and `origins` is ignored);
    `large_body(path)`: whether a write to `path` may carry MAX_LARGE_BODY bytes, not MAX_BODY."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        origins: set[str],
        token: str,
        served: Served | None = None,
        large_body: Callable[[str], bool] = lambda _: False,
    ) -> None:
        self.app = app
        self.served = served
        self.large_body = large_body
        if served is not None:
            origins = {served.public_origin}
        self.origins = {o.rstrip("/").lower() for o in origins}
        self.cors = (
            served.cors_origin.rstrip("/").lower() if served and served.cors_origin else None
        )
        self.token = token.encode()

    def _local_refusal(self, headers: Headers) -> tuple[str, str] | None:
        if not _loopback(headers.get("host", "")):
            return "Host header is not a loopback address", "forbidden_host"
        origin = headers.get("origin")
        # Opaque origins ("null", file://, extensions) have no loopback host, so they fail too.
        if origin is not None and not _loopback(origin):
            return "cross-origin requests are not allowed", "forbidden_origin"
        return None

    def _served_refusal(
        self, served: Served, scope: Scope, headers: Headers
    ) -> tuple[str, str] | None:
        proxied = secrets.compare_digest(
            headers.get(PROXY_HEADER, "").encode(), served.proxy_secret.encode()
        )
        if not proxied:
            if _health_probe(scope, headers):
                return None
            return "requests must come through the proxy", "forbidden_proxy"
        if _netloc(headers.get("host", "")) != served.host:
            return "Host header is not this site's", "forbidden_host"
        origin = headers.get("origin")
        if origin is not None and _norm(origin) not in self.origins and _norm(origin) != self.cors:
            return "cross-origin requests are not allowed", "forbidden_origin"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if self.served is None:
            refusal = self._local_refusal(headers)
        else:
            refusal = self._served_refusal(self.served, scope, headers)
        if refusal is not None:
            await _reply(send, 403, *refusal)
            return
        origin = headers.get("origin")
        if self.cors is not None and origin is not None and _norm(origin) == self.cors:
            await self._cross_origin(scope, receive, send, headers)
            return
        if scope["method"] in READ_METHODS:
            await self.app(scope, receive, send)
            return
        if origin is None or _norm(origin) not in self.origins:
            await _reply(send, 403, "a write must come from the viewer's page", "forbidden_origin")
            return
        token = headers.get(TOKEN_HEADER, "").encode()
        if not secrets.compare_digest(token, self.token):
            await _reply(send, 403, "a write needs this viewer's token", "missing_token")
            return
        await self._bounded(scope, receive, send, headers)

    async def _cross_origin(
        self, scope: Scope, receive: Receive, send: Send, headers: Headers
    ) -> None:
        """The page's origin (§17.6), already through the proxy and Host checks: preflights are
        answered here, everything else is the app's answer with the CORS headers added; a write
        needs no page token, only the body bound."""
        assert self.cors is not None
        cors = [(b"access-control-allow-origin", self.cors.encode()), (b"vary", b"Origin")]
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            await send(
                {
                    "type": "http.response.start",
                    "status": 204,
                    "headers": [
                        *cors,
                        (b"access-control-allow-methods", b"GET, POST"),
                        (b"access-control-allow-headers", b"Authorization, Content-Type"),
                        (b"access-control-max-age", b"600"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": b""})
            return

        async def with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *cors]}
            await send(message)

        if scope["method"] in READ_METHODS:
            await self.app(scope, receive, with_cors)
            return
        await self._bounded(scope, receive, with_cors, headers)

    async def _bounded(self, scope: Scope, receive: Receive, send: Send, headers: Headers) -> None:
        """A write's body, at most its path's limit however declared, replayed to the app."""
        limit = MAX_LARGE_BODY if self.large_body(scope["path"]) else MAX_BODY
        declared = headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await _reply(send, 413, f"a request body is at most {limit} bytes", "too_large")
            return
        body = await _read_body(receive, limit)
        if body is None:
            await _reply(send, 413, f"a request body is at most {limit} bytes", "too_large")
            return
        await self.app(scope, _replay(body), send)


def _norm(origin: str) -> str:
    return origin.rstrip("/").lower()


def _health_probe(scope: Scope, headers: Headers) -> bool:
    """The container's health check: it reaches the app directly, not through the proxy."""
    client = scope.get("client")
    return (
        scope["method"] in ("GET", "HEAD")
        and scope["path"] == HEALTH_PATH
        and client is not None
        and is_loopback(client[0])
        and _loopback(headers.get("host", ""))
        and "origin" not in headers
    )


async def _read_body(receive: Receive, limit: int) -> bytes | None:
    """The whole body, or None once it passes limit (counted, whatever Content-Length says)."""
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return b"".join(chunks)
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)


def _replay(body: bytes) -> Receive:
    sent = False

    async def receive() -> Message:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return receive
