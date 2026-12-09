"""Fine-tuned PyTorch compact BiGRU+CharCNN sequence-labeling model for local PII & secret encryption."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

import torch
import torch.nn as nn

BIO_TAGS: Tuple[str, ...] = (
    "O",
    "B-PERSON",
    "I-PERSON",
    "B-EMAIL",
    "I-EMAIL",
    "B-PHONE",
    "I-PHONE",
    "B-SSN",
    "I-SSN",
    "B-ADDRESS",
    "I-ADDRESS",
    "B-MONEY",
    "I-MONEY",
    "B-SECRET",
    "I-SECRET",
    "B-CREDIT_CARD",
    "I-CREDIT_CARD",
)
TAG_TO_ID: Dict[str, int] = {tag: idx for idx, tag in enumerate(BIO_TAGS)}
ID_TO_TAG: Dict[int, str] = {idx: tag for idx, tag in enumerate(BIO_TAGS)}

MAX_CHAR_LEN = 24
SHAPE_DIM = 12

TOKEN_PATTERN = re.compile(
    r"-----BEGIN [A-Z ]+-----|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"\$\d[\d,]*(?:\.\d{2})?|"
    r"\d{3}-\d{2}-\d{4}|"
    r"(?:\d{4}-){3}\d{4}|"
    r"\(\d{3}\)\s*\d{3}-\d{4}|"
    r"\d{3}-\d{3}-\d{4}|"
    r"[A-Za-z0-9_/-]+|"
    r"[^\s]"
)

DEFAULT_WEIGHTS_DIR = Path(__file__).resolve().parents[1] / "models_weights"
DEFAULT_WEIGHTS_PATH = DEFAULT_WEIGHTS_DIR / "finetuned_pii_slm.pt"
DEFAULT_CONFIG_PATH = DEFAULT_WEIGHTS_DIR / "finetuned_pii_config.json"


def tokenize_with_spans(text: str) -> List[Tuple[str, int, int]]:
    """Tokenize text into atomic tokens with exact character `(start, end)` offsets."""
    return [(m.group(0), m.start(), m.end()) for m in TOKEN_PATTERN.finditer(text or "")]


def extract_shape_features(token: str) -> List[float]:
    """Compute a 12-dim orthographic feature vector that generalizes to unseen tokens."""
    length = len(token) or 1
    digits = sum(c.isdigit() for c in token)
    uppers = sum(c.isupper() for c in token)
    lowers = sum(c.islower() for c in token)
    return [
        1.0 if (token[:1].isupper() and token[1:].islower() and len(token) > 1) else 0.0,
        1.0 if token.isupper() and any(c.isalpha() for c in token) else 0.0,
        1.0 if token.islower() and any(c.isalpha() for c in token) else 0.0,
        1.0 if digits > 0 else 0.0,
        1.0 if digits == length else 0.0,
        1.0 if "@" in token else 0.0,
        1.0 if "-" in token else 0.0,
        1.0 if "$" in token else 0.0,
        1.0 if "_" in token else 0.0,
        min(length / 24.0, 1.0),
        digits / float(length),
        1.0 if (uppers > 0 and lowers > 0 and digits > 0) else 0.0,
    ]


class VaultSimPIITagger(nn.Module):
    """
    Compact PyTorch CharCNN + BiGRU sequence tagger for local context-aware PII & secret detection.
    """

    def __init__(
        self,
        vocab_size: int,
        char_vocab_size: int,
        num_tags: int = len(BIO_TAGS),
        word_emb_dim: int = 32,
        char_emb_dim: int = 16,
        char_out_channels: int = 32,
        shape_proj_dim: int = 16,
        hidden_dim: int = 64,
        dropout: float = 0.15,
    ) -> None:
        super().__init__()
        self.word_emb = nn.Embedding(vocab_size, word_emb_dim, padding_idx=0)
        self.char_emb = nn.Embedding(char_vocab_size, char_emb_dim, padding_idx=0)
        self.char_conv = nn.Conv1d(
            in_channels=char_emb_dim,
            out_channels=char_out_channels,
            kernel_size=3,
            padding=1,
        )
        self.shape_proj = nn.Linear(SHAPE_DIM, shape_proj_dim)

        merged_dim = word_emb_dim + char_out_channels + shape_proj_dim
        self.dropout = nn.Dropout(dropout)
        self.encoder = nn.GRU(
            input_size=merged_dim,
            hidden_size=hidden_dim,
            num_layers=2,
            bidirectional=True,
            batch_first=True,
            dropout=dropout,
        )
        self.classifier = nn.Linear(hidden_dim * 2, num_tags)

    def forward(
        self,
        word_ids: torch.Tensor,
        char_ids: torch.Tensor,
        shape_feats: torch.Tensor,
    ) -> torch.Tensor:
        # word_ids: (B, T), char_ids: (B, T, C), shape_feats: (B, T, SHAPE_DIM)
        bsz, seq_len, char_len = char_ids.shape
        w_vec = self.word_emb(word_ids)

        c_flat = char_ids.view(bsz * seq_len, char_len)
        c_vec = self.char_emb(c_flat).transpose(1, 2)  # (B*T, char_emb, C)
        c_conv = torch.relu(self.char_conv(c_vec))
        c_pool = torch.max(c_conv, dim=2).values.view(bsz, seq_len, -1)

        s_vec = torch.relu(self.shape_proj(shape_feats))
        merged = self.dropout(torch.cat([w_vec, c_pool, s_vec], dim=-1))
        enc_out, _ = self.encoder(merged)
        return self.classifier(self.dropout(enc_out))


def encode_tokens(
    tokens: List[str],
    word_vocab: Dict[str, int],
    char_vocab: Dict[str, int],
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Encode a token sequence into `(word_ids, char_ids, shape_feats)` tensors of batch size 1."""
    unk_w = word_vocab.get("<UNK>", 1)
    unk_c = char_vocab.get("<UNK>", 1)

    w_ids = [word_vocab.get(tok.lower(), unk_w) for tok in tokens]
    c_rows: List[List[int]] = []
    s_rows: List[List[float]] = []
    for tok in tokens:
        chars = [char_vocab.get(ch, unk_c) for ch in tok[:MAX_CHAR_LEN]]
        chars += [0] * (MAX_CHAR_LEN - len(chars))
        c_rows.append(chars)
        s_rows.append(extract_shape_features(tok))

    return (
        torch.tensor([w_ids], dtype=torch.long),
        torch.tensor([c_rows], dtype=torch.long),
        torch.tensor([s_rows], dtype=torch.float32),
    )


