import time
from typing import Any, Dict
import uuid

import redis.asyncio as redis

from app.core.config import settings


class RateLimiter:
    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.max_requests = settings.MAX_REQUESTS_PER_MINUTE
        self.window_seconds = 60

    async def check_rate_limit(self, identifier: str) -> Dict[str, Any]:
        """Check if identifier is allowed under a 60-second sliding window."""
        now_float = time.time()
        current_time = int(now_float)
        key = f"rate_limit:{identifier}"

        await self._clean_old_timestamps(key, current_time)
        request_count = await self.redis.zcard(key)

        if request_count >= self.max_requests:
            oldest_request = await self.redis.zrange(key, 0, 0, withscores=True)
            reset_time = (
                int(oldest_request[0][1]) + self.window_seconds
                if oldest_request
                else current_time + self.window_seconds
            )
            return {"allowed": False, "remaining": 0, "reset_at": reset_time}

        member = f"{now_float:.6f}:{uuid.uuid4().hex[:8]}"
        await self.redis.zadd(key, {member: now_float})
        await self.redis.expire(key, self.window_seconds)

        remaining = self.max_requests - (request_count + 1)
        return {
            "allowed": True,
            "remaining": max(0, remaining),
            "reset_at": current_time + self.window_seconds,
        }

    async def _clean_old_timestamps(self, key: str, current_time: int) -> None:
        cutoff_time = current_time - self.window_seconds
        await self.redis.zremrangebyscore(key, 0, cutoff_time)

    async def get_rate_limit_status(self, identifier: str) -> Dict[str, int]:
        current_time = int(time.time())
        key = f"rate_limit:{identifier}"
        await self._clean_old_timestamps(key, current_time)
        request_count = await self.redis.zcard(key)
        return {
            "current_requests": request_count,
            "max_requests": self.max_requests,
            "remaining": max(0, self.max_requests - request_count),
            "window_seconds": self.window_seconds,
        }
