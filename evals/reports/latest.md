# VaultSim Evaluation Report

- **Generated (UTC):** 2026-12-09T15:22:46.733358+00:00
- **Execution Mode:** `zero_api_local_pytorch_langchain` (Zero External API)
- **Dataset:** `evals/datasets/legal_samples.jsonl` (15 multi-format legal samples)
- **Pipeline Version:** `2.1.0`

## Key Measured Metrics

| Metric | Measured Value |
|---|---|
| Fine-Tuned PyTorch SLM (Held-out 120 samples) | P=100.0% / R=100.0% / F1=100.0% (Base F1=32.74%, 96.1 ms p95) |
| Multi-Style Document Parsing Accuracy | 100.0% |
| Legal Text Classification Accuracy | 100.0% |
| Classification Macro Precision / Recall / F1 | 100.0% / 100.0% / 100.0% |
| Courtroom Harness Sensitive-Data Protection | 100.0% (34/34 shielded, 0 leaks) |
| Courtroom Harness Task Success Rate | 100.0% |
| Encrypted Computer-Use Harness Protection / Task Success | 100.0% / 100.0% (Attacks blocked: 4/4) |
| Computer-Use Agent Latency (p50 / p95) | 538.73 ms / 639.774 ms |
| Overall Pipeline Latency (p50 / p95) | 176.321 ms / 243.214 ms |

## Per-Class Classification Breakdown

| Legal Document Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| `court_motion` | 100.0% | 100.0% | 100.0% | 3 |
| `deposition_transcript` | 100.0% | 100.0% | 100.0% | 3 |
| `contract_nda` | 100.0% | 100.0% | 100.0% | 3 |
| `judicial_opinion` | 100.0% | 100.0% | 100.0% | 3 |
| `evidentiary_notice` | 100.0% | 100.0% | 100.0% | 3 |
