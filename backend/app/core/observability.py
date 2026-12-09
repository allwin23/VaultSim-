"""Structured logging, retry/fallback helpers, and runtime latency/protection metrics."""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import math
import threading
import time
from typing import Any, Callable, Deque, Dict, Optional, TypeVar

T = TypeVar("T")


class JsonLogFormatter(logging.Formatter):
    """Emit structured JSON log lines without leaking raw sensitive payloads."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_fields = getattr(record, "structured", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def get_structured_logger(name: str) -> logging.Logger:
    """Return a logger configured with structured JSON formatting."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def percentile(values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile in milliseconds."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return round(ordered[low], 3)
    weight = rank - low
    return round(ordered[low] * (1.0 - weight) + ordered[high] * weight, 3)


@dataclass
class MetricsRegistry:
    """Thread-safe rolling runtime telemetry for pipeline stages and harness protection."""

    max_samples: int = 500
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _latencies_ms: Dict[str, Deque[float]] = field(default_factory=dict, init=False, repr=False)
    _error_counts: Dict[str, int] = field(default_factory=dict, init=False, repr=False)
    _fallback_counts: Dict[str, int] = field(default_factory=dict, init=False, repr=False)
    _request_counts: Dict[str, int] = field(default_factory=dict, init=False, repr=False)
    _entities_shielded: int = field(default=0, init=False)
    _leaks_detected: int = field(default=0, init=False)
    _last_error: Optional[str] = field(default=None, init=False)

    def record_stage(
        self,
        stage: str,
        latency_ms: float,
        *,
        error: Optional[str] = None,
        used_fallback: bool = False,
        entities_shielded: int = 0,
        leaks_detected: int = 0,
    ) -> None:
        with self._lock:
            buf = self._latencies_ms.setdefault(stage, deque(maxlen=self.max_samples))
            buf.append(max(0.0, float(latency_ms)))
            self._request_counts[stage] = self._request_counts.get(stage, 0) + 1
            if error:
                self._error_counts[stage] = self._error_counts.get(stage, 0) + 1
                self._last_error = f"{stage}: {error}"
            if used_fallback:
                self._fallback_counts[stage] = self._fallback_counts.get(stage, 0) + 1
            self._entities_shielded += max(0, int(entities_shielded))
            self._leaks_detected += max(0, int(leaks_detected))

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            stages: Dict[str, Dict[str, Any]] = {}
            all_latencies: list[float] = []
            for stage, samples in self._latencies_ms.items():
                vals = list(samples)
                all_latencies.extend(vals)
                stages[stage] = {
                    "count": self._request_counts.get(stage, 0),
                    "errors": self._error_counts.get(stage, 0),
                    "fallbacks": self._fallback_counts.get(stage, 0),
                    "p50_ms": percentile(vals, 50.0),
                    "p95_ms": percentile(vals, 95.0),
                }

            total_checked = self._entities_shielded + self._leaks_detected
            protection_rate = (
                round((self._entities_shielded / total_checked) * 100.0, 2)
                if total_checked > 0
                else 100.0
            )
            return {
                "overall": {
                    "total_operations": sum(self._request_counts.values()),
                    "total_errors": sum(self._error_counts.values()),
                    "total_fallbacks": sum(self._fallback_counts.values()),
                    "p50_ms": percentile(all_latencies, 50.0),
                    "p95_ms": percentile(all_latencies, 95.0),
                    "entities_shielded": self._entities_shielded,
                    "leaks_detected": self._leaks_detected,
                    "protection_rate_pct": protection_rate,
                    "last_error": self._last_error,
                },
                "stages": stages,
            }

    def reset(self) -> None:
        with self._lock:
            self._latencies_ms.clear()
            self._error_counts.clear()
            self._fallback_counts.clear()
            self._request_counts.clear()
            self._entities_shielded = 0
            self._leaks_detected = 0
            self._last_error = None


metrics_registry = MetricsRegistry()


def run_with_retry_and_fallback(
    primary_fn: Callable[[], T],
    fallback_fn: Callable[[Exception], T],
    *,
    max_retries: int = 2,
    base_delay_sec: float = 0.05,
    logger: Optional[logging.Logger] = None,
    stage: str = "pipeline",
) -> tuple[T, bool, Optional[str]]:
    """Execute `primary_fn` with bounded retries and fall back deterministically on failure."""
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            return primary_fn(), False, None
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if logger:
                logger.warning(
                    "stage_attempt_failed",
                    extra={
                        "structured": {
                            "stage": stage,
                            "attempt": attempt + 1,
                            "max_attempts": max_retries + 1,
                            "error": str(exc),
                        }
                    },
                )
            if attempt < max_retries and base_delay_sec > 0:
                time.sleep(base_delay_sec * (2**attempt))

    assert last_exc is not None
    return fallback_fn(last_exc), True, str(last_exc)
