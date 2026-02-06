from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.services.session_manager import SessionManager
from app.models.schemas import SessionCreateResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])

@router.post("/session", response_model=SessionCreateResponse)
async def create_session(request: Request, db: Session = Depends(get_db)):
    """
    Create new session and return server challenge
    Client uses this to derive encryption key locally
    """
    manager = SessionManager(db)
    
    # Get client info
    ip_address = request.client.host
    user_agent = request.headers.get('user-agent', 'unknown')
    
    session_data = manager.create_session(ip_address, user_agent)
    
    return session_data

@router.delete("/session/{session_id}")
async def terminate_session(
    session_id: str,
    db: Session = Depends(get_db)
):
    """Client-initiated session termination"""
    manager = SessionManager(db)
    manager.terminate_session(session_id, reason='user_terminated')
    
    return {"message": "Session terminated"}