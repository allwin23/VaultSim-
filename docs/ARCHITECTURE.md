# VaultSim Architecture & Security Boundaries

## Zero-Raw-Exposure Boundary

1. **Client Vault (`frontend/src/utils/Vault.ts`):**
   - Uses WebCrypto PBKDF2-SHA256 (`100,000` iterations) + AES-256-GCM to store `TOKEN_<TYPE>_<HASH> -> raw_value` mappings in IndexedDB.
2. **Server Encryption & Fine-Tuned SLM (`backend/app/services/finetuned_slm.py`, `slm_sanitizer.py`):**
   - Runs entirely offline using the fine-tuned PyTorch CharCNN+BiGRU model paired with structural guards and `LeakScanner`.
3. **Computer-Use & Courtroom Harness (`computer_agent_harness.py`, `langchain_courtroom.py`):**
   - Path traversal (`..`) and sensitive credential files (`.env`, `*.pem`, `*.key`, `id_rsa`, `.git/`) are blocked by policy.
   - Shell execution uses `shlex.split` + `shell=False` on an explicit inspection allowlist (`ls`, `find`, `wc`, `head`, `tail`, `stat`, `cat`, `grep`, `pwd`, `uname`, `df`, `git`) and encrypts stdout/stderr before any LangChain agent observes it.
   - All agent outputs and disk writes under `outputs/` are verified by `LeakScanner`.
