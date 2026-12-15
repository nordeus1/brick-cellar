"""Optional single-password login with a signed session cookie (no extra dependencies)."""
import hashlib
import hmac
import time

from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware

from . import config

COOKIE = "bricks_session"
OPEN_PATHS = ("/login", "/static/", "/api/health", "/metrics", "/manifest.webmanifest", "/sw.js")
_failures: dict[str, list[float]] = {}


def enabled() -> bool:
    return bool(config.PASSWORD)


def _key() -> bytes:
    return (config.SECRET_KEY or hashlib.sha256(("bricks-session:" + config.PASSWORD).encode()).hexdigest()).encode()


def _sig(body: str) -> str:
    return hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()


def make_token() -> str:
    body = str(int(time.time()) + config.SESSION_DAYS * 86400)
    return f"{body}.{_sig(body)}"


def valid_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    body, sig = token.rsplit(".", 1)
    return hmac.compare_digest(sig, _sig(body)) and body.isdigit() and int(body) > time.time()


def check_password(candidate: str) -> bool:
    return hmac.compare_digest(candidate.encode(), config.PASSWORD.encode())


def throttled(ip: str) -> bool:
    """At most 5 failed logins per 5 minutes per client address."""
    now = time.time()
    recent = [t for t in _failures.get(ip, []) if now - t < 300]
    _failures[ip] = recent
    return len(recent) >= 5


def record_failure(ip: str) -> None:
    _failures.setdefault(ip, []).append(time.time())


def safe_next(target: str | None) -> str:
    return target if target and target.startswith("/") and not target.startswith("//") else "/"


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path
        if not enabled() or any(path == o or path.startswith(o) for o in OPEN_PATHS) or valid_token(request.cookies.get(COOKIE)):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Login required"}, status_code=401)
        return RedirectResponse(f"/login?next={path}", status_code=303)
