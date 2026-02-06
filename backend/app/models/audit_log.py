"""Audit log model"""

class AuditLog:
    id: int
    event: str
    user_id: str
    timestamp: str
    details: dict
