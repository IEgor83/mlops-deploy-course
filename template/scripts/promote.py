from __future__ import annotations

import argparse
import sys
from pathlib import Path

import mlflow
import mlflow.sklearn
import pandas as pd
from mlflow import MlflowClient
from sklearn.metrics import roc_auc_score

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import TARGET, feature_columns, load_params, resolve  # noqa: E402


def evaluate_model(
    model_uri: str,
    x: pd.DataFrame,
    y: pd.Series,
) -> float:
    model = mlflow.sklearn.load_model(model_uri)
    probability = model.predict_proba(x)[:, 1]
    return float(roc_auc_score(y, probability))


def check_signature(
    model_uri: str,
    features: list[str],
) -> None:
    signature = mlflow.models.get_model_info(model_uri).signature

    if signature is None or signature.inputs is None:
        raise RuntimeError(f"У модели {model_uri} отсутствует сигнатура")

    actual = {column.name for column in signature.inputs.inputs}
    expected = set(features)

    if actual != expected:
        raise RuntimeError(
            f"Несовместимая сигнатура {model_uri}: "
            f"лишние признаки={actual - expected}, "
            f"недостающие признаки={expected - actual}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка и продвижение модели")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Переназначить champion при успешной проверке",
    )
    args = parser.parse_args()

    params = load_params()
    cfg = params["mlflow"]

    mlflow.set_tracking_uri(cfg["tracking_uri"])
    client = MlflowClient(tracking_uri=cfg["tracking_uri"])
    name = cfg["registered_model_name"]

    champion = client.get_model_version_by_alias(name, "champion")
    challenger = client.get_model_version_by_alias(name, "challenger")

    if champion.version == challenger.version:
        print("Champion и challenger уже указывают на одну версию")
        return 0

    champion_uri = f"models:/{name}/{champion.version}"
    challenger_uri = f"models:/{name}/{challenger.version}"

    features = feature_columns(params)

    check_signature(champion_uri, features)
    check_signature(challenger_uri, features)

    candidate_run = client.get_run(challenger.run_id)

    for tag in ("git_sha", "data_md5"):
        value = candidate_run.data.tags.get(tag)
        if not value or value == "unknown":
            raise RuntimeError(f"У кандидата отсутствует корректный тег {tag}")
        print(f"Candidate {tag}: {value}")

    test_path = resolve(f"{params['data']['processed_dir']}/test.csv")
    test = pd.read_csv(test_path)

    x = test[features]
    y = test[TARGET]

    champion_auc = evaluate_model(champion_uri, x, y)
    challenger_auc = evaluate_model(challenger_uri, x, y)

    gain = challenger_auc - champion_auc
    required_gain = params["promotion"]["min_roc_auc_gain"]
    minimum_auc = params["evaluate"]["min_roc_auc"]

    print(f"Champion version: {champion.version}")
    print(f"Challenger version: {challenger.version}")
    print(f"Test samples: {len(test)}")
    print(f"Champion ROC-AUC: {champion_auc:.6f}")
    print(f"Challenger ROC-AUC: {challenger_auc:.6f}")
    print(f"ROC-AUC gain: {gain:+.6f}")
    print(f"Required gain: {required_gain:.6f}")

    if challenger_auc < minimum_auc or gain < required_gain:
        print("REJECTED: кандидат не прошёл порог качества")
        return 1

    print("APPROVED: кандидат прошёл проверку")

    if not args.apply:
        print("Dry run: алиасы не изменены")
        return 0

    current = client.get_model_version_by_alias(name, "champion")
    current_candidate = client.get_model_version_by_alias(name, "challenger")

    if current.version != champion.version or current_candidate.version != challenger.version:
        raise RuntimeError("Алиасы изменились во время проверки. Повторите сравнение моделей.")

    # Поддержка legacy-стадий в рамках требований курса.
    client.transition_model_version_stage(
        name=name,
        version=challenger.version,
        stage="Production",
        archive_existing_versions=True,
    )

    # Основной механизм выбора рабочей модели.
    client.set_registered_model_alias(
        name,
        "champion",
        challenger.version,
    )

    print(f"PROMOTED: {champion.version} -> {challenger.version}")
    print(f"Rollback version: {champion.version}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
