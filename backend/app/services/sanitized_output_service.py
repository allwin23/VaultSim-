from typing import List

from app.core.database import SessionLocal
from app.models.sanitized_output import SanitizedOutput


class SanitizedOutputService:
    def __init__(self, db=None):
        self.db = db or SessionLocal()
        self.should_close_db = db is None

    def store_output(
        self,
        session_id: str,
        processing_id: str,
        input_type: str,
        tokenized_content: str,
        engine: str = "vaultsim-finetuned-pytorch-slm",
    ):
        try:
            sanitized_record = SanitizedOutput(
                session_id=session_id,
                processing_id=processing_id,
                input_type=input_type,
                tokenized_content=tokenized_content,
                engine=engine,
            )
            self.db.add(sanitized_record)
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            raise exc
        finally:
            if self.should_close_db:
                self.db.close()

    async def store_text_output(
        self,
        session_id: str,
        processing_id: str,
        sanitized_text: str,
        engine: str = "vaultsim-finetuned-pytorch-slm",
    ):
        self.store_output(
            session_id=session_id,
            processing_id=processing_id,
            input_type="text",
            tokenized_content=sanitized_text,
            engine=engine,
        )

    async def store_pdf_output(
        self,
        session_id: str,
        processing_id: str,
        pdf_bytes: bytes,
        tokens: List[str],
        engine: str = "vaultsim-finetuned-pytorch-slm",
    ):
        del pdf_bytes  # Only tokenized placeholders are persisted, never raw PDF bytes
        tokenized_content = " ".join(tokens)
        self.store_output(
            session_id=session_id,
            processing_id=processing_id,
            input_type="pdf",
            tokenized_content=tokenized_content,
            engine=engine,
        )

    def get_outputs_by_processing_id(self, processing_id: str) -> List[SanitizedOutput]:
        try:
            return (
                self.db.query(SanitizedOutput)
                .filter(SanitizedOutput.processing_id == processing_id)
                .order_by(SanitizedOutput.created_at)
                .all()
            )
        finally:
            if self.should_close_db:
                self.db.close()

    def get_outputs_by_session(self, session_id: str) -> List[SanitizedOutput]:
        try:
            return (
                self.db.query(SanitizedOutput)
                .filter(SanitizedOutput.session_id == session_id)
                .order_by(SanitizedOutput.created_at.desc())
                .all()
            )
        finally:
            if self.should_close_db:
                self.db.close()
