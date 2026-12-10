"""Request-level defences, applied before any route runs: body size, optional bearer token, read-only mode,
per-client rate limit on the endpoints that spend money, and browser security headers."""
import hmac
import re
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse

from .config import get_settings

SPEND = {"/api/v1/infer": 1, "/api/v1/infer/stream": 1, "/api/v1/infer/compare": 2,  # path -> weight (model calls it can start)
         "/api/v1/evaluations/run": 5, "/api/v1/policy/tune": 1}
WRITE = {"POST", "PUT", "PATCH", "DELETE"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
HEADERS = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
           "Referrer-Policy": "no-referrer", "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
           "Cross-Origin-Opener-Policy": "same-origin"}
_hits: dict[str, deque] = defaultdict(deque)  # ponytail: in-process sliding window; use a shared store behind several workers
_SECRET_LIKE = re.compile(r"(sk-|AIza)[A-Za-z0-9_\-*.]{6,}")


def scrub(text: str) -> str:
    """Provider error text can echo (part of) a key; never store or show it."""
    for s in get_settings().secrets():
        text = text.replace(s, "***")
    return _SECRET_LIKE.sub("***", text)


def _deny(status: int, detail: str, **headers) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers={**HEADERS, **headers})


def _rate_limited(client: str, weight: int, limit: int) -> int | None:
    """Seconds to wait if `client` is over `limit` weighted calls in the last minute, else None (and records the call)."""
    now = time.monotonic()
    q = _hits[client]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) + weight > limit:
        return max(1, int(60 - (now - q[0])) + 1) if q else 60
    q.extend([now] * weight)
    if len(_hits) > 10_000:  # bound memory under a flood of distinct clients
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            del _hits[k]
    return None


async def guard(request: Request, call_next):
    s, path = get_settings(), request.url.path
    if request.method in WRITE:
        if s.read_only:
            return _deny(403, "This deployment is read-only: it shows recorded runs and cannot start new ones.")
        if "chunked" in request.headers.get("transfer-encoding", "").lower():
            return _deny(411, "Content-Length is required.")
        n = request.headers.get("content-length", "")
        if n.isdigit() and int(n) > s.max_body_bytes:
            return _deny(413, f"Request body is larger than {s.max_body_bytes // 1_000_000} MB.")
    if s.api_token and path.startswith("/api/"):
        given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(given.encode(), s.api_token.get_secret_value().encode()):
            return _deny(401, "A valid bearer token is required.", **{"WWW-Authenticate": "Bearer"})
    if request.method == "POST" and path in SPEND and s.rate_limit_per_min > 0:
        wait = _rate_limited(request.client.host if request.client else "unknown", SPEND[path], s.rate_limit_per_min)
        if wait:
            return _deny(429, "Too many requests; slow down.", **{"Retry-After": str(wait)})
    resp = await call_next(request)
    for k, v in HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp
