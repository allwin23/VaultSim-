"""LangChain multi-agent courtroom & secure chat API endpoints."""

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.services.computer_agent_harness import EncryptedComputerAgentSystem
from app.services.langchain_courtroom import CourtroomMultiAgentSystem
from app.services.sanitized_output_service import SanitizedOutputService

router = APIRouter(prefix="/api", tags=["courtroom"])


class DocumentInput(BaseModel):
    filename: str = "case_context.txt"
    text: str


class ChatMessageInput(BaseModel):
    role: str
    content: str


class ChatRequestPayload(BaseModel):
    message: str
    conversation_history: List[ChatMessageInput] = Field(default_factory=list)
    documents: List[DocumentInput] = Field(default_factory=list)


class CourtroomAnalyzeRequest(BaseModel):
    question: str
    documents: List[DocumentInput]


class ComputerExecuteRequest(BaseModel):
    task: str
    workspace_subdir: str = "."
    target_files: List[str] = Field(default_factory=list)
    shell_command: Optional[str] = "ls -la"
    write_report: bool = False


def _load_session_documents(db: Session, session_id: str) -> List[Dict[str, str]]:
    """Load previously sanitized session outputs from DB if available."""
    try:
        service = SanitizedOutputService(db)
        outputs = service.get_outputs_by_session(session_id)
        return [
            {
                "filename": f"{item.input_type}_{item.processing_id[:8]}.txt",
                "text": item.tokenized_content,
            }
            for item in outputs[:5]
            if item.tokenized_content
        ]
    except Exception:  # noqa: BLE001
        return []


@router.post("/chat")
async def courtroom_chat(
    request: Request,
    payload: ChatRequestPayload,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Execute the LangChain multi-agent courtroom workflow over encrypted/tokenized session context.
    """
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    session_id = request.headers.get("session-id") or request.headers.get("X-Session-ID") or "default"
    docs: List[Dict[str, str]] = [
        {"filename": d.filename, "text": d.text} for d in payload.documents if d.text.strip()
    ]

    if not docs:
        docs = _load_session_documents(db, session_id)

    if not docs:
        history_text = "\n".join(f"{m.role}: {m.content}" for m in payload.conversation_history[-4:])
        combined = f"{history_text}\nuser: {payload.message}".strip()
        docs = [{"filename": "chat_submission.txt", "text": combined}]

    system = CourtroomMultiAgentSystem()
    return system.run_workflow(
        question=payload.message,
        documents=docs,
        session_id=session_id,
    )


@router.post("/courtroom/analyze")
async def analyze_courtroom_case(
    request: Request,
    payload: CourtroomAnalyzeRequest,
) -> Dict[str, Any]:
    """Run multi-agent courtroom analysis across explicitly supplied multi-style legal filings."""
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    if not payload.documents:
        raise HTTPException(status_code=400, detail="At least one document is required")

    session_id = request.headers.get("session-id") or request.headers.get("X-Session-ID") or "default"
    system = CourtroomMultiAgentSystem()
    return system.run_workflow(
        question=payload.question,
        documents=[{"filename": d.filename, "text": d.text} for d in payload.documents],
        session_id=session_id,
    )


@router.post("/computer/execute")
async def execute_encrypted_computer_agent(
    request: Request,
    payload: ComputerExecuteRequest,
) -> Dict[str, Any]:
    """
    Execute the zero-API encrypted computer-use LangGraph agent over a sandboxed workspace.
    """
    if not payload.task.strip():
        raise HTTPException(status_code=400, detail="Task cannot be empty")

    session_id = request.headers.get("session-id") or request.headers.get("X-Session-ID") or "default"
    base_root = Path(settings.COMPUTER_WORKSPACE_ROOT or Path.cwd()).resolve()
    target_root = (base_root / (payload.workspace_subdir or ".")).resolve()
    if not target_root.is_relative_to(base_root) or not target_root.is_dir():
        raise HTTPException(status_code=400, detail="Invalid workspace subdirectory")

    system = EncryptedComputerAgentSystem()
    return system.run_computer_task(
        task=payload.task,
        workspace_root=target_root,
        session_id=session_id,
        target_files=payload.target_files or None,
        shell_command=payload.shell_command,
        write_report=payload.write_report,
    )


def run_query(q: str, documents: Optional[List[Dict[str, str]]] = None) -> dict:
    """Backward-compatible helper delegating to `CourtroomMultiAgentSystem`."""
    system = CourtroomMultiAgentSystem(use_live_llm=False)
    docs = documents or [{"filename": "query.txt", "text": q}]
    res = system.run_workflow(question=q, documents=docs, session_id="helper")
    return {"result": res["agent_trace"], "verdict": res["verdict"], "protection": res["protection"]}
