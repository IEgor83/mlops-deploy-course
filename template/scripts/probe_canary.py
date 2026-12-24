import argparse
import json
import time
from collections import Counter

import httpx

from src.config import resolve


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--customers",
        type=int,
        default=1000,
    )

    parser.add_argument(
        "--rate",
        type=float,
        default=20,
    )

    args = parser.parse_args()

    if args.customers <= 0 or args.rate <= 0:
        parser.error("Customers and rate must be positive")

    customer = json.loads(resolve("examples/request.json").read_text(encoding="utf-8-sig"))

    counts = Counter()
    errors = 0

    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        timeout=30,
        trust_env=False,
    ) as client:
        for i in range(args.customers):
            started = time.perf_counter()

            payload = dict(
                customer,
                customer_id=f"customer-{i}",
            )

            try:
                response = client.post(
                    "/predict",
                    json=payload,
                )

                response.raise_for_status()

                counts[response.json()["model_version"]] += 1

            except httpx.HTTPError:
                errors += 1

            time.sleep(
                max(
                    0.0,
                    1 / args.rate - (time.perf_counter() - started),
                )
            )

    print("Customers:", args.customers)
    print("Errors:", errors)

    for version, count in counts.items():
        print(f"{version}: {count} " f"({count / args.customers:.2%})")


if __name__ == "__main__":
    main()
