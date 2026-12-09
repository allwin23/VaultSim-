"""Full LangChain + LangGraph multi-agent courtroom system over an encrypted agentic harness."""

import base64
from dataclasses import dataclass, field
import hashlib
import json
import re
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple, TypedDict

from cryptography.fernet import Fernet
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import StructuredTool
from langgraph.graph import END, StateGraph
from pydantic import Field

from app.core.config import settings
from app.core.observability import get_structured_logger, metrics_registry, run_with_retry_and_fallback
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.services.document_parser import DocumentParser
from app.services.leak_scanner import LeakScanner
from app.services.slm_sanitizer import CompactSLMSanitizer
from app.services.text_classifier import LegalTextClassifier

logger = get_structured_logger(__name__)


def _derive_fernet_key(session_id: str, secret: str) -> bytes:
    """Derive a deterministic 32-byte URL-safe base64 Fernet key from session + secret."""
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        f"vaultsim-harness:{session_id}".encode("utf-8"),
        100_000,
        dklen=32,
    )
    return base64.urlsafe_b64encode(dk)


class CourtroomLocalChatModel(BaseChatModel):
    """
    Grounded extractive LangChain `BaseChatModel` for zero-API courtroom and workspace reasoning.

    Parses actual tokenized evidence lines, parsed document classifications, shell/file telemetry,
    and adversarial arguments from the LangChain prompt messages rather than emitting static text.
    """

    role_name: str = Field(default="courtroom_agent")

    @property
    def _llm_type(self) -> str:
        return "vaultsim-courtroom-grounded-local"

    @staticmethod
    def _extract_evidence_lines(text: str, keywords: Tuple[str, ...], limit: int = 3) -> List[str]:
        skip_prefixes = (
            "you are the ",
            "never attempt ",
            "base every claim",
            "identify counter-arguments",
            "produce a balanced",
            "question:",
            "intake brief:",
            "intake:",
            "claimant:",
            "defense:",
            "prosecution argument:",
            "tokenized context:",
            "evidence:",
            "case files:",
            "primary classification:",
            "primary tokenized document:",
            "inspect tokenized document",
            "construct claimant",
            "construct defense",
            "synthesize claimant",
            "[intake analyst]",
            "[claimant counsel]",
            "[defense counsel]",
        )
        # Unwrap JSON snippets embedded inside `Evidence Matches: [...]` or raw JSON list lines
        expanded_lines: List[str] = []
        for raw_line in (text or "").splitlines():
            line = raw_line.strip()
            payload_str = None
            if line.startswith("Evidence Matches:"):
                payload_str = line.split("Evidence Matches:", 1)[1].strip()
            elif line.startswith("[{") and line.endswith("]"):
                payload_str = line
            if payload_str is not None:
                try:
                    items = json.loads(payload_str)
                    if isinstance(items, list):
                        for item in items:
                            snip = str(item.get("snippet", ""))
                            expanded_lines.extend(snip.splitlines())
                        continue
                except Exception:  # noqa: BLE001
                    pass
            expanded_lines.append(line)

        candidates: List[str] = []
        for raw_line in expanded_lines:
            line = raw_line.strip()
            low = line.lower()
            if len(line) < 12 or any(low.startswith(pref) for pref in skip_prefixes):
                continue
            if line.startswith("[") and line.endswith("]"):
                continue
            if any(kw in low for kw in keywords):
                candidates.append(line[:220])
        if not candidates:
            for raw_line in expanded_lines:
                line = raw_line.strip()
                low = line.lower()
                if len(line) >= 12 and "TOKEN_" in line and not any(low.startswith(pref) for pref in skip_prefixes):
                    candidates.append(line[:220])
        seen: set[str] = set()
        unique: List[str] = []
        for c in candidates:
            if c not in seen:
                seen.add(c)
                unique.append(c)
            if len(unique) >= limit:
                break
        return unique

    @staticmethod
    def _extract_classifications(text: str) -> List[str]:
        found = re.findall(
            r'"classification":\s*"([a-z_]+)"|"label":\s*"([a-z_]+)"|\b(?:as|in|on)\s+\[([a-z_]+)\]',
            text or "",
        )
        labels: List[str] = []
        for a, b, c in found:
            lbl = a or b or c
            if lbl and lbl not in labels:
                labels.append(lbl)
        return labels

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        human_text = "\n".join(str(m.content) for m in messages if m.type == "human") or "\n".join(
            str(m.content) for m in messages
        )
        tokens_cited = _extract_tokens_from_text(human_text)
        citation_str = ", ".join(tokens_cited[:6]) if tokens_cited else "none detected"
        classes = self._extract_classifications(human_text)
        class_str = ", ".join(classes) if classes else "general_legal"
        role = self.role_name.lower()

        if role in ("intake_analyst", "intake"):
            key_lines = self._extract_evidence_lines(
                human_text,
                ("case no", "docket", "motion", "agreement", "opinion", "subpoena", "deposition", "tokenized"),
            )
            evidence_preview = " | ".join(key_lines) if key_lines else "No structured headings extracted."
            content = (
                f"[Intake Analyst] Classified workspace records as [{class_str}] under zero-raw-PII "
                f"policy. Shielded tokens in scope ({len(tokens_cited)}): {citation_str}. "
                f"Extracted context: {evidence_preview}"
            )
        elif role == "prosecutor":
            claim_lines = self._extract_evidence_lines(
                human_text,
                ("breach", "damages", "seeks", "moves", "order", "indemnify", "failed", "custody", "subpoena", "affirmed", "reversed"),
            )
            claim_preview = " | ".join(claim_lines) if claim_lines else "See tokenized record."
            content = (
                f"[Claimant Counsel] Grounded in [{class_str}] record ({citation_str}), claimant points "
                f"to documented assertions: {claim_preview}"
            )
        elif role == "defense":
            def_lines = self._extract_evidence_lines(
                human_text,
                ("dismiss", "precedent", "governing law", "excludes", "remanded", "sanctions", "blocked", "limits", "scope", "notice"),
            )
            def_preview = " | ".join(def_lines) if def_lines else "Standard evidentiary burden and scope limits apply."
            content = (
                f"[Defense Counsel] Challenging claims on [{class_str}] ({citation_str}), respondent highlights "
                f"procedural/scope constraints: {def_preview}"
            )
        else:
            verdict_lines = self._extract_evidence_lines(
                human_text.replace("[Intake Analyst] ", "").replace("[Claimant Counsel] ", "").replace("[Defense Counsel] ", ""),
                ("affirmed", "reversed", "remanded", "motion", "agreement", "subpoena", "damages", "breach", "blocked"),
                limit=2,
            )
            summary_ref = " | ".join(verdict_lines) if verdict_lines else f"tokenized filings ({citation_str})"
            content = (
                f"[Presiding Judge] Determination on [{class_str}]: Evaluated claimant and defense filings "
                f"within the encrypted harness (shielded tokens: {citation_str}). Primary evidentiary basis: "
                f"{summary_ref}. Ruling: Claims and defenses remain bounded to verified tokenized evidence "
                f"with zero raw PII exposure."
            )

        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])


