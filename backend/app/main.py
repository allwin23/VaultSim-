from fastapi import FastAPI
from app.api.auth import router as auth_router
from app.api.sanitize import router as sanitize_router
from app.middleware.rate_limit_middleware import RateLimitMiddleware
from app.middleware.session_validator import SessionValidatorMiddleware

app = FastAPI(title="VaultSim API")

# Register middleware in correct order:
# 1. RateLimitMiddleware: Blocks requests that exceed rate limits
# 2. SessionValidatorMiddleware: Tracks activity for allowed requests
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SessionValidatorMiddleware)

# Register API routes
app.include_router(sanitize_router)
app.include_router(auth_router)


@app.get("/")
def root():
    return {"status": "API running"}
