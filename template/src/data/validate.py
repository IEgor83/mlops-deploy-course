from __future__ import annotations

import json
import sys

import pandas as pd

from src.config import TARGET, load_params, resolve
from src.logging_setup import setup_logging

log = setup_logging()


def main() -> None:
    params = load_params()
    checks = params["validate"]
    data = pd.read_csv(resolve(f"{params['data']['processed_dir']}/train.csv"))
    results = {
        "строк не меньше минимума": len(data) >= checks["min_rows"],
        "доля пропусков в норме": data.isna().mean().max() <= checks["max_missing_share"],
        "доля оттока осмысленна": checks["target_rate"][0] < data[TARGET].mean() < checks["target_rate"][1],
        "нет дублей по клиенту": not data["customer_id"].duplicated().any(),
        "стаж в допустимом диапазоне": data["tenure_months"].between(0, 200).all(),
    }
    report = {
        "rows": int(len(data)),
        "checks": {
            "min_rows": int(results["строк не меньше минимума"]),
            "missing_share": int(results["доля пропусков в норме"]),
            "target_rate": int(results["доля оттока осмысленна"]),
            "unique_customer_id": int(results["нет дублей по клиенту"]),
            "tenure_range": int(results["стаж в допустимом диапазоне"]),
        },
        "passed": int(all(results.values())),
    }
    report_path = resolve("reports/validation.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, passed in results.items():
        (log.info if passed else log.error)("%s: %s", name, "OK" if passed else "ОШИБКА")
    if not report["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
