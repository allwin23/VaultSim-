"""Local LangChain reasoning client (zero external API required by default)."""

from typing import List, Optional

from app.services.langchain_courtroom import CourtroomMultiAgentSystem


class GeminiClient:
    """Backward-compatible client routing chat queries through the encrypted courtroom system."""

    @staticmethod
    def chat(message: str, documents: Optional[List[dict]] = None) -> str:
        system = CourtroomMultiAgentSystem(use_live_llm=False)
        docs = documents or [{"filename": "chat_query.txt", "text": message}]
        result = system.run_workflow(question=message, documents=docs, session_id="client")
        return result["verdict"]
