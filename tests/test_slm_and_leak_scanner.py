"""Unit tests for CompactSLMSanitizer, LeakScanner, and retry/fallback reliability."""

from app.core.observability import MetricsRegistry, run_with_retry_and_fallback
from app.services.leak_scanner import LeakScanner
from app.services.slm_sanitizer import CompactSLMSanitizer


def test_compact_slm_sanitizer_shields_pii_and_preserves_legal_terms():
    sample = (
        "Plaintiff Jordan Blake residing at 742 Evergreen Terrace Street filed in Supreme Court. "
        "Email: jordan.blake@example.org, Phone: (415) 555-0192, SSN: 123-45-6789, Claim: $45,000.00."
    )
    sanitizer = CompactSLMSanitizer()
    result = sanitizer.sanitize(sample, session_id="sess-test-1", use_llm=False)

    assert "123-45-6789" not in result.sanitized_text
    assert "jordan.blake@example.org" not in result.sanitized_text
    assert "415" not in result.sanitized_text
    assert "Jordan Blake" not in result.sanitized_text
    assert "Supreme Court" in result.sanitized_text
    assert len(result.tokens) >= 4
    assert result.leak_scan["protected"] is True
    assert result.leak_scan["leak_count"] == 0


def test_leak_scanner_detects_residual_raw_pii():
    token_map = {"TOKEN_PERSON_abc12345": "Elena Rostova"}
    leaked_text = "Counsel cited Elena Rostova and ssn 123-45-6789 in summary."
    scan = LeakScanner.scan(leaked_text, token_map=token_map)
    assert scan["protected"] is False
    assert scan["leak_count"] >= 2


def test_retry_and_fallback_handles_primary_failure():
    attempts = {"count": 0}

    def flaky():
        attempts["count"] += 1
        raise RuntimeError("transient upstream timeout")

    val, used_fallback, err = run_with_retry_and_fallback(
        flaky,
        lambda exc: f"fallback:{exc}",
        max_retries=2,
        base_delay_sec=0.0,
        stage="unit_test",
    )
    assert attempts["count"] == 3
    assert used_fallback is True
    assert "transient upstream timeout" in (err or "")
    assert val.startswith("fallback:")


def test_metrics_registry_computes_percentiles():
    reg = MetricsRegistry()
    for latency in (10.0, 20.0, 30.0, 40.0, 100.0):
        reg.record_stage("sanitize_text", latency, entities_shielded=2, leaks_detected=0)

    snap = reg.snapshot()
    assert snap["overall"]["total_operations"] == 5
    assert snap["overall"]["protection_rate_pct"] == 100.0
    assert snap["stages"]["sanitize_text"]["p50_ms"] == 30.0
    assert snap["stages"]["sanitize_text"]["p95_ms"] >= 40.0