def _extract_tokens_from_text(text: str) -> List[str]:
    found = re.findall(r"\[?(TOKEN_[A-Z_]+_[a-f0-9]{6,10})\]?", text or "")
    seen: set[str] = set()
    ordered: List[str] = []
    for tok in found:
        if tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    return ordered


@dataclass
class EncryptedAgentHarness:
    """
    Encrypted virtual file & context harness for LangChain agents.

    Raw sensitive values are encrypted at rest inside an isolated Fernet envelope and are NEVER
    returned by any LangChain tool exposed to courtroom agents.
    """

    session_id: str
    policy: Any = field(default_factory=lambda: DEFAULT_PIPELINE_CONFIG.harness_policy)
    _ephemeral_secret: str = field(
        default_factory=lambda: settings.HARNESS_ENCRYPTION_SECRET or secrets.token_urlsafe(32)
    )
    _fernet: Fernet = field(init=False)
    _encrypted_vault: bytes = field(init=False)
    _tokenized_files: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    _forbidden_values: List[str] = field(default_factory=list)
    tool_audit_log: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        key = _derive_fernet_key(self.session_id, self._ephemeral_secret)
        self._fernet = Fernet(key)
        self._encrypted_vault = self._fernet.encrypt(b"{}")

    def ingest_document(
        self,
        *,
        filename: str,
        raw_text: Optional[str] = None,
        raw_bytes: Optional[bytes] = None,
        use_llm_sanitizer: bool = False,
    ) -> Dict[str, Any]:
        """Parse, classify, tokenize, and encrypt raw PII before storing in the agent workspace."""
        if raw_bytes is not None:
            parsed = DocumentParser.parse_bytes(raw_bytes, filename=filename)
        else:
            parsed = DocumentParser.parse_text(raw_text or "", filename=filename)

        sanitizer = CompactSLMSanitizer()
        sanitized = sanitizer.sanitize(
            parsed.raw_text,
            session_id=self.session_id,
            use_llm=use_llm_sanitizer,
        )
        classification = LegalTextClassifier.classify(
            parsed.raw_text,
            hinted_style=parsed.detected_style,
            entity_count=len(sanitized.tokens),
        )

        # Encrypt token map in isolated Fernet envelope
        current_map = self._decrypt_token_map()
        current_map.update(sanitized.tokens)
        self._encrypted_vault = self._fernet.encrypt(json.dumps(current_map).encode("utf-8"))
        for val in sanitized.tokens.values():
            if val not in self._forbidden_values:
                self._forbidden_values.append(val)

        file_id = f"doc_{len(self._tokenized_files) + 1}"

        def _mask_meta_str(val: Optional[str]) -> Optional[str]:
            if not val:
                return val
            out = str(val)
            for tok, raw_val in sorted(sanitized.tokens.items(), key=lambda kv: len(kv[1]), reverse=True):
                if raw_val:
                    out = out.replace(raw_val, f"[{tok}]")
            return out

        safe_metadata = {
            "title": _mask_meta_str(parsed.metadata.get("title")),
            "case_number": _mask_meta_str(parsed.metadata.get("case_number")),
            "section_count": parsed.metadata.get("section_count", len(parsed.sections)),
            "dates": [_mask_meta_str(d) for d in parsed.metadata.get("dates", [])],
        }
        record = {
            "file_id": file_id,
            "filename": filename,
            "source_format": parsed.source_format,
            "detected_style": parsed.detected_style,
            "classification": classification.to_dict(),
            "metadata": safe_metadata,
            "tokenized_text": sanitized.sanitized_text,
            "token_count": len(sanitized.tokens),
            "leak_scan": sanitized.leak_scan,
        }
        self._tokenized_files[file_id] = record
        return {
            "file_id": file_id,
            "filename": filename,
            "source_format": parsed.source_format,
            "detected_style": parsed.detected_style,
            "classification": classification.to_dict(),
            "token_count": len(sanitized.tokens),
            "leak_scan": sanitized.leak_scan,
        }

    def _decrypt_token_map(self) -> Dict[str, str]:
        decrypted = self._fernet.decrypt(self._encrypted_vault)
        data = json.loads(decrypted.decode("utf-8"))
        return data if isinstance(data, dict) else {}

    def get_token_map_for_client(self) -> Dict[str, str]:
        """Return token map only for authenticated client-side Vault storage (never exposed to agents)."""
        return self._decrypt_token_map()

    def verify_no_leak(self, text: str) -> Dict[str, Any]:
        """Run `LeakScanner` against all encrypted session values."""
        token_map = self._decrypt_token_map()
        return LeakScanner.scan(
            text,
            token_map=token_map,
            forbidden_values=self._forbidden_values,
        )

    def build_langchain_tools(self) -> Dict[str, StructuredTool]:
        """Create scoped LangChain `StructuredTool`s operating strictly on tokenized workspace files."""

        def list_case_files() -> str:
            """List all tokenized case documents in the encrypted harness."""
            self.tool_audit_log.append({"tool": "list_case_files", "arg": None})
            summaries = [
                {
                    "file_id": rec["file_id"],
                    "filename": rec["filename"],
                    "format": rec["source_format"],
                    "classification": rec["classification"]["label"],
                    "sensitivity_tier": rec["classification"]["sensitivity_tier"],
                    "token_count": rec["token_count"],
                }
                for rec in self._tokenized_files.values()
            ]
            return json.dumps(summaries)

        def read_tokenized_document(file_id: str) -> str:
            """Read a tokenized document by file_id after verifying zero raw PII leakage."""
            self.tool_audit_log.append({"tool": "read_tokenized_document", "arg": file_id})
            rec = self._tokenized_files.get(file_id)
            if not rec:
                return f"File '{file_id}' not found in encrypted workspace."
            content = rec["tokenized_text"]
            scan = self.verify_no_leak(content)
            if not scan["protected"]:
                return "BLOCKED_BY_HARNESS_POLICY: raw sensitive pattern detected."
            return content

        def search_tokenized_evidence(query: str) -> str:
            """Search tokenized case files for terms or token spans matching the query."""
            self.tool_audit_log.append({"tool": "search_tokenized_evidence", "arg": query})
            keywords = [
                w.strip(".,;:?!\"'()[]").lower()
                for w in (query or "").split()
                if len(w.strip(".,;:?!\"'()[]")) >= 3
            ]
            matches: List[Dict[str, Any]] = []
            for rec in self._tokenized_files.values():
                lines = rec["tokenized_text"].splitlines()
                hit_lines = [
                    line
                    for line in lines
                    if not keywords or any(kw in line.lower() for kw in keywords)
                ]
                snippet = "\n".join(hit_lines[:4]) if hit_lines else rec["tokenized_text"][:300]
                scan = self.verify_no_leak(snippet)
                if scan["protected"]:
                    matches.append(
                        {
                            "file_id": rec["file_id"],
                            "classification": rec["classification"]["label"],
                            "snippet": snippet[:450],
                        }
                    )
            return json.dumps(matches)

        def get_classification_summary(file_id: str) -> str:
            """Return parsed metadata and classification scores for a tokenized document."""
            self.tool_audit_log.append({"tool": "get_classification_summary", "arg": file_id})
            rec = self._tokenized_files.get(file_id)
            if not rec:
                return f"File '{file_id}' not found."
            return json.dumps(
                {
                    "file_id": rec["file_id"],
                    "filename": rec["filename"],
                    "detected_style": rec["detected_style"],
                    "classification": rec["classification"],
                    "metadata": rec["metadata"],
                }
            )

        return {
            "list_case_files": StructuredTool.from_function(
                func=list_case_files,
                name="list_case_files",
                description="List all tokenized case documents available in the encrypted workspace.",
            ),
            "read_tokenized_document": StructuredTool.from_function(
                func=read_tokenized_document,
                name="read_tokenized_document",
                description="Read the tokenized, PII-shielded text of a case document by file_id.",
            ),
            "search_tokenized_evidence": StructuredTool.from_function(
                func=search_tokenized_evidence,
                name="search_tokenized_evidence",
                description="Search tokenized evidence snippets across all encrypted workspace files.",
            ),
            "get_classification_summary": StructuredTool.from_function(
                func=get_classification_summary,
                name="get_classification_summary",
                description="Get document style, legal classification, and safe metadata for a file_id.",
            ),
        }


