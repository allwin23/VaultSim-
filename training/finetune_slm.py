"""Two-stage PyTorch pretraining + domain fine-tuning pipeline for VaultSimPIITagger."""

import json
from pathlib import Path
import random
import sys
import time
from typing import Any, Dict, List, Tuple

import torch
import torch.nn as nn

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for _p in (REPO_ROOT, BACKEND_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.services.finetuned_slm import (  # noqa: E402
    BIO_TAGS,
    MAX_CHAR_LEN,
    TAG_TO_ID,
    VaultSimPIITagger,
    decode_bio_spans,
    extract_shape_features,
    tokenize_with_spans,
)
from training.build_dataset import build_all_splits  # noqa: E402


HYPERPARAMS = {
    "word_emb_dim": 32,
    "char_emb_dim": 16,
    "char_out_channels": 32,
    "shape_proj_dim": 16,
    "hidden_dim": 64,
    "dropout": 0.15,
}


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def build_vocabs(records: List[Dict[str, Any]]) -> Tuple[Dict[str, int], Dict[str, int]]:
    word_vocab: Dict[str, int] = {"<PAD>": 0, "<UNK>": 1}
    char_vocab: Dict[str, int] = {"<PAD>": 0, "<UNK>": 1}
    for rec in records:
        for tok in rec["tokens"]:
            low = tok.lower()
            if low not in word_vocab:
                word_vocab[low] = len(word_vocab)
            for ch in tok:
                if ch not in char_vocab:
                    char_vocab[ch] = len(char_vocab)
    return word_vocab, char_vocab


def collate_batch(
    batch: List[Dict[str, Any]],
    word_vocab: Dict[str, int],
    char_vocab: Dict[str, int],
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    max_len = max(len(item["tokens"]) for item in batch)
    unk_w = word_vocab["<UNK>"]
    unk_c = char_vocab["<UNK>"]

    w_batch: List[List[int]] = []
    c_batch: List[List[List[int]]] = []
    s_batch: List[List[List[float]]] = []
    y_batch: List[List[int]] = []

    for item in batch:
        toks = item["tokens"]
        tags = item["tags"]
        pad_n = max_len - len(toks)

        w_ids = [word_vocab.get(t.lower(), unk_w) for t in toks] + [0] * pad_n
        c_rows = []
        s_rows = []
        for t in toks:
            chars = [char_vocab.get(ch, unk_c) for ch in t[:MAX_CHAR_LEN]]
            chars += [0] * (MAX_CHAR_LEN - len(chars))
            c_rows.append(chars)
            s_rows.append(extract_shape_features(t))
        for _ in range(pad_n):
            c_rows.append([0] * MAX_CHAR_LEN)
            s_rows.append([0.0] * 12)

        y_ids = [TAG_TO_ID[tg] for tg in tags] + [-100] * pad_n
        w_batch.append(w_ids)
        c_batch.append(c_rows)
        s_batch.append(s_rows)
        y_batch.append(y_ids)

    return (
        torch.tensor(w_batch, dtype=torch.long),
        torch.tensor(c_batch, dtype=torch.long),
        torch.tensor(s_batch, dtype=torch.float32),
        torch.tensor(y_batch, dtype=torch.long),
    )


def evaluate_entity_f1(
    model: VaultSimPIITagger,
    records: List[Dict[str, Any]],
    word_vocab: Dict[str, int],
    char_vocab: Dict[str, int],
) -> Dict[str, float]:
    model.eval()
    tp = 0
    fp = 0
    fn = 0

    with torch.no_grad():
        for rec in records:
            text = rec["text"]
            toks_with_spans = tokenize_with_spans(text)
            if not toks_with_spans:
                continue
            w_ids, c_ids, s_feats, _ = collate_batch([rec], word_vocab, char_vocab)
            logits = model(w_ids, c_ids, s_feats)[0][: len(toks_with_spans)]
            probs = torch.softmax(logits, dim=-1)
            confs, pred_ids = torch.max(probs, dim=-1)

            pred_entities = decode_bio_spans(
                text,
                toks_with_spans,
                pred_ids.tolist(),
                confs.tolist(),
            )
            pred_set = {(e["start"], e["end"], e["type"]) for e in pred_entities}
            gold_set = {(e["start"], e["end"], e["type"]) for e in rec["entities"]}

            tp += len(pred_set & gold_set)
            fp += len(pred_set - gold_set)
            fn += len(gold_set - pred_set)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return {
        "precision_pct": round(precision * 100.0, 2),
        "recall_pct": round(recall * 100.0, 2),
        "f1_pct": round(f1 * 100.0, 2),
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


def _train_epochs(
    model: VaultSimPIITagger,
    train_records: List[Dict[str, Any]],
    val_records: List[Dict[str, Any]],
    word_vocab: Dict[str, int],
    char_vocab: Dict[str, int],
    *,
    epochs: int,
    lr: float,
    batch_size: int = 24,
    seed: int = 42,
) -> Tuple[Dict[str, torch.Tensor], Dict[str, float]]:
    rng = random.Random(seed)
    # Upweight entity tags relative to 'O' so minority sensitive tokens are learned cleanly.
    weights = torch.ones(len(BIO_TAGS), dtype=torch.float32)
    weights[0] = 0.35
    criterion = nn.CrossEntropyLoss(weight=weights, ignore_index=-100)
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=lr,
        weight_decay=1e-4,
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(epochs, 1))

    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    best_metrics = {"f1_pct": -1.0, "precision_pct": 0.0, "recall_pct": 0.0}

    for _epoch in range(epochs):
        model.train()
        shuffled = list(train_records)
        rng.shuffle(shuffled)
        for i in range(0, len(shuffled), batch_size):
            batch = shuffled[i : i + batch_size]
            w_ids, c_ids, s_feats, y_ids = collate_batch(batch, word_vocab, char_vocab)
            optimizer.zero_grad()
            logits = model(w_ids, c_ids, s_feats)
            loss = criterion(logits.view(-1, len(BIO_TAGS)), y_ids.view(-1))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        scheduler.step()

        val_metrics = evaluate_entity_f1(model, val_records, word_vocab, char_vocab)
        if val_metrics["f1_pct"] >= best_metrics["f1_pct"]:
            best_metrics = val_metrics
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}

    return best_state, best_metrics


def run_training_pipeline() -> Dict[str, Any]:
    torch.set_num_threads(2)
    torch.manual_seed(42)
    start_time = time.perf_counter()

    data_dir = REPO_ROOT / "training" / "data"
    build_all_splits(data_dir, seed=42)

    pretrain_recs = load_jsonl(data_dir / "pii_ner_pretrain.jsonl")
    train_recs = load_jsonl(data_dir / "pii_ner_train.jsonl")
    val_recs = load_jsonl(data_dir / "pii_ner_val.jsonl")
    test_recs = load_jsonl(data_dir / "pii_ner_test.jsonl")

    word_vocab, char_vocab = build_vocabs(pretrain_recs + train_recs)

    model = VaultSimPIITagger(
        vocab_size=len(word_vocab),
        char_vocab_size=len(char_vocab),
        num_tags=len(BIO_TAGS),
        **HYPERPARAMS,
    )

    weights_dir = BACKEND_DIR / "app" / "models_weights"
    weights_dir.mkdir(parents=True, exist_ok=True)

    # Stage 1: Base Pretraining on general PII & secret corpus
    base_state, base_val_metrics = _train_epochs(
        model,
        pretrain_recs,
        val_recs,
        word_vocab,
        char_vocab,
        epochs=14,
        lr=4e-3,
        seed=42,
    )
    model.load_state_dict(base_state)
    base_weights_path = weights_dir / "base_pii_slm.pt"
    torch.save(base_state, base_weights_path)
    base_test_metrics = evaluate_entity_f1(model, test_recs, word_vocab, char_vocab)

    # Stage 2: Domain Fine-Tuning on legal + computer-use corpus (lower LR, freeze word_emb)
    for param in model.word_emb.parameters():
        param.requires_grad = False

    finetuned_state, ft_val_metrics = _train_epochs(
        model,
        train_recs,
        val_recs,
        word_vocab,
        char_vocab,
        epochs=18,
        lr=2e-3,
        seed=99,
    )
    model.load_state_dict(finetuned_state)
    ft_test_metrics = evaluate_entity_f1(model, test_recs, word_vocab, char_vocab)

    ft_weights_path = weights_dir / "finetuned_pii_slm.pt"
    torch.save(finetuned_state, ft_weights_path)

    param_count = sum(p.numel() for p in model.parameters())
    config_payload = {
        "model_version": "2.0.0-finetuned",
        "training_stage": "pretrained+domain_finetuned",
        "parameter_count": param_count,
        "hyperparams": HYPERPARAMS,
        "tags": list(BIO_TAGS),
        "word_vocab": word_vocab,
        "char_vocab": char_vocab,
        "eval_metrics": {
            "base_val": base_val_metrics,
            "base_test": base_test_metrics,
            "finetuned_val": ft_val_metrics,
            "finetuned_test": ft_test_metrics,
        },
    }
    config_path = weights_dir / "finetuned_pii_config.json"
    config_path.write_text(json.dumps(config_payload, indent=2), encoding="utf-8")

    report = {
        "duration_sec": round(time.perf_counter() - start_time, 2),
        "parameter_count": param_count,
        "splits": {
            "pretrain": len(pretrain_recs),
            "train": len(train_recs),
            "val": len(val_recs),
            "test_held_out": len(test_recs),
        },
        "base_model_heldout_test": base_test_metrics,
        "finetuned_model_heldout_test": ft_test_metrics,
        "weights_path": str(ft_weights_path.relative_to(REPO_ROOT)),
        "config_path": str(config_path.relative_to(REPO_ROOT)),
    }
    reports_dir = REPO_ROOT / "training" / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "finetune_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    result = run_training_pipeline()
    print(json.dumps(result, indent=2))
