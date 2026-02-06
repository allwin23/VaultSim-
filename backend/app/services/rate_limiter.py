import redis.asyncio as redis
from datetime import datetime, timedelta
from app.core.config import settings

class RateLimiter:
    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.max_requests = settings.MAX_REQUESTS_PER_MINUTE
        self.window_seconds = 60
    
    async def check_rate_limit(self, identifier: str) -> dict:
        """
        Check if request is allowed
        Returns: {allowed: bool, remaining: int, reset_at: timestamp}
        """
        key = f"rate_limit:{identifier}"
        now = datetime.utcnow()
        window_start = now.timestamp()
        
        # Use Redis sorted set for sliding window
        pipe = self.redis.pipeline()
        
        # Remove old entries outside window
        cutoff = window_start - self.window_seconds
        pipe.zremrangebyscore(key, 0, cutoff)
        
        # Count requests in current window
        pipe.zcard(key)
        
        # Add current request
        pipe.zadd(key, {str(window_start): window_start})
        
        # Set expiration
        pipe.expire(key, self.window_seconds)
        
        results = await pipe.execute()
        current_count = results[1]  # Result of zcard
        
        allowed = current_count < self.max_requests
        remaining = max(0, self.max_requests - current_count - 1)
        reset_at = now + timedelta(seconds=self.window_seconds)
        
        return {
            'allowed': allowed,
            'remaining': remaining,
            'reset_at': reset_at.isoformat(),
            'current_count': current_count
        }