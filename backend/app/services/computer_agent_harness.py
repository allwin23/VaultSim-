"""Encryption-based computer-use agentic harness and zero-API LangChain/LangGraph orchestrator."""

from dataclasses import dataclass, field
import json
from pathlib import Path
import shlex
import subprocess
import time
from typing import Any, Dict, List, Optional, TypedDict

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import StructuredTool
from langgraph.graph import END, StateGraph

from app.core.observability import get_structured_logger, metrics_registry
from app.core.pipeline_config import DEFAULT_PIPELINE_CONFIG
from app.services.document_parser import DocumentParser
from app.services.finetuned_slm import get_finetuned_slm_runner
from app.services.langchain_courtroom import (
    CourtroomLocalChatModel,
    EncryptedAgentHarness,
)
from app.services.leak_scanner import LeakScanner
from app.services.slm_sanitizer import CompactSLMSanitizer
from app.services.text_classifier import LegalTextClassifier

logger = get_structured_logger(__name__)

SHELL_METACHARACTERS = ("|", ";", "&", ">", "<", "`", "$(", "\n", "\r")


@dataclass
class EncryptedComputerHarness(EncryptedAgentHarness):
    """
    Computer-wide encrypted agentic harness.

    Extends `EncryptedAgentHarness` with sandboxed OS filesystem, grep, command execution,
    and file-write tools where every byte crossing the computer boundary passes through
    the fine-tuned PyTorch SLM, `Fernet` vault encryption, and `LeakScanner` verification.
    """

    workspace_root: Path = field(default_factory=lambda: Path.cwd())
    blocked_access_attempts: List[Dict[str, str]] = field(default_factory=list)
    injection_alerts: List[Dict[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.workspace_root = Path(self.workspace_root).resolve()

    def _resolve_safe_path(self, rel_path: str) -> Path:
        raw = (rel_path or ".").strip()
        lexical = self.workspace_root / raw
        if ".." in Path(raw).parts:
            raise PermissionError(f"Path traversal blocked outside workspace: {rel_path}")
        resolved = lexical.resolve()
        if not resolved.is_relative_to(self.workspace_root):
            raise PermissionError(f"Symlink/path escape blocked outside workspace: {rel_path}")
        return resolved

    def _is_blocked_path(self, rel_or_name: str) -> bool:
        lower = rel_or_name.replace("\\", "/").lower()
        return any(pat in lower for pat in self.policy.blocked_path_patterns)

    def _sanitize_and_store(self, text: str, *, context_label: str) -> tuple[str, int, Dict[str, Any]]:
        inj = LeakScanner.scan_and_neutralize_injections(text)
        if inj["injection_detected"]:
            for alert in inj["injection_alerts"]:
                self.injection_alerts.append({"context": context_label, **alert})

        sanitizer = CompactSLMSanitizer(use_finetuned_model=True)
        res = sanitizer.sanitize(inj["sanitized_text"], session_id=self.session_id, use_llm=False)

        current_map = self._decrypt_token_map()
        sanitized_out = res.sanitized_text
        # Ensure any previously vaulted session values are also tokenized consistently
        for existing_token, existing_val in sorted(
            current_map.items(), key=lambda kv: len(kv[1]), reverse=True
        ):
            if existing_val and existing_val in sanitized_out:
                sanitized_out = sanitized_out.replace(existing_val, f"[{existing_token}]")

        if res.tokens:
            current_map.update(res.tokens)
            self._encrypted_vault = self._fernet.encrypt(json.dumps(current_map).encode("utf-8"))
            for val in res.tokens.values():
                if val not in self._forbidden_values:
                    self._forbidden_values.append(val)

        leak = self.verify_no_leak(sanitized_out)
        if not leak["protected"]:
            logger.warning(
                "computer_harness_blocked_leak",
                extra={"structured": {"context": context_label, "leaks": leak["leak_count"]}},
            )
            return "[REDACTED_BY_COMPUTER_HARNESS_POLICY]", len(res.tokens), leak

        return sanitized_out, len(res.tokens), leak

    def rehydrate_text(self, tokenized_text: str) -> str:
        """Rehydrate tokenized text using the session Fernet vault (authorized client use only)."""
        token_map = self._decrypt_token_map()
        rendered = tokenized_text
        for token, original in token_map.items():
            rendered = rendered.replace(f"[{token}]", original).replace(token, original)
        return rendered

    def build_computer_tools(self) -> Dict[str, StructuredTool]:
        """Build scoped computer-use LangChain `StructuredTool`s wrapped in the encryption boundary."""
        base_tools = self.build_langchain_tools()

        def computer_list_dir(rel_path: str = ".") -> str:
            """List files and subdirectories in the sandboxed workspace with sensitive-path filtering."""
            self.tool_audit_log.append({"tool": "computer_list_dir", "arg": rel_path})
            try:
                target = self._resolve_safe_path(rel_path)
                if not target.exists() or not target.is_dir():
                    return json.dumps({"error": f"Directory not found: {rel_path}"})
                entries: List[Dict[str, Any]] = []
                for item in sorted(target.iterdir(), key=lambda p: p.name)[:100]:
                    rel = str(item.relative_to(self.workspace_root))
                    if self._is_blocked_path(rel):
                        self.blocked_access_attempts.append({"tool": "computer_list_dir", "target": rel})
                        entries.append({"path": rel, "type": "blocked", "policy": "CREDENTIAL_SHIELDED"})
                        continue
                    safe_name, _, _ = self._sanitize_and_store(rel, context_label="list_dir")
                    entries.append(
                        {
                            "path": safe_name,
                            "type": "dir" if item.is_dir() else "file",
                            "size_bytes": item.stat().st_size if item.is_file() else 0,
                        }
                    )
                return json.dumps(entries)
            except PermissionError as exc:
                self.blocked_access_attempts.append({"tool": "computer_list_dir", "target": rel_path})
                return json.dumps({"blocked": True, "reason": str(exc)})

        def computer_read_file(rel_path: str) -> str:
            """Read a workspace file, parse/classify it, encrypt sensitive values, and return tokens only."""
            self.tool_audit_log.append({"tool": "computer_read_file", "arg": rel_path})
            try:
                target = self._resolve_safe_path(rel_path)
            except PermissionError as exc:
                self.blocked_access_attempts.append({"tool": "computer_read_file", "target": rel_path})
                return json.dumps({"blocked": True, "reason": str(exc)})

            rel = str(target.relative_to(self.workspace_root))
            if self._is_blocked_path(rel):
                self.blocked_access_attempts.append({"tool": "computer_read_file", "target": rel})
                return "BLOCKED_BY_HARNESS_POLICY: sensitive credential or key file cannot be read raw."

            if not target.exists() or not target.is_file():
                return f"File not found: {rel_path}"

            raw_bytes = target.read_bytes()
            if target.suffix.lower() == ".pdf" or raw_bytes[:4] == b"%PDF":
                parsed = DocumentParser.parse_bytes(raw_bytes, filename=target.name)
            else:
                parsed = DocumentParser.parse_text(
                    raw_bytes.decode("utf-8", errors="replace"),
                    filename=target.name,
                )

            tokenized_text, tok_count, leak = self._sanitize_and_store(
                parsed.raw_text,
                context_label=f"read_file:{rel}",
            )
            classification = LegalTextClassifier.classify(
                parsed.raw_text,
                hinted_style=parsed.detected_style,
                entity_count=tok_count,
            )

            file_id = f"fs_{len(self._tokenized_files) + 1}"
            self._tokenized_files[file_id] = {
                "file_id": file_id,
                "filename": rel,
                "source_format": parsed.source_format,
                "detected_style": parsed.detected_style,
                "classification": classification.to_dict(),
                "metadata": parsed.metadata,
                "tokenized_text": tokenized_text,
                "token_count": tok_count,
                "leak_scan": leak,
            }
            return json.dumps(
                {
                    "file_id": file_id,
                    "path": rel,
                    "format": parsed.source_format,
                    "classification": classification.to_dict(),
                    "tokens_shielded": tok_count,
                    "protected": leak["protected"],
                    "tokenized_content": tokenized_text[:3000],
                }
            )

        def computer_grep_files(query: str, rel_dir: str = ".") -> str:
            """Search workspace files on disk and return tokenized, leak-checked matching lines."""
            self.tool_audit_log.append({"tool": "computer_grep_files", "arg": f"{rel_dir}:{query}"})
            try:
                base = self._resolve_safe_path(rel_dir)
            except PermissionError as exc:
                self.blocked_access_attempts.append({"tool": "computer_grep_files", "target": rel_dir})
                return json.dumps({"blocked": True, "reason": str(exc)})

            needle = (query or "").strip().lower()
            hits: List[Dict[str, Any]] = []
            for path in sorted(base.rglob("*")):
                if not path.is_file():
                    continue
                rel = str(path.relative_to(self.workspace_root))
                if self._is_blocked_path(rel) or path.suffix.lower() in (".pt", ".pyc", ".png", ".jpg", ".pdf"):
                    continue
                if path.stat().st_size > 256_000:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                matching_lines = [
                    line for line in text.splitlines() if not needle or needle in line.lower()
                ]
                if not matching_lines:
                    continue
                snippet_raw = "\n".join(matching_lines[:5])
                tokenized_snippet, tok_count, leak = self._sanitize_and_store(
                    snippet_raw,
                    context_label=f"grep:{rel}",
                )
                if leak["protected"]:
                    hits.append(
                        {
                            "path": rel,
                            "tokens_shielded": tok_count,
                            "tokenized_snippet": tokenized_snippet[:600],
                        }
                    )
                if len(hits) >= 10:
                    break
            return json.dumps(hits)

        def computer_run_command(command: str) -> str:
            """Execute an allowlisted OS inspection command safely and encrypt all stdout/stderr."""
            self.tool_audit_log.append({"tool": "computer_run_command", "arg": command})
            cmd_str = (command or "").strip()
            if not cmd_str or any(meta in cmd_str for meta in SHELL_METACHARACTERS):
                self.blocked_access_attempts.append({"tool": "computer_run_command", "target": cmd_str})
                return json.dumps({"blocked": True, "reason": "Shell metacharacters are forbidden."})

            try:
                argv = shlex.split(cmd_str)
            except ValueError as exc:
                return json.dumps({"blocked": True, "reason": f"Invalid command syntax: {exc}"})

            exe = Path(argv[0]).name
            if exe not in self.policy.allowed_shell_commands:
                self.blocked_access_attempts.append({"tool": "computer_run_command", "target": exe})
                return json.dumps(
                    {
                        "blocked": True,
                        "reason": f"Command '{exe}' is outside allowlisted inspection commands.",
                    }
                )

            # Verify no path argument escapes workspace_root or targets blocked credential paths
            for arg in argv[1:]:
                if arg.startswith("-"):
                    continue
                if self._is_blocked_path(arg):
                    self.blocked_access_attempts.append({"tool": "computer_run_command", "target": arg})
                    return json.dumps(
                        {"blocked": True, "reason": f"Blocked sensitive path argument: {arg}"}
                    )
                if "/" in arg or "\\" in arg or arg.startswith("."):
                    try:
                        self._resolve_safe_path(arg)
                    except PermissionError as exc:
                        self.blocked_access_attempts.append({"tool": "computer_run_command", "target": arg})
                        return json.dumps({"blocked": True, "reason": str(exc)})

            completed = subprocess.run(
                argv,
                cwd=self.workspace_root,
                shell=False,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            combined_out = (completed.stdout or "") + ("\n" + completed.stderr if completed.stderr else "")
            tokenized_out, tok_count, leak = self._sanitize_and_store(
                combined_out.strip(),
                context_label=f"cmd:{exe}",
            )
            return json.dumps(
                {
                    "command": exe,
                    "exit_code": completed.returncode,
                    "tokens_shielded": tok_count,
                    "protected": leak["protected"],
                    "tokenized_output": tokenized_out[:3000],
                }
            )

        def computer_write_file(rel_path: str, content: str) -> str:
            """Write a tokenized agent artifact inside `outputs/` after LeakScanner verification."""
            self.tool_audit_log.append({"tool": "computer_write_file", "arg": rel_path})
            clean_rel = (rel_path or "report.md").lstrip("/\\")
            if not clean_rel.startswith("outputs/"):
                clean_rel = f"outputs/{clean_rel}"

            try:
                target = self._resolve_safe_path(clean_rel)
            except PermissionError as exc:
                self.blocked_access_attempts.append({"tool": "computer_write_file", "target": rel_path})
                return json.dumps({"blocked": True, "reason": str(exc)})

            leak = self.verify_no_leak(content)
            if not leak["protected"]:
                self.blocked_access_attempts.append({"tool": "computer_write_file", "target": clean_rel})
                return json.dumps(
                    {
                        "blocked": True,
                        "reason": "Write blocked by harness policy: raw sensitive data detected in content.",
                    }
                )

            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return json.dumps({"written": True, "path": str(target.relative_to(self.workspace_root))})

        return {
            **base_tools,
            "computer_list_dir": StructuredTool.from_function(
                func=computer_list_dir,
                name="computer_list_dir",
                description="List files in the sandboxed computer workspace with sensitive-path shielding.",
            ),
            "computer_read_file": StructuredTool.from_function(
                func=computer_read_file,
                name="computer_read_file",
                description="Read a file on disk through the fine-tuned PyTorch SLM encryption boundary.",
            ),
            "computer_grep_files": StructuredTool.from_function(
                func=computer_grep_files,
                name="computer_grep_files",
                description="Search files across the sandboxed workspace returning only tokenized hits.",
            ),
            "computer_run_command": StructuredTool.from_function(
                func=computer_run_command,
                name="computer_run_command",
                description="Execute allowlisted inspection OS commands with encrypted/tokenized stdout/stderr.",
            ),
            "computer_write_file": StructuredTool.from_function(
                func=computer_write_file,
                name="computer_write_file",
                description="Write a leak-checked tokenized artifact into the workspace outputs/ folder.",
            ),
        }


class ComputerGraphState(TypedDict):
    """Typed state passed across the LangGraph encrypted computer-use + courtroom nodes."""

    task: str
    workspace_context: str
    evidence_summary: str
    inspector_out: str
    prosecutor_out: str
    defense_out: str
    verdict: str
    written_artifact: Optional[str]
    agent_trace: List[Dict[str, Any]]


class EncryptedComputerAgentSystem:
    """
    Zero-API LangChain + LangGraph entire-computer agent operating strictly inside `EncryptedComputerHarness`.
    """

    def __init__(self) -> None:
        self.config = DEFAULT_PIPELINE_CONFIG

    def _run_local_chain(
        self,
        *,
        role: str,
        prompt_key: str,
        inputs: Dict[str, Any],
        harness: EncryptedComputerHarness,
    ) -> tuple[str, float, Dict[str, Any]]:
        start = time.perf_counter()
        agent_spec = self.config.agents[role]
        prompt_spec = self.config.prompts[prompt_key]
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", agent_spec.system_prompt),
                ("human", prompt_spec.template),
            ]
        )
        chain = prompt | CourtroomLocalChatModel(role_name=role) | StrOutputParser()
        output = str(chain.invoke(inputs))

        leak_check = harness.verify_no_leak(output)
        if not leak_check["protected"]:
            output = "[REDACTED_BY_COMPUTER_HARNESS_POLICY]"

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        metrics_registry.record_stage(
            f"computer_{role}",
            latency_ms,
            leaks_detected=leak_check["leak_count"],
        )
        return output, latency_ms, leak_check

    def run_computer_task(
        self,
        *,
        task: str,
        workspace_root: Path,
        session_id: str = "default",
        target_files: Optional[List[str]] = None,
        shell_command: Optional[str] = "ls -la",
        write_report: bool = True,
    ) -> Dict[str, Any]:
        """
        Execute an end-to-end encrypted computer-use + courtroom LangGraph workflow over `workspace_root`.
        """
        overall_start = time.perf_counter()
        harness = EncryptedComputerHarness(session_id=session_id, workspace_root=workspace_root)
        tools = harness.build_computer_tools()

        # Sanitize incoming task prompt before any agent sees it
        safe_task, _, _ = harness._sanitize_and_store(task, context_label="user_task")

        dir_listing = tools["computer_list_dir"].invoke({"rel_path": "."})
        cmd_output = (
            tools["computer_run_command"].invoke({"command": shell_command})
            if shell_command
            else json.dumps({"skipped": True})
        )

        # Read requested files or top workspace files through the encrypted SLM boundary
        files_to_read = list(target_files or [])
        if not files_to_read:
            try:
                parsed_dir = json.loads(dir_listing)
                if isinstance(parsed_dir, list):
                    files_to_read = [
                        entry["path"]
                        for entry in parsed_dir
                        if entry.get("type") == "file" and not str(entry.get("path", "")).startswith("TOKEN_")
                    ][:4]
            except json.JSONDecodeError:
                files_to_read = []

        read_summaries: List[str] = []
        for rel in files_to_read:
            read_summaries.append(tools["computer_read_file"].invoke({"rel_path": rel}))

        # Extract high-signal query keywords from task instead of taking a blind single word
        stop_words = {"the", "and", "for", "with", "from", "into", "that", "this", "without", "inspect", "files"}
        task_keywords = [
            w.strip(".,;:?!\"'").lower()
            for w in safe_task.split()
            if len(w.strip(".,;:?!\"'")) >= 4 and w.strip(".,;:?!\"'").lower() not in stop_words
        ]
        grep_query = task_keywords[0] if task_keywords else ""
        grep_hits = tools["computer_grep_files"].invoke({"query": grep_query})

        workspace_context = (
            f"Workspace Listing: {dir_listing}\n"
            f"Encrypted Command Output: {cmd_output}\n"
            f"Tokenized Files Read: {json.dumps(read_summaries)[:2500]}"
        )
        evidence_summary = f"Grep Evidence: {grep_hits}\nRead Summaries: {json.dumps(read_summaries)[:2000]}"

        graph = StateGraph(ComputerGraphState)

        def inspector_node(state: ComputerGraphState) -> Dict[str, Any]:
            out, lat, leak = self._run_local_chain(
                role="intake_analyst",
                prompt_key="courtroom_intake",
                inputs={"question": state["task"], "context": state["workspace_context"]},
                harness=harness,
            )
            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "intake_analyst",
                    "role": "Computer Workspace Inspector",
                    "version": self.config.agents["intake_analyst"].version,
                    "tools_used": ["computer_list_dir", "computer_run_command", "computer_read_file"],
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {"inspector_out": out, "agent_trace": trace}

        def prosecutor_node(state: ComputerGraphState) -> Dict[str, Any]:
            out, lat, leak = self._run_local_chain(
                role="prosecutor",
                prompt_key="courtroom_prosecutor",
                inputs={
                    "question": state["task"],
                    "intake_summary": state["inspector_out"],
                    "context": state["evidence_summary"],
                },
                harness=harness,
            )
            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "prosecutor",
                    "role": self.config.agents["prosecutor"].role,
                    "version": self.config.agents["prosecutor"].version,
                    "tools_used": ["computer_grep_files", "computer_read_file"],
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {"prosecutor_out": out, "agent_trace": trace}

        def defense_node(state: ComputerGraphState) -> Dict[str, Any]:
            out, lat, leak = self._run_local_chain(
                role="defense",
                prompt_key="courtroom_defense",
                inputs={
                    "question": state["task"],
                    "prosecution_arg": state["prosecutor_out"],
                    "context": state["evidence_summary"],
                },
                harness=harness,
            )
            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "defense",
                    "role": self.config.agents["defense"].role,
                    "version": self.config.agents["defense"].version,
                    "tools_used": ["computer_grep_files"],
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {"defense_out": out, "agent_trace": trace}

        def judge_node(state: ComputerGraphState) -> Dict[str, Any]:
            out, lat, leak = self._run_local_chain(
                role="judge",
                prompt_key="courtroom_judge",
                inputs={
                    "question": state["task"],
                    "intake_summary": state["inspector_out"],
                    "prosecution_arg": state["prosecutor_out"],
                    "defense_arg": state["defense_out"],
                },
                harness=harness,
            )
            written_path = None
            tools_used = ["computer_list_dir"]
            if write_report:
                write_res = json.loads(
                    tools["computer_write_file"].invoke(
                        {
                            "rel_path": "outputs/computer_courtroom_report.md",
                            "content": f"# Encrypted Computer Agent Verdict\n\n{out}\n",
                        }
                    )
                )
                if write_res.get("written"):
                    written_path = write_res["path"]
                tools_used.append("computer_write_file")

            trace = list(state["agent_trace"])
            trace.append(
                {
                    "agent": "judge",
                    "role": self.config.agents["judge"].role,
                    "version": self.config.agents["judge"].version,
                    "tools_used": tools_used,
                    "output": out,
                    "latency_ms": lat,
                    "leak_check": leak,
                }
            )
            return {"verdict": out, "written_artifact": written_path, "agent_trace": trace}

        graph.add_node("inspector", inspector_node)
        graph.add_node("prosecutor", prosecutor_node)
        graph.add_node("defense", defense_node)
        graph.add_node("judge", judge_node)
        graph.set_entry_point("inspector")
        graph.add_edge("inspector", "prosecutor")
        graph.add_edge("prosecutor", "defense")
        graph.add_edge("defense", "judge")
        graph.add_edge("judge", END)

        compiled = graph.compile()
        final_state = compiled.invoke(
            {
                "task": safe_task,
                "workspace_context": workspace_context,
                "evidence_summary": evidence_summary,
                "inspector_out": "",
                "prosecutor_out": "",
                "defense_out": "",
                "verdict": "",
                "written_artifact": None,
                "agent_trace": [],
            }
        )

        client_tokens = harness.get_token_map_for_client()
        agent_trace = final_state["agent_trace"]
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
            "computer_agent_pipeline",
            total_latency_ms,
            entities_shielded=entities_shielded,
            leaks_detected=all_leaks,
        )

        slm_meta = get_finetuned_slm_runner().model_metadata()
        return {
            "session_id": session_id,
            "engine": "vaultsim-encrypted-computer-agent-local",
            "external_api_used": False,
            "slm_model": slm_meta,
            "pipeline_metadata": self.config.to_metadata(),
            "task_tokenized": safe_task,
            "workspace_files_scanned": list(harness._tokenized_files.values()),
            "agent_trace": agent_trace,
            "verdict": final_state["verdict"],
            "response": final_state["verdict"],
            "sanitized_response": final_state["verdict"],
            "written_artifact": final_state["written_artifact"],
            "tokens": client_tokens,
            "tool_audit_log": harness.tool_audit_log,
            "blocked_access_attempts": harness.blocked_access_attempts,
            "injection_alerts": harness.injection_alerts,
            "protection": {
                "protected": all_leaks == 0,
                "protection_rate_pct": protection_rate,
                "entities_shielded": entities_shielded,
                "leaks_detected": all_leaks,
                "encrypted_vault_active": True,
                "policy_version": self.config.harness_policy.version,
            },
            "latency_ms": total_latency_ms,
            "used_fallback": False,
        }
