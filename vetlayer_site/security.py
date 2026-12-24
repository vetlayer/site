"""Security headers for every response, as a pure ASGI middleware."""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (
        b"content-security-policy",
        b"default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self'; "
        b"font-src 'self'; script-src 'self'; form-action 'self'; base-uri 'none'; "
        b"frame-ancestors 'none'",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
)
NOINDEX = (b"x-robots-tag", b"noindex, nofollow")
_NAMES = {name for name, _ in SECURITY_HEADERS}


def is_report_path(path: str) -> bool:
    """Anything under /lint/: a stored report, its downloads, and every answer for an id that is
    gone, wrong or crashes. A crawler must never index any of them."""
    return path.startswith("/lint/")


def with_security_headers(
    headers: list[tuple[bytes, bytes]], path: str = ""
) -> list[tuple[bytes, bytes]]:
    """Raw headers with any existing security header replaced by ours, and, for a path under
    /lint/, with `X-Robots-Tag: noindex, nofollow` whatever the status."""
    extra = [NOINDEX] if is_report_path(path) else []
    names = _NAMES | {n for n, _ in extra}
    kept = [(k, v) for k, v in headers if k.lower() not in names]
    return kept + list(SECURITY_HEADERS) + extra


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message = {
                    **message,
                    "headers": with_security_headers(
                        list(message.get("headers", [])), scope.get("path", "")
                    ),
                }
            await send(message)

        await self.app(scope, receive, send_with_headers)
