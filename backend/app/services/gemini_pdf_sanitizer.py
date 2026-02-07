import pymupdf
import time

from app.services.gemini_text import sanitize_text
from app.models.audit_log import AuditLog
from app.core.database import SessionLocal

MAX_PAGES = 10
BATCH_SIZE = 2   # pages per Gemini call


async def sanitize_pdf_file(file, session_id=None, ip_address=None):

    start_time = time.time()
    db = SessionLocal()

    # 🔹 EVENT 1 — Upload received
    db.add(AuditLog(
        session_id=session_id,
        event_type="UPLOAD_RECEIVED",
        event_metadata={
            "filename": file.filename
        },
        ip_address=ip_address
    ))
    db.commit()

    # Read PDF
    pdf_bytes = await file.read()
    doc = pymupdf.open(stream=pdf_bytes)
    total_pages = len(doc)

    # 🔹 EVENT 2 — Text extracted
    db.add(AuditLog(
        session_id=session_id,
        event_type="TEXT_EXTRACTED",
        event_metadata={
            "pages": total_pages
        },
        ip_address=ip_address
    ))
    db.commit()

    # Page limit guard
    if total_pages > MAX_PAGES:
        db.add(AuditLog(
            session_id=session_id,
            event_type="PDF_REJECTED_TOO_LARGE",
            event_metadata={
                "pages": total_pages
            },
            ip_address=ip_address
        ))
        db.commit()
        db.close()

        return {
            "status": "too_large",
            "message": "PDF exceeds max allowed pages (10)",
            "pages": total_pages
        }

    # --- batching Gemini calls ---
    all_tokens = {}

    for start in range(0, total_pages, BATCH_SIZE):

        batch_text = ""

        for page_num in range(start, min(start + BATCH_SIZE, total_pages)):
            batch_text += doc[page_num].get_text()

        result = await sanitize_text(batch_text)
        all_tokens.update(result["tokens"])

    # 🔹 EVENT 3 — Gemini analysis complete
    db.add(AuditLog(
        session_id=session_id,
        event_type="GEMINI_ANALYSIS",
        event_metadata={
            "tokens_detected": len(all_tokens),
            "batches": (total_pages // BATCH_SIZE) + 1
        },
        ip_address=ip_address
    ))
    db.commit()

    # --- physical redaction ---
    for page in doc:

        words_on_page = page.get_text("words")

        for token, original in all_tokens.items():
            for w in words_on_page:
                if original in w[4]:
                    rect = pymupdf.Rect(w[:4])
                    page.add_redact_annot(rect, fill=(0, 0, 0))

        page.apply_redactions()

    redacted_pdf_bytes = doc.write()

    processing_time = round(time.time() - start_time, 2)

    # 🔹 EVENT 4 — Redaction complete
    db.add(AuditLog(
        session_id=session_id,
        event_type="REDACTION_COMPLETE",
        event_metadata={
            "pages": total_pages,
            "processing_time": processing_time
        },
        ip_address=ip_address
    ))
    db.commit()
    db.close()

    return {
        "pdf_bytes": redacted_pdf_bytes,
        "tokens": all_tokens,
        "pages": total_pages,
        "processing_time_sec": processing_time,
        "gemini_calls": (total_pages // BATCH_SIZE) + 1
    }
