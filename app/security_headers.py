"""Headers every response carries, so a browser treats what the app sends safely.

The page is the app's own built files only: no script from anywhere else, and no
script written inline, so text that reached a page as markup could not run. API
answers are JSON, and `nosniff` stops a browser reading one as a page. They hold
client figures, so a browser keeps none of them unless the route says otherwise.
"""
from __future__ import annotations

from starlette.datastructures import MutableHeaders

from app.utils.runtime import on_azure

# 'unsafe-inline' is for styles only: React and the note renderer set style attributes.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    # The clipboard is not listed: Copy uses it.
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
# Azure only: a local copy runs on http, and a browser would refuse it for a year.
HSTS = "max-age=31536000"


class SecurityHeaders:
    """Outermost middleware, so refusals from every layer inside carry the headers too. A response that set
    one of them itself keeps its own."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers.setdefault(name, value)
                if scope["path"].startswith("/api/"):
                    headers.setdefault("Cache-Control", "no-store")
                if on_azure():
                    headers.setdefault("Strict-Transport-Security", HSTS)
            await send(message)

        await self.app(scope, receive, send_with_headers)
