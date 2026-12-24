from __future__ import annotations

import hashlib
import json

import joblib
import mlflow
import mlflow.sklearn
import pandas as pd
from mlflow import MlflowClient

from src.config import feature_columns, load_params, resolve
from src.train import git_sha


def register_candidate() -> str:
    params = load_params()
    cfg = params["mlflow"]

    mlflow.set_tracking_uri(cfg["tracking_uri"])
    mlflow.set_experiment(cfg["experiment_name"])

    model = joblib.load(resolve("models/retraining/candidate.joblib"))

    train = pd.read_csv(resolve("data/retraining/train.csv"))

    example = train[feature_columns(params)].head(5)

    metrics = json.loads(resolve("reports/retrain_candidate_metrics.json").read_text(encoding="utf-8"))

    data_path = resolve("data/retraining/fresh.csv")

    with mlflow.start_run(run_name="automatic-retraining") as run:
        mlflow.log_metric(
            "roc_auc",
            metrics["roc_auc"],
        )

        mlflow.set_tag("git_sha", git_sha())

        mlflow.set_tag(
            "data_md5",
            hashlib.md5(
                data_path.read_bytes(),
                usedforsecurity=False,
            ).hexdigest(),
        )

        mlflow.set_tag("source", "retraining")

        mlflow.sklearn.log_model(
            model,
            artifact_path="model",
            input_example=example,
        )

        run_id = run.info.run_id

    version = mlflow.register_model(
        f"runs:/{run_id}/model",
        cfg["registered_model_name"],
    )

    return str(version.version)


def set_challenger(version: str) -> None:
    params = load_params()
    cfg = params["mlflow"]

    client = MlflowClient(tracking_uri=cfg["tracking_uri"])

    client.set_registered_model_alias(
        cfg["registered_model_name"],
        "challenger",
        version,
    )
