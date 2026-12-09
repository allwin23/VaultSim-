"""Regression tests for security utilities, rate limiter, session lifecycle, DB persistence, and audit logging."""

import asyncio
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.gemini import GeminiClient
from app.core.security import hash_password, verify_password
from app.models.sanitized_output import SanitizedOutput
from app.models.session import Session as SessionModel
from app.services.audit_logger import AuditLogger
from app.services.rate_limiter import RateLimiter
from app.services.sanitized_output_service import SanitizedOutputService
from app.services.session_manager import SessionManager


def test_pbkdf2_password_hashing_and_verification():
    hashed = hash_password("VaultSimSecret!42")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("VaultSimSecret!42", hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert verify_password("anything", "not-a-valid-hash") is False


def test_audit_logger_redacts_raw_pii():
    entry = AuditLogger.log(
        "sanitize_request",
        "user-1",
        {"note": "Uploaded file for clara@example.org SSN 123-45-6789"},
    )
    assert "clara@example.org" not in entry["details"]["note"]
    assert "123-45-6789" not in entry["details"]["note"]


class _FakeAsyncRedis:
    def __init__(self):
        self.sets = {}

    async def zremrangebyscore(self, key, min_score, max_score):
        bucket = self.sets.get(key, {})
        self.sets[key] = {m: s for m, s in bucket.items() if not (min_score <= s <= max_score)}

    async def zcard(self, key):
        return len(self.sets.get(key, {}))

    async def zadd(self, key, mapping):
        bucket = self.sets.setdefault(key, {})
        bucket.update(mapping)

    async def zrange(self, key, start, end, withscores=False):
        items = sorted(self.sets.get(key, {}).items(), key=lambda kv: kv[1])
        sliced = items[start : (end + 1 if end >= 0 else None)]
        return sliced if withscores else [k for k, _ in sliced]

    async def expire(self, key, ttl):
        return True


def test_rate_limiter_enforces_subsecond_bursts():
    limiter = RateLimiter(_FakeAsyncRedis())
    limiter.max_requests = 3

    async def _run():
        results = [await limiter.check_rate_limit("sess-1:/api/chat") for _ in range(4)]
        status = await limiter.get_rate_limit_status("sess-1:/api/chat")
        return results, status

    results, status = asyncio.run(_run())
    assert [r["allowed"] for r in results] == [True, True, True, False]
    assert status["current_requests"] == 3
    assert status["remaining"] == 0


def test_sanitized_output_service_and_session_manager_on_sqlite():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SanitizedOutput.__table__.create(bind=engine)
    SessionModel.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    try:
        # SessionManager sync calls must work safely without a running event loop
        mgr = SessionManager(db)
        created = mgr.create_session("127.0.0.1", "pytest-agent")
        assert mgr.validate_session(created["session_id"]) is True

        # SanitizedOutputService must not prematurely close injected db session
        svc = SanitizedOutputService(db)
        asyncio.run(svc.store_text_output(created["session_id"], "proc-1", "Hello [TOKEN_PERSON_1]"))
        by_proc = svc.get_outputs_by_processing_id("proc-1")
        by_sess = svc.get_outputs_by_session(created["session_id"])
        assert len(by_proc) == 1
        assert len(by_sess) == 1
        assert by_proc[0].tokenized_content == "Hello [TOKEN_PERSON_1]"

        mgr.terminate_session(created["session_id"])
        assert mgr.validate_session(created["session_id"]) is False
    finally:
        db.close()


def test_local_gemini_client_adapter_uses_zero_api_courtroom():
    reply = GeminiClient.chat("Summarize breach liability for Plaintiff Jordan Ellis.")
    assert "Jordan Ellis" not in reply
    assert "Determination" in reply
