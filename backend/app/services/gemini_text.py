# from fastapi import APIRouter, Depends, HTTPException
# from sqlalchemy.orm import Session
# from app.core.database import get_db
# from app.services.session_manager import SessionManager
# from app.services.gemini_pdf_sanitizer import sanitize_text

# router = APIRouter(prefix="/api/sanitize", tags=["sanitize"])

# @router.post("/text")
# async def sanitize_text_api(request: dict, db: Session = Depends(get_db)):

#     session_id = request.get("session_id")
#     text = request.get("text")

#     manager = SessionManager(db)

#     if not manager.validate_session(session_id):
#         raise HTTPException(status_code=401, detail="Invalid session")

#     result = await sanitize_text(text, session_id)

#     return result
import json
import hashlib
from datetime import datetime

from google import genai
from app.core.config import settings

# Create client
client = genai.Client(api_key=settings.GEMINI_API_KEY)

MODEL_NAME = "models/gemini-2.5-flash"   # valid in new SDK


async def sanitize_text(text: str):

    prompt = prompt = f"""
Extract sensitive personal data from the text.

Return ONLY valid JSON.
No explanation.
No markdown.
No text before or after.

Format:
[
  {{"text": "entity_value", "type": "PHONE|EMAIL|NAME|ADDRESS", "confidence": 0.0-1.0}}
]

Text:
{text}
"""

    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt
    )

    try:
        raw = response.text
        entities = json.loads(raw)
    except Exception:
        entities = []

    token_map = {}
    sanitized = text

    for e in entities:
        token = "TOKEN_" + hashlib.sha256(
            f"{e['text']}{datetime.utcnow()}".encode()
        ).hexdigest()[:6]

        token_map[token] = e["text"]
        sanitized = sanitized.replace(e["text"], f"[{token}]")

    return {
        "sanitized_text": sanitized,
        "tokens": token_map,
        "engine": "gemini"
    }
