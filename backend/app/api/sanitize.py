# from fastapi import APIRouter, Depends, HTTPException, Request
# from sqlalchemy.orm import Session
# from app.core.database import get_db
# from app.core.redis import get_redis
# from app.services.session_manager import SessionManager
# from app.services.rate_limiter import RateLimiter
# # from app.services.modal_client import modal_client
# from app.models.schemas import SanitizeRequest, SanitizeResponse
# from app.models.audit_log import AuditLog
# import redis.asyncio as redis
# from app.services.gemini_pdf_sanitizer import gemini_pdf_sanitizer, sanitize_text

# router = APIRouter(prefix="/api/sanitize", tags=["sanitize"])

# @router.post("/document", response_model=SanitizeResponse)
# async def sanitize_document(
#     request: SanitizeRequest,
#     http_request: Request,
#     db: Session = Depends(get_db),
#     redis_client: redis.Redis = Depends(get_redis)
# ):
#     """
#     Sanitize PDF using Modal's ephemeral container
#     Zero-API: Gemma runs 100% locally
#     """

#     # 1. Validate session
#     manager = SessionManager(db)
#     if not manager.validate_session(request.session_id):
#         raise HTTPException(status_code=401, detail="Invalid or expired session")

#     # 2. Rate limiting
#     limiter = RateLimiter(redis_client)
#     rate_limit = await limiter.check_rate_limit(request.session_id)

#     if not rate_limit['allowed']:
#         raise HTTPException(
#             status_code=429,
#             detail=f"Rate limit exceeded. Reset at {rate_limit['reset_at']}"
#         )

#     # 3. Call Modal sanitizer (Gemma + PyMuPDF)
#     try:
#         result = await gemini_pdf_sanitizer.sanitize_document(
#             request.pdf_base64,
#             request.session_id
#         )
#     except Exception as e:
#         # Log error (metadata only)
#         audit = AuditLog(
#             session_id=request.session_id,
#             event_type='sanitize_error',
#             event_metadata={'error': str(e)},
#             ip_address=http_request.client.host
#         )
#         db.add(audit)
#         db.commit()

#         raise HTTPException(status_code=500, detail="Sanitization failed")

#     # 4. Audit log (metadata only, NO content)
#     audit = AuditLog(
#         session_id=request.session_id,
#         event_type='sanitize_success',
#         event_metadata={
#             'pages': result['pages_processed'],
#             'entities': result['entities_detected'],
#             'processing_time_ms': result['processing_time_ms']
#         },
#         ip_address=http_request.client.host
#     )
#     db.add(audit)
#     db.commit()

#     return result

# @router.post("/text")
# async def sanitize_text_api(
#     request: dict,
#     http_request: Request,
#     db: Session = Depends(get_db),
#     redis_client: redis.Redis = Depends(get_redis)
# ):
#     """
#     Sanitize raw text using Gemini Flash
#     """

#     session_id = request.get("session_id")
#     text = request.get("text")

#     manager = SessionManager(db)

#     # Validate session
#     if not manager.validate_session(session_id):
#         raise HTTPException(status_code=401, detail="Invalid or expired session")

#     # Rate limiting
#     limiter = RateLimiter(redis_client)
#     rate_limit = await limiter.check_rate_limit(session_id)

#     if not rate_limit['allowed']:
#         raise HTTPException(
#             status_code=429,
#             detail=f"Rate limit exceeded. Reset at {rate_limit['reset_at']}"
#         )

#     # Gemini sanitization
#     try:
#         result = await sanitize_text(text, session_id)
#     except Exception as e:
#         audit = AuditLog(
#             session_id=session_id,
#             event_type='sanitize_error',
#             mevent_metadata={'error': str(e)},
#             ip_address=http_request.client.host
#         )
#         db.add(audit)
#         db.commit()

#         raise HTTPException(status_code=500, detail="Sanitization failed")

#     # Audit success
#     audit = AuditLog(
#         session_id=session_id,
#         event_type='sanitize_success',
#         event_metadata={
#             'entities': result['entities_detected']
#         },
#         ip_address=http_request.client.host
#     )
#     db.add(audit)
#     db.commit()

#     return result
from fastapi import APIRouter
from app.services.gemini_text import sanitize_text
from app.services.gemini_pdf_sanitizer import sanitize_pdf_file

router = APIRouter(prefix="/api/sanitize", tags=["sanitize"])
from fastapi import APIRouter, UploadFile, File, Request, HTTPException
from fastapi.responses import StreamingResponse
from app.services.gemini_pdf_sanitizer import sanitize_pdf_file
from app.services.session_tracker import SessionTracker
from app.core.redis import redis_client


@router.post("/pdf")
async def sanitize_pdf_api(request: Request, file: UploadFile = File(...)):
    session_id = request.headers.get("session-id")

    if not session_id:
        raise HTTPException(status_code=400, detail="Session ID missing")

    ip_address = request.client.host if request.client else "unknown"

    # Set pipeline status to running
    session_tracker = SessionTracker(redis_client)
    await session_tracker.set_pipeline_status(session_id, "running")

    try:
        result = await sanitize_pdf_file(file, session_id, ip_address)

        if "status" in result:
            await session_tracker.set_pipeline_status(session_id, "error")
            return result

        # Set pipeline status back to idle after successful processing
        await session_tracker.set_pipeline_status(session_id, "idle")

    except Exception as e:
        # Set pipeline status to error on exception
        await session_tracker.set_pipeline_status(session_id, "error")
        raise e

    return StreamingResponse(
        iter([result["pdf_bytes"]]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename=redacted.pdf",
            "X-Tokens": str(result["tokens"]),
            "X-Pages": str(result["pages"]),
            "X-Processing-Time": str(result["processing_time_sec"]),
            "X-Gemini-Calls": str(result["gemini_calls"]),
        },
    )


@router.get("/ping")
async def ping():
    return {"sanitize": "alive"}


@router.post("/text")
async def sanitize_text_api(request: Request, req: dict):
    """
    Sanitize raw text using Gemini
    """
    session_id = request.headers.get("session-id")

    if not session_id:
        raise HTTPException(status_code=400, detail="Session ID missing")

    # Set pipeline status to running
    session_tracker = SessionTracker(redis_client)
    await session_tracker.set_pipeline_status(session_id, "running")

    try:
        result = await sanitize_text(req["text"])

        # Set pipeline status back to idle after successful processing
        await session_tracker.set_pipeline_status(session_id, "idle")
        return result

    except Exception as e:
        # Set pipeline status to error on exception
        await session_tracker.set_pipeline_status(session_id, "error")
        raise e
