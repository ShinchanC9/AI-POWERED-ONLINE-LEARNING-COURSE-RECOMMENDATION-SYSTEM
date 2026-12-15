"""Transformer sentiment models: fine-tuning and zero-shot inference.

Designed for a 6 GB laptop GPU: fp16 autocast, max 128 tokens, dynamic padding,
batch 32. Make sure no Ollama model is loaded on the GPU while training.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import f1_score
from torch.utils.data import DataLoader
from transformers import (AutoModelForSequenceClassification, AutoTokenizer,
                          get_linear_schedule_with_warmup)

from ml.metrics import SENTIMENT_LABELS

LABEL2ID = {lab: i for i, lab in enumerate(SENTIMENT_LABELS)}
MAX_LEN = 128


def device() -> torch.device:
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _batches(tokenizer, texts: list[str], labels: list[int] | None, batch_size: int, shuffle: bool, seed: int):
    idx = list(range(len(texts)))

    def collate(ids):
        enc = tokenizer([texts[i] for i in ids], truncation=True, max_length=MAX_LEN, padding=True,
                        return_tensors="pt")
        if labels is not None:
            enc["labels"] = torch.tensor([labels[i] for i in ids])
        enc["_idx"] = torch.tensor(ids)
        return enc

    gen = torch.Generator().manual_seed(seed)
    return DataLoader(idx, batch_size=batch_size, shuffle=shuffle, collate_fn=collate, generator=gen)


@torch.no_grad()
def predict_proba(model, tokenizer, texts: list[str], batch_size: int = 128,
                  label_order: list[str] | None = None) -> np.ndarray:
    """Probabilities in SENTIMENT_LABELS order. Sorted by length for speed, then restored."""
    model.eval()
    dev = next(model.parameters()).device
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    sorted_texts = [texts[i] for i in order]
    out = np.zeros((len(texts), len(SENTIMENT_LABELS)), dtype=np.float32)
    src_labels = label_order or [model.config.id2label[i].lower() for i in range(model.config.num_labels)]
    cols = [src_labels.index(lab) for lab in SENTIMENT_LABELS]
    for start in range(0, len(sorted_texts), batch_size):
        chunk = sorted_texts[start:start + batch_size]
        enc = tokenizer(chunk, truncation=True, max_length=MAX_LEN, padding=True, return_tensors="pt").to(dev)
        with torch.autocast(device_type=dev.type, dtype=torch.float16, enabled=dev.type == "cuda"):
            logits = model(**enc).logits.float()
        probs = torch.softmax(logits, dim=-1).cpu().numpy()[:, cols]
        for j, p in enumerate(probs):
            out[order[start + j]] = p
    return out


def fine_tune(model_name: str, train_texts, train_labels, val_texts, val_labels, out_dir: Path, *,
              epochs: int = 2, batch_size: int = 32, lr: float = 2e-5, seed: int = 13,
              log=print) -> dict:
    torch.manual_seed(seed)
    dev = device()
    tok = AutoTokenizer.from_pretrained(model_name)
    model = AutoModelForSequenceClassification.from_pretrained(
        model_name, num_labels=len(SENTIMENT_LABELS),
        id2label=dict(enumerate(SENTIMENT_LABELS)), label2id=LABEL2ID).to(dev)

    y_train = [LABEL2ID[y] for y in train_labels]
    counts = np.bincount(y_train, minlength=len(SENTIMENT_LABELS))
    # square-root inverse-frequency weights: corrects imbalance without over-predicting rare classes
    weights = torch.tensor(np.sqrt(counts.sum() / (len(counts) * counts)), dtype=torch.float32, device=dev)
    loss_fn = torch.nn.CrossEntropyLoss(weight=weights)

    loader = _batches(tok, list(train_texts), y_train, batch_size, shuffle=True, seed=seed)
    steps = epochs * len(loader)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    sched = get_linear_schedule_with_warmup(opt, int(0.06 * steps), steps)
    scaler = torch.amp.GradScaler(enabled=dev.type == "cuda")

    history, best_f1 = [], -1.0
    t0 = time.time()
    for epoch in range(1, epochs + 1):
        model.train()
        running = 0.0
        for step, batch in enumerate(loader, 1):
            labels = batch.pop("labels").to(dev)
            batch.pop("_idx")
            batch = {k: v.to(dev) for k, v in batch.items()}
            with torch.autocast(device_type=dev.type, dtype=torch.float16, enabled=dev.type == "cuda"):
                logits = model(**batch).logits
            loss = loss_fn(logits.float(), labels)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            running += loss.item()
            if step % 200 == 0:
                log(f"epoch {epoch} step {step}/{len(loader)} loss {running / 200:.4f} "
                    f"elapsed {time.time() - t0:.0f}s")
                running = 0.0
        val_proba = predict_proba(model, tok, list(val_texts))
        val_pred = [SENTIMENT_LABELS[i] for i in val_proba.argmax(1)]
        f1 = float(f1_score(list(val_labels), val_pred, average="macro"))
        history.append({"epoch": epoch, "val_macro_f1": round(f1, 4), "elapsed_s": round(time.time() - t0)})
        log(f"epoch {epoch} val macro-F1 {f1:.4f}")
        if f1 > best_f1:
            best_f1 = f1
            model.save_pretrained(out_dir / "model")
            tok.save_pretrained(out_dir / "model")
    return {"base_model": model_name, "epochs": epochs, "batch_size": batch_size, "lr": lr, "max_len": MAX_LEN,
            "seed": seed, "class_weights": [round(float(w), 4) for w in weights.cpu()],
            "history": history, "best_val_macro_f1": round(best_f1, 4),
            "train_seconds": round(time.time() - t0), "device": str(dev),
            "gpu": torch.cuda.get_device_name(0) if dev.type == "cuda" else None,
            "steps_per_epoch": len(loader), "warmup_steps": int(0.06 * steps)}


def load(path_or_name: str | Path):
    dev = device()
    tok = AutoTokenizer.from_pretrained(str(path_or_name))
    model = AutoModelForSequenceClassification.from_pretrained(str(path_or_name)).to(dev)
    if dev.type == "cuda":
        model.half()
    return model, tok


def free_gpu(*objs) -> None:
    for o in objs:
        del o
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
