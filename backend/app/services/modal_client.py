"""Optional remote Modal worker client (superseded by local fine-tuned PyTorch SLM)."""

from typing import Dict

from app.services.slm_sanitizer import CompactSLMSanitizer


class ModalClient:
    """Routes sanitization locally when Modal remote workers are disabled."""

    async def sanitize_document(self, text: str, session_id: str) -> Dict:
        result = CompactSLMSanitizer(use_finetuned_model=True).sanitize(
            text, session_id=session_id, use_llm=False
        )
        return result.to_dict()


modal_client = ModalClient()
