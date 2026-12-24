from __future__ import annotations

import argparse
import json

import pandas as pd
from evidently import ColumnMapping
from evidently.metric_preset import DataDriftPreset, TargetDriftPreset
from evidently.report import Report

from src.config import TARGET, feature_columns, load_params, resolve
from src.data.prepare import clean


def build_report(
    reference: pd.DataFrame,
    current: pd.DataFrame,
    columns: list[str],
) -> Report:
    params = load_params()

    for name, dataset in (
        ("reference", reference),
        ("current", current),
    ):
        missing = set(columns) - set(dataset.columns)
        if missing:
            raise ValueError(f"{name}: missing features {sorted(missing)}")

    has_target = TARGET in reference.columns and TARGET in current.columns
    keep = columns + ([TARGET] if has_target else [])

    mapping = ColumnMapping(
        target=TARGET if has_target else None,
        prediction=None,
        numerical_features=params["features"]["numeric"],
        categorical_features=(params["features"]["categorical"] + params["features"]["binary"]),
        task="classification",
    )

    presets = [
        DataDriftPreset(
            columns=columns,
            drift_share=params["monitoring"]["drift_share"],
        )
    ]

    if has_target:
        presets.append(TargetDriftPreset())

    report = Report(metrics=presets)

    report.run(
        reference_data=reference[keep],
        current_data=current[keep],
        column_mapping=mapping,
    )

    return report


def summarize(report: Report) -> dict:
    results = [metric["result"] for metric in report.as_dict()["metrics"]]

    dataset = next(
        result for result in results if "dataset_drift" in result and "share_of_drifted_columns" in result
    )

    table = next(result for result in results if "drift_by_columns" in result)

    by_column = table["drift_by_columns"]

    drifted = sorted(name for name, info in by_column.items() if info["drift_detected"])

    details = {
        name: {
            "test": info.get("stattest_name"),
            "score": float(info["drift_score"]),
            "drift_detected": bool(info["drift_detected"]),
        }
        for name, info in by_column.items()
    }

    return {
        "dataset_drift": bool(dataset["dataset_drift"]),
        "share_of_drifted_columns": float(dataset["share_of_drifted_columns"]),
        "n_drifted_columns": int(dataset["number_of_drifted_columns"]),
        "drifted_columns": drifted,
        "columns": details,
    }


def main() -> None:
    params = load_params()

    parser = argparse.ArgumentParser(description="Detect data drift")

    parser.add_argument("--current", required=True)

    parser.add_argument(
        "--reference",
        default=f"{params['data']['processed_dir']}/train.csv",
    )

    parser.add_argument(
        "--output-prefix",
        default="reports/drift",
    )

    parser.add_argument("--segment-column")
    parser.add_argument("--segment-value")
    parser.add_argument("--json-only", action="store_true")

    args = parser.parse_args()

    reference = clean(pd.read_csv(resolve(args.reference)))
    current = clean(pd.read_csv(resolve(args.current)))

    if args.segment_column and args.segment_value is not None:
        column = args.segment_column
        value = args.segment_value

        reference = reference[reference[column].astype(str) == value]

        current = current[current[column].astype(str) == value]

    if len(reference) < 1000 or len(current) < 1000:
        raise ValueError("At least 1000 rows are required in each dataset")

    report = build_report(
        reference,
        current,
        feature_columns(params),
    )

    summary = summarize(report)
    summary["reference_rows"] = len(reference)
    summary["current_rows"] = len(current)

    output = resolve(args.output_prefix)
    output.parent.mkdir(parents=True, exist_ok=True)

    if not args.json_only:
        report.save_html(str(output.with_suffix(".html")))

    output.with_suffix(".json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
