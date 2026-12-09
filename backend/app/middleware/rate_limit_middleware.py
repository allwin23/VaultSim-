import logging
import time

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.config import settings
from app.core.redis import redis_client
from app.services.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)
limiter = RateLimiter(redis_client)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window Redis rate-limiting middleware for protected API mutation endpoints."""

    async def dispatch(self, request: Request, call_next):
        if (
            not request.url.path.startswith("/api/")
            or request.method in ("GET", "OPTIONS", "HEAD")
            or request.url.path == "/api/auth/session"
            or request.url.path.startswith("/api/sanitize/outputs/")
        ):
            return await call_next(request)

        session_id = request.headers.get("session-id") or request.headers.get("X-Session-ID")
        if not session_id:
            return JSONResponse(status_code=400, content={"detail": "Session ID missing"})

        identifier = f"{session_id}:{request.url.path}"
        limit_str = str(settings.MAX_REQUESTS_PER_MINUTE)

        try:
            result = await limiter.check_rate_limit(identifier)
            if not result["allowed"]:
                retry_after = max(1, int(result["reset_at"] - time.time()))
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Rate limit exceeded",
                        "reset_at": result["reset_at"],
                        "retry_after": retry_after,
                    },
                    headers={
                        "Retry-After": str(retry_after),
                        "X-RateLimit-Limit": limit_str,
                        "X-RateLimit-Remaining": "0",
                        "X-RateLimit-Reset": str(result["reset_at"]),
                    },
                )

            response = await call_next(request)
            response.headers["X-RateLimit-Limit"] = limit_str
            response.headers["X-RateLimit-Remaining"] = str(result["remaining"])
            response.headers["X-RateLimit-Reset"] = str(result["reset_at"])
            return response
        except Exception as exc:  # noqa: BLE001
            logger.warning("Rate limiting unavailable (%s), failing open", exc)
            return await call_next(request)
