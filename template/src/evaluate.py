from __future__ import annotations

import json
import sys

import joblib
import pandas as pd
from sklearn.metrics import average_precision_score, f1_score, roc_auc_score, roc_curve

from src.config import TARGET, feature_columns, load_params, resolve
from src.logging_setup import setup_logging

log = setup_logging()


def main() -> None:
    params = load_params()
    features = feature_columns(params)
    test = pd.read_csv(resolve(f"{params['data']['processed_dir']}/test.csv"))
    model = joblib.load(resolve("models/model.joblib"))
    probability = model.predict_proba(test[features])[:, 1]
    prediction = (probability >= params["evaluate"]["threshold"]).astype(int)
    metrics = {
        "roc_auc": float(roc_auc_score(test[TARGET], probability)),
        "pr_auc": float(average_precision_score(test[TARGET], probability)),
        "f1": float(f1_score(test[TARGET], prediction)),
    }
    report = resolve("reports/eval_metrics.json")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    false_positive_rate, true_positive_rate, _ = roc_curve(test[TARGET], probability)
    step = max(1, len(false_positive_rate) // 200)
    points = [
        {"fpr": float(x), "tpr": float(y)}
        for x, y in zip(false_positive_rate[::step], true_positive_rate[::step])
    ]
    plot_path = resolve("reports/roc.json")
    plot_path.write_text(json.dumps(points, indent=2) + "\n", encoding="utf-8")
    gate = params["evaluate"]["min_roc_auc"]
    log.info("test metrics=%s; minimum ROC-AUC=%.4f", metrics, gate)
    if metrics["roc_auc"] < gate:
        log.error("ROC-AUC %.4f ниже порога %.4f", metrics["roc_auc"], gate)
        sys.exit(1)


if __name__ == "__main__":
    main()
