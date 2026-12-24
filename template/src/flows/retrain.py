from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys

import mlflow
import mlflow.sklearn
import pandas as pd
from mlflow import MlflowClient
from prefect import flow, get_run_logger, task
from sklearn.metrics import roc_auc_score

from scripts.promote import check_signature
from src.config import (
    TARGET,
    feature_columns,
    load_params,
    resolve,
)
from src.data.prepare import clean
from src.flows.canary import promote_and_reload
from src.monitoring.drift import build_report, summarize


@task(retries=2, retry_delay_seconds=30)
def collect_fresh_data(
    current_csv: str | None = None,
) -> str:
    log = get_run_logger()

    if current_csv is not None:
        path = resolve(current_csv)

        if not path.is_file():
            raise FileNotFoundError(path)

        log.info("Using existing dataset: %s", path)

        return str(path)

    params = load_params()
    cfg = params["retraining"]

    output = resolve("data/raw/retrain-fresh.csv")

    subprocess.run(
        [
            sys.executable,
            "-m",
            "src.data.generate",
            "--drift",
            "--seed",
            str(cfg["fresh_seed"]),
            "--n",
            str(cfg["fresh_rows"]),
            "--out",
            str(output),
        ],
        cwd=resolve("."),
        check=True,
    )

    log.info("Fresh data collected: %s", output)

    return str(output)


@task
def check_drift(current_csv: str) -> dict:
    log = get_run_logger()

    params = load_params()

    reference = clean(pd.read_csv(resolve(f"{params['data']['processed_dir']}/train.csv")))

    current = clean(pd.read_csv(current_csv))

    report = build_report(
        reference,
        current,
        feature_columns(params),
    )

    summary = summarize(report)

    output = resolve("reports/retrain-drift.json")

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output.write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )

    log.info(
        "Dataset drift=%s; drifted columns=%s",
        summary["dataset_drift"],
        summary["drifted_columns"],
    )

    return summary


@task
def retrain(current_csv: str) -> dict:
    log = get_run_logger()

    source = resolve(current_csv)
    destination = resolve("data/retraining/fresh.csv")

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    if source != destination:
        if destination.exists():
            subprocess.run(
                ["dvc", "unprotect", str(destination)],
                cwd=resolve("."),
                check=True,
            )

        shutil.copyfile(source, destination)

    subprocess.run(
        ["dvc", "add", "data/retraining/fresh.csv"],
        cwd=resolve("."),
        check=True,
    )

    subprocess.run(
        [
            "dvc",
            "repro",
            "retraining/dvc.yaml:retrain_evaluate",
        ],
        cwd=resolve("."),
        check=True,
    )

    metrics = json.loads(resolve("reports/retrain_candidate_metrics.json").read_text(encoding="utf-8"))

    log.info(
        "DVC retraining completed: ROC-AUC=%.6f",
        metrics["roc_auc"],
    )

    return metrics


@task
def current_production_metrics() -> dict:
    log = get_run_logger()

    params = load_params()
    cfg = params["mlflow"]

    mlflow.set_tracking_uri(cfg["tracking_uri"])

    client = MlflowClient(tracking_uri=cfg["tracking_uri"])

    name = cfg["registered_model_name"]

    champion = client.get_model_version_by_alias(
        name,
        "champion",
    )

    uri = f"models:/{name}/{champion.version}"

    features = feature_columns(params)

    check_signature(uri, features)

    model = mlflow.sklearn.load_model(uri)

    test = pd.read_csv(resolve("data/retraining/test.csv"))

    probability = model.predict_proba(test[features])[:, 1]

    auc = float(roc_auc_score(test[TARGET], probability))

    log.info(
        "Champion version=%s; ROC-AUC=%.6f; rows=%s",
        champion.version,
        auc,
        len(test),
    )

    return {
        "version": str(champion.version),
        "roc_auc": auc,
        "test_rows": len(test),
    }


@flow(name="churn-retrain")
def retrain_flow(
    current_csv: str | None = None,
    min_gain: float | None = None,
    service_url: str = "http://127.0.0.1:8000",
    demo_traffic: bool = False,
) -> str:
    log = get_run_logger()

    params = load_params()

    required_gain = params["promotion"]["min_roc_auc_gain"] if min_gain is None else min_gain

    if not math.isfinite(required_gain) or required_gain < 0:
        raise ValueError("Invalid min_gain")

    fresh = collect_fresh_data(current_csv)

    drift = check_drift(fresh)

    if not drift["dataset_drift"]:
        log.info("SKIPPED: no data drift")
        return "skipped"

    candidate = retrain(fresh)

    champion = current_production_metrics()

    gain = candidate["roc_auc"] - champion["roc_auc"]

    log.info(
        "Champion ROC-AUC=%.6f",
        champion["roc_auc"],
    )

    log.info(
        "Candidate ROC-AUC=%.6f",
        candidate["roc_auc"],
    )

    log.info(
        "Gain=%+.6f; required=%.6f",
        gain,
        required_gain,
    )

    if not candidate["quality_gate_passed"]:
        log.warning("REJECTED: candidate failed quality gate")
        return "rejected"

    if gain < required_gain:
        log.warning("REJECTED: insufficient ROC-AUC gain")
        return "rejected"

    promoted = promote_and_reload(
        expected_champion=champion["version"],
        service_url=service_url,
        demo_traffic=demo_traffic,
    )

    if not promoted:
        log.warning("REJECTED: canary checks failed")
        return "rejected"

    log.info(
        "PROMOTED: ROC-AUC gain=%+.6f",
        gain,
    )

    return "promoted"


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument("--current", default=None)

    parser.add_argument(
        "--min-gain",
        type=float,
        default=None,
    )

    parser.add_argument(
        "--service-url",
        default="http://127.0.0.1:8000",
    )

    parser.add_argument(
        "--demo-traffic",
        action="store_true",
    )

    parser.add_argument(
        "--serve",
        action="store_true",
    )

    args = parser.parse_args()

    if args.serve:
        retrain_flow.serve(
            name="nightly-retrain",
            cron="0 3 * * *",
        )
        return

    retrain_flow(
        current_csv=args.current,
        min_gain=args.min_gain,
        service_url=args.service_url,
        demo_traffic=args.demo_traffic,
    )


if __name__ == "__main__":
    main()
