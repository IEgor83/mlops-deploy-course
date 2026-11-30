from __future__ import annotations

import json
import platform
import subprocess
from typing import Any

import joblib
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, f1_score, roc_auc_score
from sklearn.pipeline import Pipeline

from src.config import TARGET, feature_columns, load_params, resolve
from src.features import build_preprocessor
from src.logging_setup import setup_logging

log = setup_logging()


def build_model(params: dict[str, Any]):
    config = params["train"]
    name = config["model"]
    options = config[name]
    if name == "logreg":
        return LogisticRegression(random_state=params["seed"], **options)
    if name == "random_forest":
        return RandomForestClassifier(random_state=params["seed"], n_jobs=1, **options)
    if name == "gradient_boosting":
        return GradientBoostingClassifier(random_state=params["seed"], **options)
    raise ValueError(f"Unknown train.model: {name}")


def main() -> None:
    params = load_params()
    features = feature_columns(params)
    train = pd.read_csv(resolve(f"{params['data']['processed_dir']}/train.csv"))
    val = pd.read_csv(resolve(f"{params['data']['processed_dir']}/val.csv"))
    pipe = Pipeline([("preprocess", build_preprocessor(params)), ("model", build_model(params))])
    pipe.fit(train[features], train[TARGET])
    prob = pipe.predict_proba(val[features])[:, 1]
    pred = (prob >= params["evaluate"]["threshold"]).astype(int)
    metrics = {
        "roc_auc": float(roc_auc_score(val[TARGET], prob)),
        "pr_auc": float(average_precision_score(val[TARGET], prob)),
        "f1": float(f1_score(val[TARGET], pred)),
    }
    model_path = resolve("models/model.joblib")
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipe, model_path)
    meta = {
        "model": params["train"]["model"],
        "git_sha": git_sha(),
        "python_version": platform.python_version(),
        "features": features,
        "validation_metrics": metrics,
    }
    (model_path.parent / "model_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    report = resolve("reports/train_metrics.json")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    log.info("model=%s metrics=%s", params["train"]["model"], metrics)


def git_sha() -> str:
    """Короткий хеш коммита; обучение работает и в копии без .git."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


if __name__ == "__main__":
    main()
