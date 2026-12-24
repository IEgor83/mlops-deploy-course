from __future__ import annotations

import json
import sys

import joblib
import pandas as pd
from sklearn.metrics import average_precision_score, f1_score, roc_auc_score, roc_curve

from src.config import TARGET, feature_columns, load_params, resolve
from src.logging_setup import setup_logging

log = setup_logging()


def segment_scores(test: pd.DataFrame, probability) -> list[dict]:
    data = test.assign(probability=probability)

    data["tenure_group"] = pd.cut(
        data["tenure_months"],
        bins=[-float("inf"), 12, 36, float("inf")],
        labels=["0-12", "13-36", "37+"],
    )

    overall = roc_auc_score(
        data[TARGET],
        data["probability"],
    )

    results = []

    for column in (
        "contract_type",
        "internet_service",
        "tenure_group",
    ):
        for segment, group in data.groupby(column, observed=True):
            auc = None

            if group[TARGET].nunique() >= 2:
                auc = float(
                    roc_auc_score(
                        group[TARGET],
                        group["probability"],
                    )
                )

            results.append(
                {
                    "dimension": column,
                    "segment": str(segment),
                    "size": len(group),
                    "roc_auc": auc,
                    "delta": None if auc is None else auc - overall,
                }
            )

    return results


def segment_failures(
    segments: list[dict],
    min_auc: float,
) -> list[dict]:
    return [
        segment
        for segment in segments
        if segment["size"] > 200 and segment["roc_auc"] is not None and segment["roc_auc"] < min_auc
    ]


def write_segment_report(
    segments: list[dict],
    overall: float,
    min_auc: float,
) -> None:
    lines = [
        "# Model quality by segments",
        "",
        f"Overall ROC-AUC: **{overall:.6f}**",
        f"Segment threshold: **{min_auc:.2f}**",
        "",
        "| Dimension | Segment | Rows | ROC-AUC | Delta | Gate |",
        "|---|---|---:|---:|---:|---|",
    ]

    for item in segments:
        auc = item["roc_auc"]
        delta = item["delta"]

        auc_text = "N/A" if auc is None else f"{auc:.6f}"
        delta_text = "N/A" if delta is None else f"{delta:+.6f}"

        if item["size"] <= 200 or auc is None:
            status = "SKIP"
        elif auc < min_auc:
            status = "FAIL"
        else:
            status = "PASS"

        lines.append(
            f"| {item['dimension']} | {item['segment']} | "
            f"{item['size']} | {auc_text} | {delta_text} | {status} |"
        )

    lines.extend(
        [
            "",
            "Gate applies to segments with more than 200 rows",
            "and both target classes.",
            "",
        ]
    )

    resolve("reports/SEGMENTS.md").write_text(
        "\n".join(lines),
        encoding="utf-8",
    )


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

    report.write_text(
        json.dumps(metrics, indent=2) + "\n",
        encoding="utf-8",
    )

    false_positive_rate, true_positive_rate, _ = roc_curve(
        test[TARGET],
        probability,
    )

    step = max(1, len(false_positive_rate) // 200)

    points = [
        {"fpr": float(x), "tpr": float(y)}
        for x, y in zip(
            false_positive_rate[::step],
            true_positive_rate[::step],
        )
    ]

    resolve("reports/roc.json").write_text(
        json.dumps(points, indent=2) + "\n",
        encoding="utf-8",
    )

    gate = params["evaluate"]["min_roc_auc"]
    segment_gate = params["evaluate"]["min_roc_auc_segment"]

    segments = segment_scores(test, probability)

    write_segment_report(
        segments,
        metrics["roc_auc"],
        segment_gate,
    )

    failures = segment_failures(segments, segment_gate)

    log.info(
        "test metrics=%s; minimum ROC-AUC=%.4f",
        metrics,
        gate,
    )

    for item in segments:
        log.info(
            "segment=%s/%s rows=%s roc_auc=%s",
            item["dimension"],
            item["segment"],
            item["size"],
            item["roc_auc"],
        )

    for item in failures:
        log.error(
            "Segment gate failed: %s/%s ROC-AUC=%.4f < %.4f",
            item["dimension"],
            item["segment"],
            item["roc_auc"],
            segment_gate,
        )

    if metrics["roc_auc"] < gate:
        log.error(
            "ROC-AUC %.4f below threshold %.4f",
            metrics["roc_auc"],
            gate,
        )
        sys.exit(1)

    if failures:
        sys.exit(1)

    log.info("Global and segment quality gates passed")


if __name__ == "__main__":
    main()
