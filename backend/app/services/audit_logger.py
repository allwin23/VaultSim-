"""Metadata-only structured audit logger ensuring no raw PII enters logs."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.core.observability import get_structured_logger
from app.services.slm_sanitizer import CompactSLMSanitizer

_logger = get_structured_logger("vaultsim.audit")


class AuditLogger:
    """Records sanitized audit events without persisting or logging raw sensitive values."""

    @staticmethod
    def log(event: str, user_id: str, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        safe_details: Dict[str, Any] = {}
        sanitizer = CompactSLMSanitizer(use_finetuned_model=False)
        for key, val in (details or {}).items():
            if isinstance(val, str):
                safe_details[key] = sanitizer.sanitize(val, session_id=user_id).sanitized_text
            else:
                safe_details[key] = val

        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "actor_id": user_id,
            "details": safe_details,
        }
        _logger.info("audit_event", extra={"structured": entry})
        return entry
