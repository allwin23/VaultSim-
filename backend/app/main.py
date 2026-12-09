"""FastAPI application entrypoint with local/Postgres table initialization."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.health import router as observability_router
from app.api.query import router as courtroom_router
from app.api.sanitize import router as sanitize_router
from app.core.database import Base, engine
from app.core.observability import get_structured_logger
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.middleware.rate_limit_middleware import RateLimitMiddleware
from app.middleware.session_validator import SessionValidatorMiddleware
import app.models.audit_log  # noqa: F401
import app.models.sanitized_output  # noqa: F401
import app.models.session  # noqa: F401

logger = get_structured_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as exc:  # noqa: BLE001
        logger.warning("db_schema_init_skipped", extra={"structured": {"error": str(exc)}})
    yield


app = FastAPI(
    title="VaultSim API",
    version=DEFAULT_PIPELINE_CONFIG.pipeline_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:5173",
        "http://frontend:80",
        "http://frontend",
        "http://localhost",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.add_middleware(RateLimitMiddleware)
app.add_middleware(SessionValidatorMiddleware)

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
