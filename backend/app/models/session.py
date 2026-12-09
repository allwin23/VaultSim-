from datetime import datetime, timezone
import uuid

from sqlalchemy import Column, String, TIMESTAMP, Text, Uuid
from sqlalchemy.dialects.postgresql import INET

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Session(Base):
    __tablename__ = "sessions"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at = Column(TIMESTAMP, nullable=False, default=_utc_now)
    last_active = Column(TIMESTAMP, nullable=False, default=_utc_now)
    challenge = Column(String(512), nullable=False)
    ip_address = Column(String(45).with_variant(INET(), "postgresql"))
    user_agent = Column(Text)
    status = Column(String(20), nullable=False, default="active")
    terminated_at = Column(TIMESTAMP, nullable=True)
