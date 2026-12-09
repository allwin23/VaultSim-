"""Multi-format document & PDF sanitization service with classification and physical redaction."""

import time
import uuid
from typing import Any, Dict, Optional

import pymupdf

from app.core.database import SessionLocal
from app.core.observability import get_structured_logger, metrics_registry
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.models.audit_log import AuditLog
from app.services.document_parser import DocumentParser
from app.services.gemini_text import sanitize_text
from app.services.text_classifier import LegalTextClassifier

logger = get_structured_logger(__name__)

MAX_PAGES = 10
BATCH_SIZE = 2


def _safe_audit_log(
    db: Any,
    session_id: Optional[str],
    event_type: str,
    event_metadata: Dict[str, Any],
    ip_address: Optional[str],
) -> None:
    """Persist metadata-only audit log when DB and valid UUID session are available."""
    if db is None or not session_id:
        return
    try:
        uuid.UUID(str(session_id))
        db.add(
            AuditLog(
                session_id=session_id,
                event_type=event_type,
                event_metadata=event_metadata,
                ip_address=ip_address,
            )
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.debug("audit_log_skipped", extra={"structured": {"event_type": event_type, "reason": str(exc)}})


async def sanitize_pdf_file(
    file: Any,
    session_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Parse, classify, tokenize, and physically redact uploaded PDF or text-based legal documents.
    """
    start_time = time.perf_counter()
    db = None
    try:
        db = SessionLocal()
    except Exception:  # noqa: BLE001
        db = None

    filename = getattr(file, "filename", None) or "document.pdf"
    _safe_audit_log(db, session_id, "UPLOAD_RECEIVED", {"filename": filename}, ip_address)

    raw_bytes = await file.read()
    is_pdf = filename.lower().endswith(".pdf") or raw_bytes[:4] == b"%PDF"

    if not is_pdf:
        text_content = raw_bytes.decode("utf-8", errors="replace")
        sanitized_result = await sanitize_text(
            text_content,
            session_id=session_id or "default",
            filename=filename,
        )
        processing_time = round(time.perf_counter() - start_time, 3)
        if db is not None:
            db.close()
        return {
            "is_pdf": False,
            "sanitized_text": sanitized_result["sanitized_text"],
            "tokens": sanitized_result["tokens"],
            "pages": 1,
            "processing_time_sec": processing_time,
            "gemini_calls": 1 if "gemini" in sanitized_result["engine"] else 0,
            "parsed": sanitized_result["parsed"],
            "classification": sanitized_result["classification"],
            "leak_scan": sanitized_result["leak_scan"],
            "pipeline_version": DEFAULT_PIPELINE_CONFIG.pipeline_version,
        }

    doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
    try:
        if doc.page_count > MAX_PAGES:
            doc.select(list(range(MAX_PAGES)))

        total_pages = doc.page_count
        all_tokens: Dict[str, str] = {}
        full_text_parts: list[str] = []
        llm_calls = 0

        for start in range(0, total_pages, BATCH_SIZE):
            end = min(start + BATCH_SIZE, total_pages)
            page_range = list(range(start, end))
            pages_text = "\n".join(
                f"--- PAGE {page_num + 1} ---\n{doc[page_num].get_text()}"
                for page_num in page_range
            )
            full_text_parts.append(pages_text)

            _safe_audit_log(
                db,
                session_id,
                "BATCH_PROCESSING",
                {"pages": page_range, "batch": (start // BATCH_SIZE) + 1},
                ip_address,
            )

            result = await sanitize_text(
                pages_text,
                session_id=session_id or "default",
                filename=filename,
            )
            all_tokens.update(result["tokens"])
            if "gemini" in result["engine"]:
                llm_calls += 1

        combined_text = "\n".join(full_text_parts)
        parsed = DocumentParser.parse_text(combined_text, filename=filename)
        parsed.source_format = "pdf"
        classification = LegalTextClassifier.classify(
            combined_text,
            hinted_style=parsed.detected_style,
            entity_count=len(all_tokens),
        )

        _safe_audit_log(
            db,
            session_id,
            "TOKEN_MAPPING_COMPLETE",
            {"tokens_detected": len(all_tokens), "doc_class": classification.label},
            ip_address,
        )

        # Physical PDF redaction + verification on extracted post-redaction text
        for page in doc:
            for _token, original in all_tokens.items():
                for rect in page.search_for(original):
                    page.add_redact_annot(rect, fill=(0, 0, 0))
            page.apply_redactions()

        redacted_text_check = "\n".join(page.get_text() for page in doc)
        from app.services.leak_scanner import LeakScanner

        leak_scan = LeakScanner.scan(
            redacted_text_check,
            token_map=all_tokens,
            forbidden_values=all_tokens.values(),
        )

        redacted_pdf_bytes = doc.write()
        processing_time = round(time.perf_counter() - start_time, 3)

        _safe_audit_log(
            db,
            session_id,
            "REDACTION_COMPLETE",
            {
                "pages": total_pages,
                "processing_time": processing_time,
                "protected": leak_scan["protected"],
            },
            ip_address,
        )

        metrics_registry.record_stage(
            "sanitize_pdf",
            processing_time * 1000.0,
            entities_shielded=len(all_tokens),
            leaks_detected=leak_scan["leak_count"],
        )

        return {
            "is_pdf": True,
            "pdf_bytes": redacted_pdf_bytes,
            "tokens": all_tokens,
            "pages": total_pages,
            "processing_time_sec": processing_time,
            "gemini_calls": llm_calls,
            "parsed": parsed.to_dict(),
            "classification": classification.to_dict(),
            "leak_scan": leak_scan,
            "pipeline_version": DEFAULT_PIPELINE_CONFIG.pipeline_version,
        }
    finally:
        doc.close()
        if db is not None:
            db.close()
