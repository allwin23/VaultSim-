"""Sanitization API routes for text and multi-format legal documents."""

import json
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.observability import get_structured_logger
from app.core.redis import redis_client
from app.services.gemini_pdf_sanitizer import sanitize_pdf_file
from app.services.gemini_text import sanitize_text
from app.services.sanitized_output_service import SanitizedOutputService
from app.services.session_tracker import SessionTracker

logger = get_structured_logger(__name__)

router = APIRouter(prefix="/api/sanitize", tags=["sanitize"])


def _extract_ids(request: Request) -> tuple[str, str]:
    session_id = request.headers.get("session-id") or request.headers.get("X-Session-ID")
    processing_id = request.headers.get("processing-id") or request.headers.get("X-Processing-ID")
    if not session_id:
        raise HTTPException(status_code=400, detail="Session ID missing")
    if not processing_id:
        raise HTTPException(status_code=400, detail="Processing ID missing")
    return session_id, processing_id


async def _set_status_safe(tracker: SessionTracker, session_id: str, status: str) -> None:
    try:
        await tracker.set_pipeline_status(session_id, status)
    except Exception as exc:  # noqa: BLE001
        logger.debug("redis_status_skipped", extra={"structured": {"status": status, "error": str(exc)}})


@router.post("/pdf")
async def sanitize_pdf_api(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Sanitize uploaded PDF or text-based legal document and return redacted output + observability metadata."""
    session_id, processing_id = _extract_ids(request)
    ip_address = request.client.host if request.client else "unknown"

    session_tracker = SessionTracker(redis_client)
    output_service = SanitizedOutputService(db)
    await _set_status_safe(session_tracker, session_id, "running")

    try:
        result = await sanitize_pdf_file(file, session_id, ip_address)

        if "status" in result:
            await _set_status_safe(session_tracker, session_id, "error")
            return result

        # Non-PDF formats (e.g. .txt, .md, .json) return structured JSON with parsed/classified fields
        if not result.get("is_pdf", True):
            try:
                await output_service.store_text_output(
                    session_id=session_id,
                    processing_id=processing_id,
                    sanitized_text=result["sanitized_text"],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("store_text_output_skipped", extra={"structured": {"error": str(exc)}})

            await _set_status_safe(session_tracker, session_id, "idle")
            return JSONResponse(
                content={
                    "sanitized_text": result["sanitized_text"],
                    "tokens": result["tokens"],
                    "pages": result["pages"],
                    "processing_time_sec": result["processing_time_sec"],
                    "gemini_calls": result["gemini_calls"],
                    "parsed": result.get("parsed"),
                    "classification": result.get("classification"),
                    "leak_scan": result.get("leak_scan"),
                    "pipeline_version": result.get("pipeline_version"),
                }
            )

        try:
            await output_service.store_pdf_output(
                session_id=session_id,
                processing_id=processing_id,
                pdf_bytes=result["pdf_bytes"],
                tokens=list(result["tokens"].keys()),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("store_pdf_output_skipped", extra={"structured": {"error": str(exc)}})

        await _set_status_safe(session_tracker, session_id, "idle")

        return StreamingResponse(
            iter([result["pdf_bytes"]]),
            media_type="application/pdf",
            headers={
                "Content-Disposition": "attachment; filename=redacted.pdf",
                "X-Tokens": json.dumps(result["tokens"]),
                "X-Pages": str(result["pages"]),
                "X-Processing-Time": str(result["processing_time_sec"]),
                "X-Gemini-Calls": str(result["gemini_calls"]),
                "X-Processing-ID": processing_id,
                "X-Classification": json.dumps(result.get("classification", {})),
                "X-Parsed-Meta": json.dumps(result.get("parsed", {})),
                "X-Leak-Scan": json.dumps(result.get("leak_scan", {})),
                "X-Pipeline-Version": str(result.get("pipeline_version", "2.1.0")),
            },
        )
    except Exception as exc:
        await _set_status_safe(session_tracker, session_id, "error")
        raise exc


@router.get("/ping")
async def ping() -> Dict[str, str]:
    return {"sanitize": "alive"}


@router.post("/text")
async def sanitize_text_api(
    request: Request,
    req: Dict[str, Any],
    db: Session = Depends(get_db),
):
    """Sanitize raw text, parse structure, classify legal style, and verify zero PII leaks."""
    session_id, processing_id = _extract_ids(request)
    text = req.get("text")
    if not isinstance(text, str) or not text.strip():
        raise HTTPException(status_code=400, detail="Text payload missing")

    session_tracker = SessionTracker(redis_client)
    output_service = SanitizedOutputService(db)
    await _set_status_safe(session_tracker, session_id, "running")

    try:
        result = await sanitize_text(
            text,
            session_id=session_id,
            filename=str(req.get("filename") or "input.txt"),
        )
        try:
            await output_service.store_text_output(
                session_id=session_id,
                processing_id=processing_id,
                sanitized_text=result["sanitized_text"],
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("store_text_output_skipped", extra={"structured": {"error": str(exc)}})

        await _set_status_safe(session_tracker, session_id, "idle")
        return result
    except Exception as exc:
        await _set_status_safe(session_tracker, session_id, "error")
        raise exc


@router.get("/outputs/{processing_id}")
async def get_processing_outputs(processing_id: str, db: Session = Depends(get_db)):
    """Get all sanitized outputs for a specific processing ID."""
    output_service = SanitizedOutputService(db)
    outputs = output_service.get_outputs_by_processing_id(processing_id)

    if not outputs:
        raise HTTPException(status_code=404, detail="No outputs found for processing ID")

    return {
        "processing_id": processing_id,
        "outputs": [
            {
                "session_id": output.session_id,
                "input_type": output.input_type,
                "tokenized_content": output.tokenized_content,
                "engine": output.engine,
                "created_at": output.created_at.isoformat(),
            }
            for output in outputs
        ],
    }


@router.get("/outputs/session/{session_id}")
async def get_session_outputs(session_id: str, db: Session = Depends(get_db)):
    """Get all sanitized outputs for a session."""
    output_service = SanitizedOutputService(db)
    outputs = output_service.get_outputs_by_session(session_id)

    if not outputs:
        raise HTTPException(status_code=404, detail="No outputs found for session")

    return {
        "session_id": session_id,
        "outputs": [
            {
                "processing_id": output.processing_id,
                "input_type": output.input_type,
                "tokenized_content": output.tokenized_content,
                "engine": output.engine,
                "created_at": output.created_at.isoformat(),
            }
            for output in outputs
        ],
    }
