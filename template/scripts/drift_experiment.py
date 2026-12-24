from __future__ import annotations

import joblib
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.metrics import roc_auc_score

from src.config import TARGET, feature_columns, load_params, resolve
from src.data.generate import generate
from src.data.prepare import clean
from src.monitoring.drift import build_report, summarize


def main() -> None:
    params = load_params()
    features = feature_columns(params)

    model = joblib.load(resolve("models/model.joblib"))

    reference = pd.read_csv(resolve("data/processed/train.csv"))
    test = pd.read_csv(resolve("data/processed/test.csv"))
    validation = pd.read_csv(resolve("data/processed/val.csv"))
    fresh = clean(pd.read_csv(resolve("data/raw/fresh.csv")))

    def auc(data):
        probability = model.predict_proba(data[features])[:, 1]

        return float(roc_auc_score(data[TARGET], probability))

    baseline = auc(test)
    fresh_auc = auc(fresh)

    lines = [
        "# Data drift experiments",
        "",
        f"Original test ROC-AUC: **{baseline:.6f}**",
        f"Fresh drift ROC-AUC: **{fresh_auc:.6f}**",
        f"ROC-AUC change: **{fresh_auc - baseline:+.6f}**",
        "",
        "The same previously trained model is used in all experiments.",
        "",
        "## Distribution comparison",
        "",
        "| Statistic | Train | Fresh | Difference |",
        "|---|---:|---:|---:|",
    ]

    stats = [
        (
            "Monthly charges",
            reference["monthly_charges"].mean(),
            fresh["monthly_charges"].mean(),
        ),
        (
            "Support calls",
            reference["num_support_calls"].mean(),
            fresh["num_support_calls"].mean(),
        ),
        (
            "Fiber share",
            (reference["internet_service"] == "fiber").mean(),
            (fresh["internet_service"] == "fiber").mean(),
        ),
        (
            "Churn rate",
            reference[TARGET].mean(),
            fresh[TARGET].mean(),
        ),
    ]

    for name, old, new in stats:
        lines.append(f"| {name} | {old:.6f} | {new:.6f} | {new - old:+.6f} |")

    lines.extend(
        [
            "",
            "## Drift intensity experiments",
            "",
            "| Intensity | Rows | Seed | Drift share | " "Dataset drift | ROC-AUC | Delta |",
            "|---:|---:|---:|---:|---|---:|---:|",
        ]
    )

    experiments = [
        (0.25, 2000, 1043),
        (0.50, 3000, 1044),
        (0.75, 4000, 1045),
        (1.00, 5000, 1046),
    ]

    for strength, n, seed in experiments:
        data = clean(
            generate(
                n=n,
                seed=seed,
                drift_strength=strength,
            )
        )

        summary = summarize(build_report(reference, data, features))

        score = auc(data)

        line = (
            f"| {strength:.0%} | {n} | {seed} | "
            f"{summary['share_of_drifted_columns']:.0%} | "
            f"{summary['dataset_drift']} | "
            f"{score:.6f} | {score - baseline:+.6f} |"
        )

        lines.append(line)
        print(line)

    control = summarize(build_report(reference, validation, features))

    lines.extend(
        [
            "",
            "## Control experiment",
            "",
            f"Validation rows: {len(validation)}",
            f"Validation ROC-AUC: {auc(validation):.6f}",
            f"Dataset drift: {control['dataset_drift']}",
            f"Drift share: {control['share_of_drifted_columns']:.0%}",
            "",
            "## Feature importance",
            "",
            "| Feature | Mean ROC-AUC decrease |",
            "|---|---:|",
        ]
    )

    importance = permutation_importance(
        model,
        test[features],
        test[TARGET],
        scoring="roc_auc",
        n_repeats=3,
        random_state=42,
    )

    ranking = sorted(
        zip(features, importance.importances_mean),
        key=lambda item: item[1],
        reverse=True,
    )

    for name, value in ranking:
        lines.append(f"| {name} | {value:.6f} |")

    output = resolve("reports/DRIFT.md")

    output.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )

    print(f"Original ROC-AUC: {baseline:.6f}")
    print(f"Fresh ROC-AUC: {fresh_auc:.6f}")
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
