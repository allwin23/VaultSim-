"""SQLAlchemy model for sanitized outputs stored per session and processing ID."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, Text

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SanitizedOutput(Base):
    """Stores tokenized text/PDF artifacts without persisting raw PII."""

    __tablename__ = "sanitized_outputs"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(128), nullable=False, index=True)
    processing_id = Column(String(128), nullable=False, index=True)
    input_type = Column(String(32), nullable=False)
    tokenized_content = Column(Text, nullable=False)
    engine = Column(String(64), nullable=False, default="vaultsim-finetuned-pytorch-slm")
    created_at = Column(DateTime, nullable=False, default=_utc_now)
