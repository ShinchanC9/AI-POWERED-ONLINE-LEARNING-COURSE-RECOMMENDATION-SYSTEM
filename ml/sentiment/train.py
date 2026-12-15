"""Train / evaluate sentiment models on one shared, leakage-safe split.

    python -m ml.sentiment.train baseline
    python -m ml.sentiment.train zeroshot  [--model cardiffnlp/twitter-xlm-roberta-base-sentiment]
    python -m ml.sentiment.train finetune  [--model xlm-roberta-base --epochs 2]
    python -m ml.sentiment.train compare   # table of all evaluated versions
    python -m ml.sentiment.train activate <version>

The test split is used only for the final evaluation of each approach; model
selection (hyper-parameters, best epoch) uses the validation split.
"""
from __future__ import annotations

import argparse
import json
import logging

import joblib
import numpy as np
import polars as pl

from ml import artifacts
from ml.data import load_processed
from ml.metrics import SENTIMENT_LABELS, classification_report
from ml.sentiment.dataset import build_dataset

log = logging.getLogger("ml.sentiment")
COMPONENT = "sentiment"


def _evaluate(test: pl.DataFrame, proba: np.ndarray) -> dict:
    pred = [SENTIMENT_LABELS[i] for i in proba.argmax(1)]
    report = {"overall": classification_report(test["label"].to_list(), pred)}
    lang = test["language"].to_list()
    groups = {"english": [l == "en" for l in lang],
              "other_detected_language": [l not in ("en", "und") for l in lang],
              "undetermined_short_text": [l == "und" for l in lang]}
    for name, mask in groups.items():
        m = np.array(mask)
        if m.sum() >= 50:
            report[name] = classification_report(test["label"].filter(pl.Series(mask)).to_list(),
                                                 [p for p, keep in zip(pred, mask) if keep])
    return report, pred


def _save(version_dir, *, approach, dv, ds_stats, params, test, proba, pred, report):
    preds = test.select("key", "text", "label", "language").with_columns(
        pred=pl.Series(pred), **{f"p_{lab}": proba[:, i] for i, lab in enumerate(SENTIMENT_LABELS)})
    preds.write_parquet(version_dir / "test_predictions.parquet")
    artifacts.save_metadata(version_dir, component=COMPONENT, approach=approach, data_version=dv.run_id,
                            dataset=ds_stats, params=params, test_metrics=report)
    o = report["overall"]
    log.info("%s: test macro-F1 %.4f | acc %.4f | per-class F1 %s", approach, o["macro_f1"], o["accuracy"],
             {k: v["f1"] for k, v in o["per_class"].items()})


def _prepare():
    dv = load_processed()
    ds, stats = build_dataset(dv.tables["reviews"])
    parts = {s: ds.filter(pl.col("split") == s) for s in ("train", "val", "test")}
    log.info("data %s: %s", dv.run_id, {s: p.height for s, p in parts.items()})
    return dv, stats, parts


def run_baseline() -> str:
    from ml.sentiment import baseline

    dv, stats, p = _prepare()
    version = artifacts.new_version(dv.run_id, "tfidf-logreg")
    out = artifacts.artifact_dir(COMPONENT, version)
    out.mkdir(parents=True)
    model, search = baseline.train_with_validation(p["train"]["text"].to_list(), p["train"]["label"].to_list(),
                                                   p["val"]["text"].to_list(), p["val"]["label"].to_list())
    joblib.dump(model, out / "model.joblib", compress=3)
    proba = baseline.predict_proba(model, p["test"]["text"].to_list())
    report, pred = _evaluate(p["test"], proba)
    _save(out, approach="tfidf_logreg", dv=dv, ds_stats=stats, params=search, test=p["test"], proba=proba,
          pred=pred, report=report)
    return version


def run_zeroshot(model_name: str) -> str:
    from ml.sentiment import transformer

    dv, stats, p = _prepare()
    version = artifacts.new_version(dv.run_id, "zeroshot-" + model_name.split("/")[-1])
    out = artifacts.artifact_dir(COMPONENT, version)
    out.mkdir(parents=True)
    model, tok = transformer.load(model_name)
    proba = transformer.predict_proba(model, tok, p["test"]["text"].to_list())
    report, pred = _evaluate(p["test"], proba)
    _save(out, approach="pretrained_zero_shot", dv=dv, ds_stats=stats,
          params={"model": model_name, "trained_on_this_data": False, "max_len": transformer.MAX_LEN},
          test=p["test"], proba=proba, pred=pred, report=report)
    (out / "model_ref.json").write_text(json.dumps({"hf_model": model_name}), encoding="utf-8")
    return version


def run_finetune(model_name: str, epochs: int, batch_size: int) -> str:
    from ml.sentiment import transformer

    dv, stats, p = _prepare()
    version = artifacts.new_version(dv.run_id, "finetune-" + model_name.split("/")[-1])
    out = artifacts.artifact_dir(COMPONENT, version)
    out.mkdir(parents=True)
    params = transformer.fine_tune(model_name, p["train"]["text"].to_list(), p["train"]["label"].to_list(),
                                   p["val"]["text"].to_list(), p["val"]["label"].to_list(), out,
                                   epochs=epochs, batch_size=batch_size, log=log.info)
    model, tok = transformer.load(out / "model")
    proba = transformer.predict_proba(model, tok, p["test"]["text"].to_list())
    report, pred = _evaluate(p["test"], proba)
    _save(out, approach="fine_tuned_transformer", dv=dv, ds_stats=stats, params=params, test=p["test"],
          proba=proba, pred=pred, report=report)
    return version


def compare() -> list[dict]:
    rows = []
    base = artifacts.ARTIFACTS_DIR / COMPONENT
    for d in sorted(base.glob("*/metadata.json")) if base.exists() else []:
        m = json.loads(d.read_text(encoding="utf-8"))
        o = m["test_metrics"]["overall"]
        rows.append({"version": d.parent.name, "approach": m["approach"], "data": m["data_version"],
                     "macro_f1": o["macro_f1"], "accuracy": o["accuracy"],
                     "balanced_acc": o["balanced_accuracy"],
                     **{f"f1_{k}": v["f1"] for k, v in o["per_class"].items()}})
    return rows


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("baseline")
    z = sub.add_parser("zeroshot")
    z.add_argument("--model", default="cardiffnlp/twitter-xlm-roberta-base-sentiment")
    f = sub.add_parser("finetune")
    f.add_argument("--model", default="xlm-roberta-base")
    f.add_argument("--epochs", type=int, default=2)
    f.add_argument("--batch-size", type=int, default=32)
    sub.add_parser("compare")
    a = sub.add_parser("activate")
    a.add_argument("version")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.cmd == "baseline":
        print(run_baseline())
    elif args.cmd == "zeroshot":
        print(run_zeroshot(args.model))
    elif args.cmd == "finetune":
        print(run_finetune(args.model, args.epochs, args.batch_size))
    elif args.cmd == "compare":
        print(pl.DataFrame(compare()))
    elif args.cmd == "activate":
        artifacts.set_active(COMPONENT, args.version)
        print(f"active sentiment model: {args.version}")


if __name__ == "__main__":
    main()
