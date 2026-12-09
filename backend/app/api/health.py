"""Health, pipeline configuration, and runtime observability metrics endpoints."""

from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter

from app.core.observability import metrics_registry
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.services.finetuned_slm import get_finetuned_slm_runner

router = APIRouter(prefix="/api", tags=["observability"])


@router.get("/metrics")
async def get_pipeline_metrics() -> Dict[str, Any]:
    """Return rolling p50/p95 latencies, error/fallback counts, protection rate, and active versions."""
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "pipeline": DEFAULT_PIPELINE_CONFIG.to_metadata(),
        "slm_model": get_finetuned_slm_runner().model_metadata(),
        "metrics": metrics_registry.snapshot(),
    }


def status() -> dict:
    return {"status": "ok"}
