"""Zero-API-default text sanitization service powered by the fine-tuned PyTorch SLM."""

import time
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.observability import get_structured_logger, metrics_registry
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.services.document_parser import DocumentParser
from app.services.slm_sanitizer import CompactSLMSanitizer, parse_llm_entity_json
from app.services.text_classifier import LegalTextClassifier

logger = get_structured_logger(__name__)


def _optional_gemini_extract_entities(text: str) -> List[Dict[str, Any]]:
    if not settings.GEMINI_API_KEY or not settings.USE_EXTERNAL_API_FOR_SANITIZATION:
        raise RuntimeError("External API sanitization disabled")
    from google import genai

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    prompt_template = DEFAULT_PIPELINE_CONFIG.prompts["pii_extraction"].template
    response = client.models.generate_content(
        model=settings.GEMINI_MODEL or "gemini-2.5-flash",
        contents=prompt_template.format(text=text),
    )
    return parse_llm_entity_json(response.text or "[]")


async def sanitize_text(
    text: str,
    *,
    session_id: str = "default",
    filename: str = "input.txt",
    use_llm: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Parse, classify, and sanitize input text locally using the fine-tuned PyTorch SLM.
    External API refinement is disabled by default (`USE_EXTERNAL_API_FOR_SANITIZATION=False`).
    """
    start = time.perf_counter()
    parsed = DocumentParser.parse_text(text, filename=filename)

    should_use_llm = (
        bool(settings.USE_EXTERNAL_API_FOR_SANITIZATION and settings.GEMINI_API_KEY)
        if use_llm is None
        else bool(use_llm and settings.GEMINI_API_KEY)
    )
    sanitizer = CompactSLMSanitizer(
        llm_extractor=_optional_gemini_extract_entities if should_use_llm else None,
        use_finetuned_model=True,
    )
    result = sanitizer.sanitize(text, session_id=session_id, use_llm=should_use_llm)

    classification = LegalTextClassifier.classify(
        text,
        hinted_style=parsed.detected_style,
        entity_count=len(result.tokens),
    )

    latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
    metrics_registry.record_stage(
        "sanitize_text",
        latency_ms,
        used_fallback=result.used_fallback,
        entities_shielded=len(result.tokens),
        leaks_detected=result.leak_scan["leak_count"],
    )
    logger.info(
        "sanitize_text_complete",
        extra={
            "structured": {
                "session_id": session_id,
                "doc_class": classification.label,
                "tokens_count": len(result.tokens),
                "slm_entities_count": result.slm_entities_count,
                "protected": result.leak_scan["protected"],
                "latency_ms": latency_ms,
                "engine": result.engine,
            }
        },
    )

    return {
        "sanitized_text": result.sanitized_text,
        "tokens": result.tokens,
        "engine": result.engine,
        "parsed": parsed.to_dict(),
        "classification": classification.to_dict(),
        "leak_scan": result.leak_scan,
        "slm_entities_count": result.slm_entities_count,
        "latency_ms": latency_ms,
        "pipeline_version": DEFAULT_PIPELINE_CONFIG.pipeline_version,
        "used_fallback": result.used_fallback,
    }