def decode_bio_spans(
    text: str,
    tokens_with_spans: List[Tuple[str, int, int]],
    tag_ids: List[int],
    confidences: List[float],
) -> List[Dict[str, Any]]:
    """Convert predicted BIO tag sequence into character-accurate entity spans."""
    entities: List[Dict[str, Any]] = []
    current_type: Optional[str] = None
    span_start = 0
    span_end = 0
    span_confs: List[float] = []

    def _flush() -> None:
        if current_type is not None and span_end > span_start:
            entities.append(
                {
                    "text": text[span_start:span_end],
                    "type": current_type,
                    "start": span_start,
                    "end": span_end,
                    "confidence": round(sum(span_confs) / max(len(span_confs), 1), 4),
                    "source": "finetuned_pytorch_slm",
                }
            )

    for (_tok, start, end), tag_id, conf in zip(tokens_with_spans, tag_ids, confidences):
        tag = ID_TO_TAG.get(tag_id, "O")
        if tag == "O":
            _flush()
            current_type = None
            span_confs = []
            continue

        prefix, ent_type = tag.split("-", 1)
        if prefix == "B" or current_type != ent_type:
            _flush()
            current_type = ent_type
            span_start = start
            span_end = end
            span_confs = [conf]
        else:
            span_end = end
            span_confs.append(conf)

    _flush()
    return entities


@dataclass
class FineTunedSLMRunner:
    """Thread-safe inference wrapper around the fine-tuned PyTorch PII/Secret model."""

    weights_path: Path = DEFAULT_WEIGHTS_PATH
    config_path: Path = DEFAULT_CONFIG_PATH
    _model: Optional[VaultSimPIITagger] = None
    _config: Optional[Dict[str, Any]] = None

    def is_available(self) -> bool:
        return self.weights_path.exists() and self.config_path.exists()

    def load(self) -> bool:
        if self._model is not None:
            return True
        if not self.is_available():
            return False

        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        model = VaultSimPIITagger(
            vocab_size=len(cfg["word_vocab"]),
            char_vocab_size=len(cfg["char_vocab"]),
            num_tags=len(cfg["tags"]),
            word_emb_dim=cfg["hyperparams"]["word_emb_dim"],
            char_emb_dim=cfg["hyperparams"]["char_emb_dim"],
            char_out_channels=cfg["hyperparams"]["char_out_channels"],
            shape_proj_dim=cfg["hyperparams"]["shape_proj_dim"],
            hidden_dim=cfg["hyperparams"]["hidden_dim"],
            dropout=cfg["hyperparams"]["dropout"],
        )
        state_dict = torch.load(self.weights_path, map_location="cpu", weights_only=True)
        torch.set_num_threads(2)
        model.load_state_dict(state_dict)
        model.eval()
        self._config = cfg
        self._model = model
        return True

    def model_metadata(self) -> Dict[str, Any]:
        if not self.load() or self._config is None:
            return {"loaded": False}
        return {
            "loaded": True,
            "model_version": self._config.get("model_version", "1.0.0"),
            "training_stage": self._config.get("training_stage", "finetuned"),
            "parameter_count": self._config.get("parameter_count"),
            "eval_metrics": self._config.get("eval_metrics", {}),
        }

    def predict_entities(self, text: str, min_confidence: float = 0.55) -> List[Dict[str, Any]]:
        """Run local CPU PyTorch inference to extract PII and secret entities."""
        if not text or not self.load():
            return []
        assert self._model is not None and self._config is not None

        toks_with_spans = tokenize_with_spans(text)
        if not toks_with_spans:
            return []

        tokens = [t[0] for t in toks_with_spans]
        w_ids, c_ids, s_feats = encode_tokens(
            tokens,
            self._config["word_vocab"],
            self._config["char_vocab"],
        )
        with torch.no_grad():
            logits = self._model(w_ids, c_ids, s_feats)[0]
            probs = torch.softmax(logits, dim=-1)
            confs, pred_ids = torch.max(probs, dim=-1)

        entities = decode_bio_spans(
            text,
            toks_with_spans,
            pred_ids.tolist(),
            confs.tolist(),
        )
        return [e for e in entities if e["confidence"] >= min_confidence and len(e["text"].strip()) >= 2]


_GLOBAL_RUNNER: Optional[FineTunedSLMRunner] = None


def get_finetuned_slm_runner() -> FineTunedSLMRunner:
    global _GLOBAL_RUNNER
    if _GLOBAL_RUNNER is None:
        _GLOBAL_RUNNER = FineTunedSLMRunner()
    return _GLOBAL_RUNNER
