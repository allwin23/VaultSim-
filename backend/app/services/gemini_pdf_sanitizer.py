import pymupdf
from app.services.gemini_text import sanitize_text
import time

MAX_PAGES = 10
BATCH_SIZE = 2   # pages per Gemini call


async def sanitize_pdf_file(file):

    start_time = time.time()


    pdf_bytes = await file.read()
    doc = pymupdf.open(stream=pdf_bytes)
    processing_time = round(time.time() - start_time, 2)
    total_pages = len(doc)

    if total_pages > MAX_PAGES:
        return {
            "status": "too_large",
            "message": "PDF exceeds max allowed pages (10)",
            "pages": total_pages
        }

    # --- batching text extraction ---
    all_tokens = {}

    for start in range(0, total_pages, BATCH_SIZE):

        batch_text = ""

        for page_num in range(start, min(start + BATCH_SIZE, total_pages)):
            batch_text += doc[page_num].get_text()

        result = await sanitize_text(batch_text)

        # merge tokens
        all_tokens.update(result["tokens"])

    # --- physical redaction using merged tokens ---
    for page in doc:

        words_on_page = page.get_text("words")

        for token, original in all_tokens.items():
            for w in words_on_page:
                if original in w[4]:
                    rect = pymupdf.Rect(w[:4])
                    page.add_redact_annot(rect, fill=(0, 0, 0))

        page.apply_redactions()

    redacted_pdf_bytes = doc.write()

    return {
    "pdf_bytes": redacted_pdf_bytes,
    "tokens": all_tokens,
    "pages": total_pages,
    "processing_time_sec": processing_time,
    "gemini_calls": (total_pages // BATCH_SIZE) + 1
}

