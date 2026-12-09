from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, Uuid
from sqlalchemy.dialects.postgresql import INET, JSONB

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    session_id = Column(Uuid(as_uuid=True), ForeignKey("sessions.id"))
    timestamp = Column(DateTime, nullable=False, default=_utc_now)
    event_type = Column(String(50), nullable=False)
    event_metadata = Column(JSON().with_variant(JSONB(), "postgresql"))
    ip_address = Column(String(45).with_variant(INET(), "postgresql"))
