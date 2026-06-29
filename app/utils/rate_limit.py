"""Shared rate-limiter instance for FastAPI routes.

Uses Redis (via REDIS_URL) when available so limits hold across worker
processes and pod restarts; falls back to in-memory storage otherwise
(fine for local dev / tests, NOT safe for multi-worker production).

Usage::

    from fastapi import Request
    from app.utils.rate_limit import limiter

    @router.post("/something")
    @limiter.limit("5/hour;20/day")
    def handler(request: Request, ...):
        ...

The ``request: Request`` parameter is required by slowapi to read the
client IP and attach rate-limit headers to the response.
"""

import os

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request


def _client_ip(request: Request) -> str:
    """Resolve the real client IP when sitting behind a proxy / LB.

    Prefer the first hop in ``X-Forwarded-For`` (set by Cloudflare, Nginx,
    AWS ALB, etc.), then ``X-Real-IP``, then the direct socket peer.
    Falls back to a constant so a missing header never produces a None key
    that would silently disable the limit.
    """
    xff = request.headers.get("x-forwarded-for")
    if xff:
        # Format: "client, proxy1, proxy2" - the left-most entry is the
        # original client. Strip whitespace defensively.
        first = xff.split(",")[0].strip()
        if first:
            return first

    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()

    return get_remote_address(request) or "unknown"


_REDIS_URL = os.environ.get("REDIS_URL")

# When REDIS_URL is missing slowapi/limits silently falls back to
# memory storage. We pass storage_uri=None in that case to make the
# behaviour explicit.
#
# ``headers_enabled`` is intentionally False: this codebase returns Pydantic
# models from routes (not raw Starlette ``Response`` objects), and slowapi's
# per-route header injector raises in that case. The middleware still emits
# the ``Retry-After`` header on 429 responses via the exception handler.
limiter = Limiter(
    key_func=_client_ip,
    storage_uri=_REDIS_URL if _REDIS_URL else None,
    headers_enabled=False,
    strategy="fixed-window",
)
