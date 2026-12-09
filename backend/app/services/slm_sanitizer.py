"""Fine-tuned PyTorch SLM + structured guard layer for context-aware local PII & secret encryption."""

from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any, Callable, Dict, List, Optional

from app.core.observability import get_structured_logger, run_with_retry_and_fallback
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.services.finetuned_slm import get_finetuned_slm_runner
from app.services.leak_scanner import LeakScanner

logger = get_structured_logger(__name__)

# High-assurance structural guards complementing the fine-tuned PyTorch CharCNN+BiGRU SLM.
CONTEXTUAL_PII_PATTERNS: List[tuple[str, re.Pattern[str], float]] = [
    (
        "SECRET",
        re.compile(
            r"\b(?:sk_live_[A-Za-z0-9]{8,}|AIza[A-Za-z0-9_-]{10,}|ghp_[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{12,})\b|"
            r"-----BEGIN [A-Z ]+PRIVATE KEY-----"
        ),
        0.99,
    ),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), 0.99),
    ("CREDIT_CARD", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"), 0.97),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), 0.98),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"), 0.95),
    ("MONEY", re.compile(r"\$\d{1,3}(?:,\d{3})*(?:\.\d{2})?\b"), 0.90),
    (
        "ADDRESS",
        re.compile(
            r"\b\d{1,5}\s+[A-Z][A-Za-z0-9.\s]{2,30}\s+(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Lane|Ln|Court|Ct)\b\.?"
        ),
        0.91,
    ),
    (
        "PERSON",
        re.compile(
            r"(?:(?:Plaintiff|Defendant|Witness|Counsel|Mr\.|Ms\.|Mrs\.|Dr\.|Judge|Hon\.|Client|Signatory|Appellant|Respondent|Records\s+Custodian|Custodian|Recipient):?\s+)"
            r"([A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20})"
        ),
        0.88,
    ),
]

LEGAL_EXEMPT_TERMS = {
    "Supreme Court",
    "District Court",
    "Circuit Court",
    "United States",
    "Federal Rule",
    "Civil Procedure",
    "Delaware Law",
    "New York",
    "Confidential Information",
    "Summary Judgment",
    "Effective Date",
    "Governing Law",
    "Records Custodian",
    "Prayer For Relief",
    "Memorandum Of Law",
}


@dataclass
class SanitizationResult:
    """Structured result returned by `CompactSLMSanitizer`."""

    sanitized_text: str
    tokens: Dict[str, str]
    entities: List[Dict[str, Any]]
    engine: str
    leak_scan: Dict[str, Any]
    used_fallback: bool = False
    slm_entities_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sanitized_text": self.sanitized_text,
            "tokens": self.tokens,
            "entities": self.entities,
            "engine": self.engine,
            "leak_scan": self.leak_scan,
            "used_fallback": self.used_fallback,
            "slm_entities_count": self.slm_entities_count,
        }


