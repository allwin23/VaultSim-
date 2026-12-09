"""Versioned configuration registry for prompts, models, LangChain agents, and harness policies."""

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class PromptSpec:
    """Versioned prompt specification."""

    name: str
    version: str
    template: str


@dataclass(frozen=True)
class ModelSpec:
    """Versioned model backend specification."""

    name: str
    version: str
    provider: str
    temperature: float = 0.1
    max_retries: int = 2
    timeout_seconds: float = 15.0


@dataclass(frozen=True)
class AgentSpec:
    """Versioned LangChain agent role specification."""

    role: str
    version: str
    allowed_tools: List[str]
    system_prompt: str


@dataclass(frozen=True)
class HarnessPolicy:
    """Versioned security policy for the encrypted computer & agentic harness."""

    policy_id: str
    version: str
    block_raw_pii_in_prompts: bool = True
    block_raw_pii_in_outputs: bool = True
    allow_raw_file_read: bool = False
    allow_raw_shell_output: bool = False
    token_prefix: str = "TOKEN"
    protected_entity_types: List[str] = field(
        default_factory=lambda: [
            "PERSON",
            "EMAIL",
            "PHONE",
            "SSN",
            "ADDRESS",
            "CREDIT_CARD",
            "MONEY",
            "SECRET",
            "CASE_PARTY_ID",
        ]
    )
    blocked_path_patterns: List[str] = field(
        default_factory=lambda: [
            ".env",
            ".pem",
            ".key",
            "id_rsa",
            "credentials",
            ".git/",
        ]
    )
    allowed_shell_commands: List[str] = field(
        default_factory=lambda: [
            "ls",
            "find",
            "wc",
            "head",
            "tail",
            "stat",
            "cat",
            "grep",
            "pwd",
            "uname",
            "df",
            "git",
        ]
    )


@dataclass(frozen=True)
class PipelineConfig:
    """Top-level immutable pipeline lifecycle configuration."""

    pipeline_version: str
    prompts: Dict[str, PromptSpec]
    models: Dict[str, ModelSpec]
    agents: Dict[str, AgentSpec]
    harness_policy: HarnessPolicy

    def to_metadata(self) -> Dict[str, object]:
        """Return safe non-secret version metadata for logs, API responses, and UI."""
        return {
            "pipeline_version": self.pipeline_version,
            "prompts": {k: v.version for k, v in self.prompts.items()},
            "models": {
                k: {"name": v.name, "version": v.version, "provider": v.provider}
                for k, v in self.models.items()
            },
            "agents": {k: v.version for k, v in self.agents.items()},
            "harness_policy": {
                "policy_id": self.harness_policy.policy_id,
                "version": self.harness_policy.version,
                "allow_raw_file_read": self.harness_policy.allow_raw_file_read,
                "allow_raw_shell_output": self.harness_policy.allow_raw_shell_output,
            },
        }


DEFAULT_PIPELINE_CONFIG = PipelineConfig(
    pipeline_version="2.1.0",
    prompts={
        "pii_extraction": PromptSpec(
            name="pii_extraction",
            version="2.1.0",
            template=(
                "Extract sensitive personal data from the text. Return ONLY valid JSON array of "
                'objects with keys "text", "type" (PERSON|EMAIL|PHONE|SSN|ADDRESS|CREDIT_CARD|MONEY), '
                'and "confidence" (0.0-1.0).\n\nText:\n{text}'
            ),
        ),
        "courtroom_intake": PromptSpec(
            name="courtroom_intake",
            version="2.0.0",
            template=(
                "You are the Courtroom Intake Analyst operating inside an encrypted tokenized harness. "
                "Never attempt to reconstruct raw PII. Summarize the tokenized filing structure, "
                "classification, and key issues for question: {question}\n\nEvidence:\n{context}"
            ),
        ),
        "courtroom_prosecutor": PromptSpec(
            name="courtroom_prosecutor",
            version="2.0.0",
            template=(
                "You are the Claimant/Prosecutor Counsel in a legal reasoning simulation. "
                "Base every claim strictly on tokenized evidence tokens. Question: {question}\n\n"
                "Intake Brief:\n{intake_summary}\n\nTokenized Context:\n{context}"
            ),
        ),
        "courtroom_defense": PromptSpec(
            name="courtroom_defense",
            version="2.0.0",
            template=(
                "You are the Defense/Respondent Counsel in a legal reasoning simulation. "
                "Identify counter-arguments, procedural gaps, and mitigating evidence using only "
                "tokenized evidence. Question: {question}\n\nProsecution Argument:\n{prosecution_arg}\n\n"
                "Tokenized Context:\n{context}"
            ),
        ),
        "courtroom_judge": PromptSpec(
            name="courtroom_judge",
            version="2.0.0",
            template=(
                "You are the Presiding Judge synthesizing the adversarial filings. "
                "Produce a balanced, concise determination grounded in tokenized citations.\n\n"
                "Question: {question}\nIntake:\n{intake_summary}\n"
                "Claimant:\n{prosecution_arg}\nDefense:\n{defense_arg}"
            ),
        ),
    },
    models={
        "compact_slm": ModelSpec(
            name="vaultsim-finetuned-pytorch-slm",
            version="2.0.0-finetuned",
            provider="local_pytorch",
            temperature=0.0,
            max_retries=1,
            timeout_seconds=5.0,
        ),
        "reasoning_llm": ModelSpec(
            name="vaultsim-local-langchain-reasoner",
            version="2.1.0",
            provider="local_langchain",
            temperature=0.0,
            max_retries=2,
            timeout_seconds=15.0,
        ),
    },
    agents={
        "intake_analyst": AgentSpec(
            role="Intake Analyst",
            version="2.0.0",
            allowed_tools=["list_case_files", "get_classification_summary", "read_tokenized_document"],
            system_prompt="Inspect tokenized document structure and legal classification without accessing raw PII.",
        ),
        "prosecutor": AgentSpec(
            role="Claimant Counsel",
            version="2.0.0",
            allowed_tools=["read_tokenized_document", "search_tokenized_evidence"],
            system_prompt="Construct claimant arguments strictly citing tokenized evidence spans.",
        ),
        "defense": AgentSpec(
            role="Defense Counsel",
            version="2.0.0",
            allowed_tools=["read_tokenized_document", "search_tokenized_evidence"],
            system_prompt="Construct defense rebuttals and compliance checks strictly citing tokenized evidence.",
        ),
        "judge": AgentSpec(
            role="Presiding Judge",
            version="2.0.0",
            allowed_tools=["list_case_files", "get_classification_summary"],
            system_prompt="Synthesize claimant and defense arguments into a structured legal determination.",
        ),
    },
    harness_policy=HarnessPolicy(
        policy_id="vaultsim-zero-raw-pii",
        version="2.0.0",
    ),
)
