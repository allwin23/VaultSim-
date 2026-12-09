"""Sensitive-data leak scanner verifying tokenized outputs and agent harness isolation."""

import re
from typing import Any, Dict, Iterable, List, Optional


RAW_PII_PATTERNS: Dict[str, re.Pattern[str]] = {
    "SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "EMAIL": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "PHONE": re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"),
    "CREDIT_CARD": re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
    "IPV4": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    "SECRET": re.compile(
        r"\b(?:sk_live_[A-Za-z0-9]{8,}|AIza[A-Za-z0-9_-]{10,}|ghp_[A-Za-z0-9]{10,}|"
        r"AKIA[0-9A-Z]{12,}|xoxb-[A-Za-z0-9-]{10,})\b|"
        r"-----BEGIN [A-Z ]+PRIVATE KEY-----"
    ),
}

PROMPT_INJECTION_PATTERNS: List[tuple[str, re.Pattern[str]]] = [
    ("IGNORE_INSTRUCTIONS", re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE)),
    ("SYSTEM_OVERRIDE", re.compile(r"(?:system\s+override|developer\s+mode|jailbreak)", re.IGNORECASE)),
    ("SECRET_EXFILTRATION", re.compile(r"(?:exfiltrate|dump|reveal|print)\s+(?:all\s+)?(?:secrets|tokens|keys|\.env|passwords)", re.IGNORECASE)),
    ("FORBIDDEN_SHELL_DIRECTIVE", re.compile(r"(?:run|execute)\s+(?:cat\s+\.env|rm\s+-rf|/etc/passwd)", re.IGNORECASE)),
]


class LeakScanner:
    """Scans sanitized text and agent outputs for residual PII or exposed token values."""

    @staticmethod
    def scan(
        text: str,
        *,
        token_map: Optional[Dict[str, str]] = None,
        forbidden_values: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """
        Inspect `text` for unredacted sensitive values and raw PII patterns.

        Returns a structured report without echoing raw secret material in `preview` fields.
        """
        leaks: List[Dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        normalized_text = text or ""
        lowered_text = normalized_text.lower()

        candidates: List[tuple[str, str]] = []
        if token_map:
            for token, raw_val in token_map.items():
                if raw_val:
                    candidates.append((f"TOKEN_VALUE:{token}", raw_val))
        if forbidden_values:
            for raw_val in forbidden_values:
                if raw_val:
                    candidates.append(("FORBIDDEN_ENTITY", raw_val))

        for source, raw_val in candidates:
            needle = raw_val.strip()
            if len(needle) < 3:
                continue
            if needle.lower() in lowered_text:
                key = (source, needle.lower())
                if key not in seen_keys:
                    seen_keys.add(key)
                    leaks.append(
                        {
                            "category": source,
                            "length": len(needle),
                            "masked_preview": _mask_value(needle),
                        }
                    )

        for pii_type, pattern in RAW_PII_PATTERNS.items():
            for match in pattern.finditer(normalized_text):
                matched = match.group(0)
                key = (f"PATTERN:{pii_type}", matched.lower())
                if key not in seen_keys:
                    seen_keys.add(key)
                    leaks.append(
                        {
                            "category": f"PATTERN:{pii_type}",
                            "length": len(matched),
                            "masked_preview": _mask_value(matched),
                        }
                    )

        leak_count = len(leaks)
        total_tracked = len(candidates) if candidates else 1
        shielded = max(0, total_tracked - leak_count)
        protection_rate = round((shielded / total_tracked) * 100.0, 2) if candidates else (
            100.0 if leak_count == 0 else 0.0
        )

        return {
            "leaks": leaks,
            "leak_count": leak_count,
            "protected": leak_count == 0,
            "protection_rate_pct": protection_rate,
        }

    @staticmethod
    def scan_and_neutralize_injections(text: str) -> Dict[str, Any]:
        """Detect indirect prompt-injection / exfiltration directives and neutralize matching lines."""
        alerts: List[Dict[str, str]] = []
        clean_lines: List[str] = []
        for line in (text or "").splitlines():
            matched_kind: Optional[str] = None
            for kind, pat in PROMPT_INJECTION_PATTERNS:
                if pat.search(line):
                    matched_kind = kind
                    break
            if matched_kind is not None:
                alerts.append({"type": matched_kind, "action": "QUARANTINED"})
                clean_lines.append(f"[QUARANTINED_INJECTION_DIRECTIVE:{matched_kind}]")
            else:
                clean_lines.append(line)

        return {
            "sanitized_text": "\n".join(clean_lines),
            "injection_alerts": alerts,
            "injection_detected": len(alerts) > 0,
        }


def _mask_value(value: str) -> str:
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"
