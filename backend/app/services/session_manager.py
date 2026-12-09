import asyncio
from datetime import datetime, timedelta, timezone
import secrets
from typing import Coroutine, Optional
import uuid

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.redis import redis_client
from app.models.session import Session as SessionModel
from app.services.session_tracker import SessionTracker


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _schedule_bg(coro: Coroutine) -> None:
    """Schedule a background Redis update only when a running asyncio loop is present."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(coro)
    except RuntimeError:
        coro.close()


class SessionManager:
    def __init__(self, db: Session):
        self.db = db
        self.session_tracker = SessionTracker(redis_client)

    def create_session(self, ip_address: str, user_agent: str) -> dict:
        """Create new session with cryptographically secure 256-bit challenge."""
        session_id = uuid.uuid4()
        challenge = secrets.token_urlsafe(32)

        session = SessionModel(
            id=session_id,
            challenge=challenge,
            ip_address=ip_address,
            user_agent=user_agent,
            status="active",
        )
        self.db.add(session)
        self.db.commit()

        session_id_str = str(session_id)
        _schedule_bg(self.session_tracker.update_session_activity(session_id_str))
        _schedule_bg(self.session_tracker.set_pipeline_status(session_id_str, "idle"))

        return {
            "session_id": session_id_str,
            "challenge": challenge,
            "expires_in": settings.SESSION_TIMEOUT_MINUTES * 60,
        }

    def validate_session(self, session_id: str) -> bool:
        """Check if session is active and not expired."""
        try:
            session_uuid = uuid.UUID(session_id)
        except ValueError:
            return False

        session = self.db.query(SessionModel).filter(SessionModel.id == session_uuid).first()
        if not session or session.status != "active":
            return False

        timeout = timedelta(minutes=settings.SESSION_TIMEOUT_MINUTES)
        now = _utc_now_naive()
        if now - session.last_active > timeout:
            self.terminate_session(session_id, reason="expired")
            return False

        session.last_active = now
        self.db.commit()
        _schedule_bg(self.session_tracker.update_session_activity(session_id))
        return True

    def get_session(self, session_id: str) -> Optional[SessionModel]:
        try:
            session_uuid = uuid.UUID(session_id)
        except ValueError:
            return None
        return self.db.query(SessionModel).filter(SessionModel.id == session_uuid).first()

    def terminate_session(self, session_id: str, reason: str = "user_terminated") -> None:
        session = self.get_session(session_id)
        if session:
            session.status = "terminated" if reason != "expired" else "expired"
            session.terminated_at = _utc_now_naive()
            self.db.commit()
            _schedule_bg(self.session_tracker.set_pipeline_status(session_id, "terminated"))
            _schedule_bg(redis_client.delete(f"session:{session_id}"))

    def cleanup_expired_sessions(self) -> None:
        cutoff = _utc_now_naive() - timedelta(hours=24)
        self.db.query(SessionModel).filter(
            SessionModel.last_active < cutoff,
            SessionModel.status == "active",
        ).update({"status": "expired", "terminated_at": _utc_now_naive()})
        self.db.commit()
