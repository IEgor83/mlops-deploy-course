from __future__ import annotations

import argparse
import statistics

import httpx
import pandas as pd

from src.config import feature_columns, load_params, resolve
from src.data.prepare import clean


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument("--data", required=True)
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000",
    )
    parser.add_argument("--n", type=int, default=200)

    args = parser.parse_args()

    params = load_params()
    features = feature_columns(params)

    data = clean(pd.read_csv(resolve(args.data)))

    customers = data.sample(
        n=args.n,
        random_state=42,
    )[features].to_dict(orient="records")

    probabilities = []
    versions = set()

    with httpx.Client(
        timeout=30,
        trust_env=False,
    ) as client:
        for start in range(0, len(customers), 100):
            batch = customers[start : start + 100]

            response = client.post(
                f"{args.url}/predict/batch",
                json={"items": batch},
            )

            response.raise_for_status()

            predictions = response.json()["predictions"]

            for prediction in predictions:
                probabilities.append(prediction["churn_probability"])
                versions.add(prediction["model_version"])

    assert len(probabilities) == args.n
    assert len(versions) == 1

    print(f"Dataset: {args.data}")
    print(f"Predictions: {len(probabilities)}")
    print(f"Model: {versions}")
    print(f"Median: {statistics.median(probabilities):.6f}")
    print(f"Mean: {statistics.mean(probabilities):.6f}")


if __name__ == "__main__":
    main()
