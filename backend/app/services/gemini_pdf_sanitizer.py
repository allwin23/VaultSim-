import pymupdf
import time

from app.services.gemini_text import sanitize_text
from app.models.audit_log import AuditLog
from app.core.database import SessionLocal

MAX_PAGES = 10
BATCH_SIZE = 2  # pages per Gemini call


async def sanitize_pdf_file(file, session_id=None, ip_address=None):
    start_time = time.time()
    db = SessionLocal()

    # 🔹 EVENT 1 — Upload received
    db.add(
        AuditLog(
            session_id=session_id,
            event_type="UPLOAD_RECEIVED",
            event_metadata={"filename": file.filename},
            ip_address=ip_address,
        )
    )
    db.commit()

    # Read PDF
    pdf_bytes = await file.read()
    doc = pymupdf.open(stream=pdf_bytes)

    # Limit pages
    if doc.page_count > MAX_PAGES:
        doc = doc[:MAX_PAGES]

    total_pages = doc.page_count
    all_tokens = {}

    # --- text extraction + entity detection ---
    full_text = ""
    for page_num, page in enumerate(doc):
        page_text = page.get_text()
        full_text += f"\n--- PAGE {page_num + 1} ---\n{page_text}"

    # Batch process with Gemini
    for start in range(0, total_pages, BATCH_SIZE):
        end = min(start + BATCH_SIZE, total_pages)
        page_range = list(range(start, end))

        pages_text = ""
        for page_num in page_range:
            pages_text += f"\n--- PAGE {page_num + 1} ---\n{doc[page_num].get_text()}"

        # 🔹 EVENT 2 — Gemini batch processing
        db.add(
            AuditLog(
                session_id=session_id,
                event_type="BATCH_PROCESSING",
                event_metadata={
                    "pages": page_range,
                    "batch": (start // BATCH_SIZE) + 1,
                },
                ip_address=ip_address,
            )
        )
        db.commit()

        # Sanitize batch
        result = await sanitize_text(pages_text)
        batch_tokens = result["tokens"]
        all_tokens.update(batch_tokens)

    # 🔹 EVENT 3 — Token mapping ready
    db.add(
        AuditLog(
            session_id=session_id,
            event_type="TOKEN_MAPPING_COMPLETE",
            event_metadata={
                "tokens_detected": len(all_tokens),
                "batches": (total_pages // BATCH_SIZE) + 1,
            },
            ip_address=ip_address,
        )
    )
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
    db.add(
        AuditLog(
            session_id=session_id,
            event_type="REDACTION_COMPLETE",
            event_metadata={"pages": total_pages, "processing_time": processing_time},
            ip_address=ip_address,
        )
    )
    db.commit()
    db.close()

    return {
        "pdf_bytes": redacted_pdf_bytes,
        "tokens": all_tokens,
        "pages": total_pages,
        "processing_time_sec": processing_time,
        "gemini_calls": (total_pages // BATCH_SIZE) + 1,
    }
