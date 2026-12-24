from __future__ import annotations

import argparse
import hashlib
import json

import joblib
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

from src.config import TARGET, feature_columns, load_params, resolve
from src.data.prepare import clean
from src.evaluate import segment_failures, segment_scores
from src.logging_setup import setup_logging
from src.train import build_pipeline

log = setup_logging()

DATA_DIR = resolve("data/retraining")
MODEL_DIR = resolve("models/retraining")


def prepare() -> None:
    params = load_params()

    data = clean(pd.read_csv(DATA_DIR / "fresh.csv"))

    train, test = train_test_split(
        data,
        test_size=params["retraining"]["test_size"],
        random_state=params["seed"],
        stratify=data[TARGET],
    )

    train.to_csv(DATA_DIR / "train.csv", index=False)
    test.to_csv(DATA_DIR / "test.csv", index=False)

    log.info(
        "Retraining split: train=%s test=%s",
        len(train),
        len(test),
    )


def validate() -> None:
    params = load_params()

    required = set(feature_columns(params)) | {TARGET}

    for name in ("train", "test"):
        data = pd.read_csv(DATA_DIR / f"{name}.csv")

        missing = required - set(data.columns)

        if missing:
            raise ValueError(f"Missing columns: {sorted(missing)}")

        if data[TARGET].isna().any():
            raise ValueError(f"{name}: missing target labels")

        if set(data[TARGET].unique()) != {0, 1}:
            raise ValueError(f"{name}: invalid target classes")

    report = {"passed": True}

    (DATA_DIR / "validation.json").write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )

    log.info("Retraining data validation passed")


def train() -> None:
    params = load_params()

    features = feature_columns(params)

    data = pd.read_csv(DATA_DIR / "train.csv")

    model = build_pipeline(params)

    model.fit(
        data[features],
        data[TARGET],
    )

    MODEL_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    joblib.dump(
        model,
        MODEL_DIR / "candidate.joblib",
    )

    metadata = {
        "model": params["train"]["model"],
        "train_rows": len(data),
        "features": features,
        "data_md5": hashlib.md5((DATA_DIR / "fresh.csv").read_bytes()).hexdigest(),
    }

    (MODEL_DIR / "candidate_meta.json").write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )

    log.info("Candidate trained successfully")


def evaluate() -> None:
    params = load_params()

    features = feature_columns(params)

    test = pd.read_csv(DATA_DIR / "test.csv")

    model = joblib.load(MODEL_DIR / "candidate.joblib")

    probabilities = model.predict_proba(test[features])[:, 1]

    auc = float(roc_auc_score(test[TARGET], probabilities))

    segments = segment_scores(
        test,
        probabilities,
    )

    failures = segment_failures(
        segments,
        params["evaluate"]["min_roc_auc_segment"],
    )

    passed = auc >= params["evaluate"]["min_roc_auc"] and not failures

    metrics = {
        "roc_auc": auc,
        "test_rows": len(test),
        "quality_gate_passed": passed,
        "failed_segments": failures,
        "segments": segments,
    }

    output = resolve("reports/retrain_candidate_metrics.json")

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output.write_text(
        json.dumps(metrics, indent=2) + "\n",
        encoding="utf-8",
    )

    log.info(
        "Candidate ROC-AUC=%.6f; gate=%s",
        auc,
        passed,
    )


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "stage",
        choices=["prepare", "validate", "train", "evaluate"],
    )

    args = parser.parse_args()

    stages = {
        "prepare": prepare,
        "validate": validate,
        "train": train,
        "evaluate": evaluate,
    }

    stages[args.stage]()


if __name__ == "__main__":
    main()