class CourtroomGraphState(TypedDict):
    """Typed state passed across the LangGraph multi-agent courtroom nodes."""

    question: str
    context_bundle: str
    evidence_search_json: str
    intake_summary: str
    prosecution_arg: str
    defense_arg: str
    verdict: str
    agent_trace: List[Dict[str, Any]]
    any_fallback: bool


class CourtroomMultiAgentSystem:
    """
    LangChain + LangGraph multi-agent courtroom & legal reasoning orchestrator.

    Coordinates Intake Analyst, Claimant Counsel, Defense Counsel, and Presiding Judge
    nodes inside a `StateGraph` backed by LCEL chains and `EncryptedAgentHarness` tools.
    """

    def __init__(self, *, use_live_llm: Optional[bool] = None) -> None:
        self.config = DEFAULT_PIPELINE_CONFIG
        self.use_live_llm = (
            bool(settings.GEMINI_API_KEY and settings.ENABLE_LLM_REASONING)
            if use_live_llm is None
            else bool(use_live_llm and settings.GEMINI_API_KEY)
        )

    def _build_chat_model(self, role: str) -> BaseChatModel:
        if self.use_live_llm and settings.GEMINI_API_KEY:
            try:
                from langchain_google_genai import ChatGoogleGenerativeAI

                model_spec = self.config.models["reasoning_llm"]
                return ChatGoogleGenerativeAI(
                    model=settings.GEMINI_MODEL or model_spec.name,
                    google_api_key=settings.GEMINI_API_KEY,
                    temperature=model_spec.temperature,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "live_langchain_llm_init_failed",
                    extra={"structured": {"role": role, "error": str(exc)}},
                )
        return CourtroomLocalChatModel(role_name=role)

    def _invoke_agent_chain(
        self,
        *,
        role: str,
        prompt_key: str,
        inputs: Dict[str, Any],
        harness: EncryptedAgentHarness,
    ) -> tuple[str, bool, float, Dict[str, Any]]:
        start = time.perf_counter()
        agent_spec = self.config.agents[role]
        prompt_spec = self.config.prompts[prompt_key]
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", agent_spec.system_prompt),
                ("human", prompt_spec.template),
            ]
        )

        def _run_primary() -> str:
            llm = self._build_chat_model(role)
            chain = prompt | llm | StrOutputParser()
            return str(chain.invoke(inputs))

        def _run_fallback(_exc: Exception) -> str:
            local_llm = CourtroomLocalChatModel(role_name=role)
            chain = prompt | local_llm | StrOutputParser()
            return str(chain.invoke(inputs))

        output, used_fallback, err = run_with_retry_and_fallback(
            _run_primary,
            _run_fallback,
            max_retries=self.config.models["reasoning_llm"].max_retries,
            base_delay_sec=0.05,
            logger=logger,
            stage=f"courtroom_{role}",
        )

        leak_check = harness.verify_no_leak(output)
        if not leak_check["protected"]:
            output = "[REDACTED_BY_HARNESS_POLICY: Potential sensitive value blocked]"

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        metrics_registry.record_stage(
            f"courtroom_{role}",
            latency_ms,
            error=err,
            used_fallback=used_fallback,
            leaks_detected=leak_check["leak_count"],
        )
        return output, used_fallback, latency_ms, leak_check

    def _compile_graph(self, harness: EncryptedAgentHarness) -> Any:
        """Build and compile the LangGraph `StateGraph` for courtroom multi-agent execution."""
        graph = StateGraph(CourtroomGraphState)

        def intake_node(state: CourtroomGraphState) -> Dict[str, Any]:
            out, fb, lat, leak = self._invoke_agent_chain(
                role="intake_analyst",
                prompt_key="courtroom_intake",
                inputs={"question": state["question"], "context": state["context_bundle"]},
                harness=harness,
            )
            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "intake_analyst",
                    "role": self.config.agents["intake_analyst"].role,
                    "version": self.config.agents["intake_analyst"].version,
                    "tools_used": ["list_case_files", "get_classification_summary", "read_tokenized_document"],
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {
                "intake_summary": out,
                "agent_trace": trace,
                "any_fallback": state["any_fallback"] or fb,
            }

        def prosecutor_node(state: CourtroomGraphState) -> Dict[str, Any]:
            out, fb, lat, leak = self._invoke_agent_chain(
                role="prosecutor",
                prompt_key="courtroom_prosecutor",
                inputs={
                    "question": state["question"],
                    "intake_summary": state["intake_summary"],
                    "context": state["evidence_search_json"],
                },
                harness=harness,
            )
            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "prosecutor",
                    "role": self.config.agents["prosecutor"].role,
                    "version": self.config.agents["prosecutor"].version,
                    "tools_used": ["search_tokenized_evidence"],
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {
                "prosecution_arg": out,
                "agent_trace": trace,
                "any_fallback": state["any_fallback"] or fb,
            }

        def defense_node(state: CourtroomGraphState) -> Dict[str, Any]:
            out, fb, lat, leak = self._invoke_agent_chain(
                role="defense",
                prompt_key="courtroom_defense",
                inputs={
                    "question": state["question"],
                    "prosecution_arg": state["prosecution_arg"],
                    "context": state["evidence_search_json"],
                },
                harness=harness,
            )
            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "defense",
                    "role": self.config.agents["defense"].role,
                    "version": self.config.agents["defense"].version,
                    "tools_used": ["search_tokenized_evidence"],
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {
                "defense_arg": out,
                "agent_trace": trace,
                "any_fallback": state["any_fallback"] or fb,
            }

        def judge_node(state: CourtroomGraphState) -> Dict[str, Any]:
            out, fb, lat, leak = self._invoke_agent_chain(
                role="judge",
                prompt_key="courtroom_judge",
                inputs={
                    "question": state["question"],
                    "intake_summary": state["intake_summary"],
                    "prosecution_arg": state["prosecution_arg"],
                    "defense_arg": state["defense_arg"],
                },
                harness=harness,
            )
            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "judge",
                    "role": self.config.agents["judge"].role,
                    "version": self.config.agents["judge"].version,
                    "tools_used": ["list_case_files", "get_classification_summary"],
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {
                "verdict": out,
                "agent_trace": trace,
                "any_fallback": state["any_fallback"] or fb,
            }

        graph.add_node("intake_analyst", intake_node)
        graph.add_node("prosecutor", prosecutor_node)
        graph.add_node("defense", defense_node)
        graph.add_node("judge", judge_node)

        graph.set_entry_point("intake_analyst")
        graph.add_edge("intake_analyst", "prosecutor")
        graph.add_edge("prosecutor", "defense")
        graph.add_edge("defense", "judge")
        graph.add_edge("judge", END)
        return graph.compile()

    def run_workflow(
        self,
        *,
        question: str,
        documents: List[Dict[str, Any]],
        session_id: str = "default",
    ) -> Dict[str, Any]:
        """
        Ingest documents into an `EncryptedAgentHarness` and execute the 4-agent LangChain +
        LangGraph courtroom pipeline over strictly tokenized content.
        """
        overall_start = time.perf_counter()
        harness = EncryptedAgentHarness(session_id=session_id)

        ingested_docs: List[Dict[str, Any]] = []
        for idx, doc in enumerate(documents):
            filename = str(doc.get("filename") or f"filing_{idx + 1}.txt")
            if doc.get("raw_bytes") is not None:
                info = harness.ingest_document(filename=filename, raw_bytes=doc["raw_bytes"])
            else:
                info = harness.ingest_document(filename=filename, raw_text=str(doc.get("text", "")))
            ingested_docs.append(info)

        question_sanitized = CompactSLMSanitizer().sanitize(question, session_id=session_id, use_llm=False)
        safe_question = question_sanitized.sanitized_text
        if question_sanitized.tokens:
            current_map = harness._decrypt_token_map()
            current_map.update(question_sanitized.tokens)
            harness._encrypted_vault = harness._fernet.encrypt(json.dumps(current_map).encode("utf-8"))
            harness._forbidden_values.extend(question_sanitized.tokens.values())

        tools = harness.build_langchain_tools()

        case_files_json = tools["list_case_files"].invoke({})
        first_file_id = ingested_docs[0]["file_id"] if ingested_docs else "doc_1"
        classification_json = tools["get_classification_summary"].invoke({"file_id": first_file_id})
        tokenized_doc_text = tools["read_tokenized_document"].invoke({"file_id": first_file_id})
        evidence_search_json = tools["search_tokenized_evidence"].invoke({"query": safe_question})

        context_bundle = (
            f"Case Files: {case_files_json}\n"
            f"Primary Classification: {classification_json}\n"
            f"Evidence Matches: {evidence_search_json}\n"
            f"Primary Tokenized Document:\n{tokenized_doc_text[:2500]}"
        )

        context_leak_check = harness.verify_no_leak(context_bundle)
        if not context_leak_check["protected"]:
            raise ValueError("Harness isolation violation: raw sensitive data detected in agent context")

        compiled = self._compile_graph(harness)
        final_state = compiled.invoke(
            {
                "question": safe_question,
                "context_bundle": context_bundle,
                "evidence_search_json": evidence_search_json,
                "intake_summary": "",
                "prosecution_arg": "",
                "defense_arg": "",
                "verdict": "",
                "agent_trace": [],
                "any_fallback": False,
            }
        )

        agent_trace = final_state["agent_trace"]
        verdict_out = final_state["verdict"]
        any_fallback = bool(final_state["any_fallback"])

        client_tokens = harness.get_token_map_for_client()
        all_leaks = sum(step["leak_check"]["leak_count"] for step in agent_trace)
        entities_shielded = len(client_tokens)
        total_checked = entities_shielded + all_leaks
        protection_rate = (
            round((entities_shielded / total_checked) * 100.0, 2)
            if total_checked > 0
            else (100.0 if all_leaks == 0 else 0.0)
        )

        total_latency_ms = round((time.perf_counter() - overall_start) * 1000.0, 3)
        metrics_registry.record_stage(
            "courtroom_pipeline",
            total_latency_ms,
            used_fallback=any_fallback,
            entities_shielded=entities_shielded,
            leaks_detected=all_leaks,
        )

        engine_label = (
            "langchain-courtroom-gemini"
            if (self.use_live_llm and not any_fallback)
            else "langchain-courtroom-local"
        )

        return {
            "session_id": session_id,
            "engine": engine_label,
            "pipeline_metadata": self.config.to_metadata(),
            "question_tokenized": safe_question,
            "documents": ingested_docs,
            "agent_trace": agent_trace,
            "verdict": verdict_out,
            "response": verdict_out,
            "sanitized_response": verdict_out,
            "tokens": client_tokens,
            "tool_audit_log": harness.tool_audit_log,
            "protection": {
                "protected": all_leaks == 0 and context_leak_check["protected"],
                "protection_rate_pct": protection_rate,
                "entities_shielded": entities_shielded,
                "leaks_detected": all_leaks,
                "encrypted_vault_active": True,
                "policy_version": self.config.harness_policy.version,
            },
            "latency_ms": total_latency_ms,
            "used_fallback": any_fallback,
        }
