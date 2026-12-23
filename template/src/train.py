from __future__ import annotations

import argparse
import json
import platform
import subprocess
from typing import Any

import joblib
import numpy as np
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


def build_pipeline(params: dict[str, Any]) -> Pipeline:
    return Pipeline(
        [
            ("preprocess", build_preprocessor(params)),
            ("model", build_model(params)),
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--no-mlflow",
        action="store_true",
        help="обучить без логирования в MLflow",
    )
    args = parser.parse_args()

    params = load_params()
    np.random.seed(params["seed"])
    features = feature_columns(params)
    train = pd.read_csv(resolve(f"{params['data']['processed_dir']}/train.csv"))
    val = pd.read_csv(resolve(f"{params['data']['processed_dir']}/val.csv"))
    pipe = build_pipeline(params)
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
    if params["mlflow"]["enabled"] and not args.no_mlflow:
        log_to_mlflow(params, pipe, metrics, train[features].head(5), val[TARGET], prob)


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


def data_md5(path: str = "data/raw/churn.csv") -> str:
    """Возвращает DVC MD5 сырого датасета из lock-файла."""
    import yaml

    try:
        with resolve("dvc.lock").open(encoding="utf-8") as lock_file:
            lock = yaml.safe_load(lock_file)
    except (OSError, yaml.YAMLError):
        return "unknown"

    outputs = lock.get("stages", {}).get("generate", {}).get("outs", [])
    return next(
        (output.get("md5", "unknown") for output in outputs if output.get("path") == path),
        "unknown",
    )


def log_to_mlflow(
    params: dict[str, Any],
    pipe: Pipeline,
    metrics: dict[str, float],
    input_example: pd.DataFrame,
    y_true: pd.Series,
    probability: Any,
) -> None:
    """Записывает параметры, метрики, код и модель в MLflow Tracking."""
    import mlflow
    import mlflow.sklearn

    cfg = params["mlflow"]
    mlflow.set_tracking_uri(cfg["tracking_uri"])
    mlflow.set_experiment(cfg["experiment_name"])

    name = params["train"]["model"]
    with mlflow.start_run():
        mlflow.log_params({"model": name, "seed": params["seed"]})
        mlflow.log_params({f"{name}.{key}": value for key, value in params["train"][name].items()})
        mlflow.log_metrics(metrics)
        mlflow.set_tag("git_sha", git_sha())
        mlflow.set_tag("data_md5", data_md5())
        mlflow.log_artifact("params.yaml")
        mlflow.sklearn.log_model(
            pipe,
            artifact_path="model",
            input_example=input_example,
            registered_model_name=cfg["registered_model_name"],
        )

        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from sklearn.metrics import RocCurveDisplay

        fig, ax = plt.subplots(figsize=(5, 5))
        RocCurveDisplay.from_predictions(y_true, probability, ax=ax)
        plot_path = resolve("reports/roc_curve.png")
        plot_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(plot_path, dpi=100, bbox_inches="tight")
        mlflow.log_artifact(str(plot_path))
        plt.close(fig)

        from sklearn.metrics import ConfusionMatrixDisplay

        prediction = probability >= params["evaluate"]["threshold"]
        fig, ax = plt.subplots(figsize=(5, 5))
        ConfusionMatrixDisplay.from_predictions(
            y_true,
            prediction,
            display_labels=["retained", "churn"],
            ax=ax,
            colorbar=False,
        )
        matrix_path = resolve("reports/confusion_matrix.png")
        fig.savefig(matrix_path, dpi=100, bbox_inches="tight")
        mlflow.log_artifact(str(matrix_path))
        plt.close(fig)


if __name__ == "__main__":
    main()
