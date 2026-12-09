from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.health import router as observability_router
from app.api.query import router as courtroom_router
from app.api.sanitize import router as sanitize_router
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.middleware.rate_limit_middleware import RateLimitMiddleware
from app.middleware.session_validator import SessionValidatorMiddleware

app = FastAPI(
    title="VaultSim API",
    version=DEFAULT_PIPELINE_CONFIG.pipeline_version,
)

# CORS middleware - MUST be added first
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:5173",  # React dev servers
        "http://frontend:80",  # Docker service name
        "http://frontend",  # Docker internal access
        "http://localhost",  # Local fallback
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Register middleware in correct order:
# 1. RateLimitMiddleware: Blocks requests that exceed rate limits
# 2. SessionValidatorMiddleware: Tracks activity for allowed requests
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SessionValidatorMiddleware)

# Register API routes
app.include_router(sanitize_router)
app.include_router(auth_router)
app.include_router(courtroom_router)
app.include_router(observability_router)


@app.get("/")
def root():
    return {"status": "API running"}


@app.get("/api/health")
def health_check():
    """Health check endpoint for frontend monitoring."""
    return {
        "status": "healthy",
        "service": "VaultSim API",
        "version": DEFAULT_PIPELINE_CONFIG.pipeline_version,
        "policy_version": DEFAULT_PIPELINE_CONFIG.harness_policy.version,
    }
