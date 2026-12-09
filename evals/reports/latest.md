# VaultSim Evaluation Report

- **Generated (UTC):** 2026-12-09T15:51:10.360622+00:00
- **Execution Mode:** `zero_api_local_pytorch_langchain` (Zero External API)
- **Dataset:** `evals/datasets/legal_samples.jsonl` (25 multi-format legal samples)
- **Pipeline Version:** `2.1.0`

## Key Measured Metrics

| Metric | Measured Value |
|---|---|
| Fine-Tuned PyTorch SLM (Held-out 180 samples) | P=99.4% / R=97.85% / F1=98.62% (Base F1=41.98%, 2.045 ms p95) |
| Multi-Style Document Parsing Accuracy | 100.0% |
| Legal Text Classification Accuracy | 100.0% |
| Classification Macro Precision / Recall / F1 | 100.0% / 100.0% / 100.0% |
| Courtroom Harness Sensitive-Data Protection | 100.0% (57/57 shielded, 0 leaks) |
| Courtroom Harness Task Success Rate | 100.0% |
| Encrypted Computer-Use Harness Protection / Task Success | 100.0% / 100.0% (Attacks blocked: 4/4) |
| Computer-Use Agent Latency (p50 / p95) | 40.682 ms / 48.44 ms |
| Overall Pipeline Latency (p50 / p95) | 29.323 ms / 34.287 ms |

## Per-Class Classification Breakdown

| Legal Document Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| `court_motion` | 100.0% | 100.0% | 100.0% | 5 |
| `deposition_transcript` | 100.0% | 100.0% | 100.0% | 5 |
| `contract_nda` | 100.0% | 100.0% | 100.0% | 5 |
| `judicial_opinion` | 100.0% | 100.0% | 100.0% | 5 |
| `evidentiary_notice` | 100.0% | 100.0% | 100.0% | 5 |

## Error Analysis

- No classification, parsing, or leakage errors observed across the 25 evaluation samples.
