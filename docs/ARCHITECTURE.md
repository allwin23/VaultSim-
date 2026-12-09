# VaultSim Architecture & Security Boundaries

## Threat Model & Split-Trust Privacy Proxy
VaultSim treats all LLM/agent reasoning loops, LangChain tool traces, server logs, and backend persistence (`sanitized_outputs`, `audit_logs`) as **untrusted for raw PII/secrets**. Sensitive entities are detected at ingestion, encrypted inside a session-scoped `Fernet` envelope (PBKDF2-HMAC-SHA256, 100k iterations), and replaced with deterministic `TOKEN_<TYPE>_<HASH>` placeholders before any LangChain agent, SQLAlchemy record, or log line sees the text. Only the authenticated client browser rehydrates tokens locally via its WebCrypto AES-256-GCM IndexedDB vault (`frontend/src/utils/Vault.ts`).

## Defense-in-Depth Layers

1. **Fine-Tuned PyTorch SLM (`backend/app/services/finetuned_slm.py`):**
   - CharCNN + 12-dim orthographic shape features + 2-layer BiGRU BIO tagger (`17` tags across `PERSON`, `EMAIL`, `PHONE`, `SSN`, `ADDRESS`, `MONEY`, `SECRET`, `CREDIT_CARD`).
   - Trained in two stages (`training/finetune_slm.py`) on entity-disjoint splits (base pretraining $\rightarrow$ legal + computer-workspace fine-tuning) so unseen names, emails, and keys generalize without memorizing training strings.
   - Paired with deterministic structural guards (`slm_sanitizer.py`) and post-redaction `LeakScanner` verification (`leak_scanner.py`) to maintain zero raw exposure even on rare edge formats.

2. **Encrypted Computer-Use Harness (`backend/app/services/computer_agent_harness.py`):**
   - **Path & Symlink Jailing:** Enforces both lexical `..` rejection and `Path.resolve().is_relative_to(workspace_root)` checks to block symlink escapes.
   - **Credential Shield:** Blocks raw reads of `.env`, `*.pem`, `*.key`, `id_rsa`, `credentials`, and `.git/`.
   - **Allowlisted Command Sandbox:** Parses commands via `shlex.split` with `shell=False`, rejects metacharacters (`|`, `;`, `&`, `>`, `<`, `` ` ``, `$()`), restricts executables to inspection commands (`ls`, `find`, `wc`, `head`, `tail`, `stat`, `cat`, `grep`, `pwd`, `uname`, `df`, `git`), and encrypts `stdout`/`stderr` before agents inspect it.
   - **Indirect Prompt-Injection Quarantine:** `LeakScanner.scan_and_neutralize_injections` detects and quarantines exfiltration/override directives inside workspace files before they enter agent context.
   - **Leak-Checked Writes:** `computer_write_file` restricts writes to `outputs/` and blocks raw PII/secrets.

3. **LangChain + LangGraph Courtroom & Computer Agents (`langchain_courtroom.py`):**
   - 4-node `StateGraph` (`intake_analyst` $\rightarrow$ `prosecutor` $\rightarrow$ `defense` $\rightarrow$ `judge`) invoking scoped `StructuredTool`s over the encrypted workspace and running `CourtroomLocalChatModel` (grounded extractive synthesis over tokenized evidence, zero external API required).
