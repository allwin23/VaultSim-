# VaultSim

A zero-API, privacy-first **encrypted computer-use & multi-agent courtroom platform** powered by a locally fine-tuned PyTorch CharCNN+BiGRU encryption/NER model, LangChain + LangGraph orchestration, and a client-side AES-256-GCM token vault.

## Architecture

- **Fine-Tuned Local SLM (`backend/app/services/finetuned_slm.py`):** 144,753-parameter PyTorch CharCNN + 2-layer BiGRU BIO tagger (`backend/app/models_weights/finetuned_pii_slm.pt`) trained in two stages (`training/finetune_slm.py`) across `PERSON`, `EMAIL`, `PHONE`, `SSN`, `ADDRESS`, `MONEY`, `SECRET`, and `CREDIT_CARD` entities with zero external API calls.
- **Encrypted Computer-Use Harness (`backend/app/services/computer_agent_harness.py`):** Sandboxed filesystem, grep, allowlisted OS command execution (`shell=False`, metacharacter rejection), and leak-checked artifact writing wrapped inside a PBKDF2-derived `Fernet` vault and `LeakScanner`.
- **LangChain + LangGraph Multi-Agent Courtroom (`backend/app/services/langchain_courtroom.py`):** 4-node `StateGraph` (`intake_analyst` -> `prosecutor` -> `defense` -> `judge`) operating strictly on tokenized evidence via scoped `StructuredTool`s.
- **Multi-Format Parsing & Classification (`document_parser.py`, `text_classifier.py`):** Supports PDF (`pymupdf`), JSON, Markdown, deposition transcripts, and plain text across 5 legal document classes (`court_motion`, `deposition_transcript`, `contract_nda`, `judicial_opinion`, `evidentiary_notice`).
- **Client-Side AES-256-GCM Vault (`frontend/src/utils/Vault.ts`):** Derives non-extractable keys via PBKDF2 (SHA-256, 100k iterations) and stores encrypted token mappings in IndexedDB.

## Quick Start

### Local Development & Tests
```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/pytest -v
.venv/bin/python evals/run_evals.py
```

### Frontend
```bash
npm --prefix frontend install
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

### Docker Compose
```bash
docker compose up -d --build
```

## API Endpoints

- `POST /api/auth/session` — Create session + cryptographic challenge
- `GET /api/auth/session/{session_id}` / `DELETE /api/auth/session/{session_id}` — Session status / termination
- `POST /api/sanitize/text` — Parse, classify, and locally tokenize text
- `POST /api/sanitize/pdf` — Parse, classify, tokenize, and physically redact PDF/text documents
- `POST /api/chat` / `POST /api/courtroom/analyze` — LangChain + LangGraph multi-agent courtroom reasoning
- `POST /api/computer/execute` — Encrypted computer-use LangGraph workflow over sandboxed workspace
- `GET /api/health` & `GET /api/metrics` — Service health, model/policy versions, and rolling `p50`/`p95` telemetry
