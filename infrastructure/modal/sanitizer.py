"""Legacy Modal worker stub; active inference runs locally in backend/app/services/finetuned_slm.py."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.slm_sanitizer import CompactSLMSanitizer  # noqa: E402


def sanitize_text_local(text: str, session_id: str = "modal-local") -> dict:
    """Delegate sanitization to the local fine-tuned PyTorch SLM."""
    return CompactSLMSanitizer(use_finetuned_model=True).sanitize(
        text, session_id=session_id, use_llm=False
    ).to_dict()
