"""Headers every response carries, so a browser treats what the app sends safely.

The page is the app's own built files only: no script from anywhere else, and no
script written inline, so text that reached a page as markup could not run. API
answers are JSON, and `nosniff` stops a browser reading one as a page.
"""
from __future__ import annotations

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
}


async def add_headers(request, call_next):
    """Middleware: a response that set one of these headers itself keeps its own."""
    response = await call_next(request)
    for name, value in HEADERS.items():
        response.headers.setdefault(name, value)
    return response
