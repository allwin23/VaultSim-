from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.redis import get_redis
from app.services.session_manager import SessionManager
from app.services.rate_limiter import RateLimiter
# from app.services.modal_client import modal_client
from app.models.schemas import SanitizeRequest, SanitizeResponse
from app.models.audit_log import AuditLog
import redis.asyncio as redis

router = APIRouter(prefix="/api/sanitize", tags=["sanitize"])

@router.post("/document", response_model=SanitizeResponse)
async def sanitize_document(
    request: SanitizeRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis)
):
    """
    Sanitize PDF using Modal's ephemeral container
    Zero-API: Gemma runs 100% locally
    """
    
    # 1. Validate session
    manager = SessionManager(db)
    if not manager.validate_session(request.session_id):
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    
    # 2. Rate limiting
    limiter = RateLimiter(redis_client)
    rate_limit = await limiter.check_rate_limit(request.session_id)
    
    if not rate_limit['allowed']:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Reset at {rate_limit['reset_at']}"
        )
    
    # 3. Call Modal sanitizer (Gemma + PyMuPDF)
    try:
        result = await modal_client.sanitize_document(
            request.pdf_base64,
            request.session_id
        )
    except Exception as e:
        # Log error (metadata only)
        audit = AuditLog(
            session_id=request.session_id,
            event_type='sanitize_error',
            metadata={'error': str(e)},
            ip_address=http_request.client.host
        )
        db.add(audit)
        db.commit()
        
        raise HTTPException(status_code=500, detail="Sanitization failed")
    
    # 4. Audit log (metadata only, NO content)
    audit = AuditLog(
        session_id=request.session_id,
        event_type='sanitize_success',
        metadata={
            'pages': result['pages_processed'],
            'entities': result['entities_detected'],
            'processing_time_ms': result['processing_time_ms']
        },
        ip_address=http_request.client.host
    )
    db.add(audit)
    db.commit()
    
    return SanitizeResponse(**result)