class CompactSLMSanitizer:
    """
    Zero-API local encryption/tokenization layer powered by the fine-tuned PyTorch SLM.

    Primary entity extraction runs locally via `VaultSimPIITagger` (`finetuned_pii_slm.pt`),
    paired with deterministic structural guards and mandatory `LeakScanner` verification.
    """

    def __init__(
        self,
        *,
        llm_extractor: Optional[Callable[[str], List[Dict[str, Any]]]] = None,
        policy_version: str = DEFAULT_PIPELINE_CONFIG.harness_policy.version,
        use_finetuned_model: bool = True,
    ) -> None:
        self.llm_extractor = llm_extractor
        self.policy_version = policy_version
        self.use_finetuned_model = use_finetuned_model

    def sanitize(
        self,
        text: str,
        *,
        session_id: str = "default",
        use_llm: bool = False,
    ) -> SanitizationResult:
        """Detect sensitive entities locally, tokenize deterministically, and verify zero leaks."""
        source_text = text or ""
        used_fallback = False

        slm_entities: List[Dict[str, Any]] = []
        slm_loaded = False
        if self.use_finetuned_model:
            runner = get_finetuned_slm_runner()
            if runner.is_available():
                slm_loaded = True
                slm_entities = runner.predict_entities(source_text)

        guard_entities = self._detect_guard_entities(source_text)
        entities = self._merge_entities(slm_entities, guard_entities)
        engine = "vaultsim-finetuned-pytorch-slm" if slm_loaded else "compact-slm-guard"

        # Optional external LLM refinement only if explicitly requested and configured
        if use_llm and self.llm_extractor is not None:
            llm_entities, used_fallback, _ = run_with_retry_and_fallback(
                lambda: self.llm_extractor(source_text),
                lambda _exc: [],
                max_retries=DEFAULT_PIPELINE_CONFIG.models["reasoning_llm"].max_retries,
                base_delay_sec=0.05,
                logger=logger,
                stage="slm_llm_refinement",
            )
            if llm_entities:
                entities = self._merge_entities(entities, llm_entities)
                engine = f"{engine}+llm"

        token_map: Dict[str, str] = {}
        reverse_map: Dict[str, str] = {}
        sanitized = source_text

        unique_entities = sorted(
            {e["text"]: e for e in entities if e.get("text")}.values(),
            key=lambda item: len(item["text"]),
            reverse=True,
        )

        for entity in unique_entities:
            raw_val = entity["text"].strip()
            if not raw_val or raw_val in LEGAL_EXEMPT_TERMS:
                continue
            # Avoid replacing inside an already emitted TOKEN_... placeholder
            if raw_val.startswith("TOKEN_"):
                continue
            if raw_val not in reverse_map:
                digest = hashlib.sha256(
                    f"{session_id}:{entity['type']}:{raw_val}".encode("utf-8")
                ).hexdigest()[:8]
                token = f"TOKEN_{entity['type']}_{digest}"
                reverse_map[raw_val] = token
                token_map[token] = raw_val
            else:
                token = reverse_map[raw_val]

            sanitized = sanitized.replace(raw_val, f"[{token}]")

        leak_report = LeakScanner.scan(
            sanitized,
            token_map=token_map,
            forbidden_values=token_map.values(),
        )
        return SanitizationResult(
            sanitized_text=sanitized,
            tokens=token_map,
            entities=unique_entities,
            engine=engine,
            leak_scan=leak_report,
            used_fallback=used_fallback,
            slm_entities_count=len(slm_entities),
        )

    @staticmethod
    def _detect_guard_entities(text: str) -> List[Dict[str, Any]]:
        entities: List[Dict[str, Any]] = []
        seen_values: set[str] = set()

        for entity_type, pattern, confidence in CONTEXTUAL_PII_PATTERNS:
            for match in pattern.finditer(text):
                value = match.group(1) if match.lastindex else match.group(0)
                cleaned = value.strip().rstrip(".,;")
                if not cleaned or cleaned in LEGAL_EXEMPT_TERMS or cleaned in seen_values:
                    continue
                seen_values.add(cleaned)
                entities.append(
                    {
                        "text": cleaned,
                        "type": entity_type,
                        "confidence": confidence,
                        "source": "structural_guard",
                    }
                )

        kv_pattern = re.compile(
            r"(?:Name|Claimant|Respondent|Signatory|Account\s*Holder|Email\s*Address|Contact|API_KEY|SECRET_KEY|PASSWORD)\s*[:=]\s*([^\n,;\"']+)",
            re.IGNORECASE,
        )
        for match in kv_pattern.finditer(text):
            val = match.group(1).strip()
            if val and val not in LEGAL_EXEMPT_TERMS and val not in seen_values and "[" not in val:
                seen_values.add(val)
                ent_type = "EMAIL" if "@" in val else ("SECRET" if "_" in val or len(val) > 18 else "PERSON")
                entities.append(
                    {
                        "text": val,
                        "type": ent_type,
                        "confidence": 0.92,
                        "source": "structural_guard",
                    }
                )

        return entities

    @staticmethod
    def _is_valid_entity(val: str, ent_type: str) -> bool:
        if not val or val in LEGAL_EXEMPT_TERMS:
            return False
        if ent_type == "EMAIL":
            return "@" in val and "." in val.split("@", 1)[-1]
        if ent_type == "SSN":
            return bool(re.fullmatch(r"\d{3}-\d{2}-\d{4}", val))
        if ent_type == "CREDIT_CARD":
            digits = sum(c.isdigit() for c in val)
            return 13 <= digits <= 19 and not any(c.isalpha() for c in val)
        if ent_type == "PHONE":
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
                return False
            digits = sum(c.isdigit() for c in val)
            return 7 <= digits <= 15 and not any(c.isalpha() for c in val)
        if ent_type == "MONEY":
            return val.startswith("$") or bool(re.fullmatch(r"[\d,]+\.\d{2}", val))
        if ent_type == "ADDRESS":
            return bool(re.match(r"^\d{1,5}\s+", val))
        if ent_type == "PERSON":
            if ":" in val or "_" in val:
                return False
            non_person_words = {
                "agreement", "information", "court", "law", "notice", "motion",
                "opinion", "transcript", "exhibit", "judgment", "relief", "custody",
            }
            words = val.split()
            if any(w.lower() in non_person_words for w in words):
                return False
            return 2 <= len(words) <= 4 and all(w[:1].isupper() for w in words if w)
        if ent_type == "SECRET":
            return len(val) >= 12 and ("_" in val or "-" in val or val.startswith(("AIza", "AKIA", "ghp_", "-----BEGIN")))
        return True

    @classmethod
    def _merge_entities(
        cls,
        primary: List[Dict[str, Any]],
        secondary: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for item in list(primary) + list(secondary):
            val = str(item.get("text", "")).strip().rstrip(".,;")
            ent_type = str(item.get("type", "PII")).upper()
            conf = float(item.get("confidence", 0.0))
            if not val or conf < 0.55 or not cls._is_valid_entity(val, ent_type):
                continue
            # Prefer neural entity label when already present unless secondary has higher confidence
            if val not in merged or conf > float(merged[val].get("confidence", 0.0)):
                merged[val] = {
                    "text": val,
                    "type": ent_type,
                    "confidence": conf,
                    "source": item.get("source", "slm"),
                }
        return list(merged.values())


def parse_llm_entity_json(raw_text: str) -> List[Dict[str, Any]]:
    """Parse JSON array from optional LLM output, stripping optional Markdown fences."""
    cleaned = (raw_text or "").strip()
    if "```json" in cleaned:
        cleaned = cleaned.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in cleaned:
        cleaned = cleaned.split("```", 1)[1].split("```", 1)[0].strip()
    parsed = json.loads(cleaned)
    return parsed if isinstance(parsed, list) else []
