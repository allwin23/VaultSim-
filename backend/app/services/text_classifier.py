"""Legal document style & sensitivity classifier."""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


LEGAL_CLASSES: tuple[str, ...] = (
    "court_motion",
    "deposition_transcript",
    "contract_nda",
    "judicial_opinion",
    "evidentiary_notice",
)

CLASS_WEIGHTS: Dict[str, Dict[str, float]] = {
    "court_motion": {
        "motion": 2.5,
        "plaintiff": 1.5,
        "defendant": 1.5,
        "memorandum of law": 3.0,
        "prayer for relief": 3.0,
        "dismiss": 2.0,
        "summary judgment": 3.0,
        "respectfully submits": 2.5,
        "docket": 1.2,
    },
    "deposition_transcript": {
        "deposition": 3.5,
        "sworn testimony": 3.0,
        "direct examination": 3.0,
        "cross-examination": 3.0,
        "q.": 2.0,
        "a.": 2.0,
        "witness:": 2.5,
        "the court:": 1.8,
        "transcript": 2.0,
    },
    "contract_nda": {
        "agreement": 2.0,
        "non-disclosure": 3.5,
        "confidential information": 2.5,
        "hereinafter": 2.5,
        "indemnify": 2.5,
        "governing law": 2.5,
        "counterparts": 2.0,
        "effective date": 2.0,
        "party": 1.2,
    },
    "judicial_opinion": {
        "opinion": 2.5,
        "it is ordered": 3.5,
        "affirmed": 3.0,
        "reversed": 2.5,
        "remanded": 3.0,
        "holding": 2.5,
        "precedent": 2.0,
        "circuit": 2.0,
        "justice": 2.0,
    },
    "evidentiary_notice": {
        "notice": 2.2,
        "subpoena": 3.5,
        "exhibit": 2.5,
        "chain of custody": 3.5,
        "bates": 2.5,
        "affidavit": 2.0,
        "production of documents": 2.8,
        "records custodian": 2.5,
    },
}


@dataclass
class ClassificationResult:
    """Structured output of legal text classification."""

    label: str
    confidence: float
    sensitivity_tier: str
    scores: Dict[str, float]
    engine: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "confidence": self.confidence,
            "sensitivity_tier": self.sensitivity_tier,
            "scores": self.scores,
            "engine": self.engine,
        }


class LegalTextClassifier:
    """Multi-style legal text classifier with calibrated softmax-like scoring."""

    @classmethod
    def classify(
        cls,
        text: str,
        *,
        hinted_style: Optional[str] = None,
        entity_count: int = 0,
    ) -> ClassificationResult:
        """Classify legal text across `LEGAL_CLASSES` and determine sensitivity tier."""
        lower = (text or "").lower()
        raw_scores: Dict[str, float] = {}

        for label, lexicon in CLASS_WEIGHTS.items():
            score = 0.1  # small prior
            for term, weight in lexicon.items():
                if term in lower:
                    occurrences = min(lower.count(term), 3)
                    score += weight * (1.0 + 0.15 * (occurrences - 1))
            if hinted_style and hinted_style == label:
                score += 1.0
            raw_scores[label] = round(score, 4)

        total = sum(raw_scores.values()) or 1.0
        probabilities = {k: round(v / total, 4) for k, v in raw_scores.items()}
        best_label = max(probabilities, key=lambda k: probabilities[k])
        confidence = probabilities[best_label]

        sensitivity_tier = cls._infer_sensitivity(lower, entity_count)
        return ClassificationResult(
            label=best_label,
            confidence=confidence,
            sensitivity_tier=sensitivity_tier,
            scores=probabilities,
            engine="vaultsim-legal-classifier-v2",
        )

    @staticmethod
    def _infer_sensitivity(lower_text: str, entity_count: int) -> str:
        high_markers = ("ssn", "social security", "privileged", "under seal", "confidential", "bank account")
        if entity_count >= 3 or any(marker in lower_text for marker in high_markers):
            return "restricted"
        if entity_count >= 1 or "attorney-client" in lower_text or "exhibit" in lower_text:
            return "confidential"
        return "internal"
