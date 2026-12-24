from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
import numpy as np


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--batch-size",
        type=int,
        choices=[1, 100],
        required=True,
    )
    parser.add_argument(
        "--customers",
        type=int,
        default=5000,
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=50,
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )

    args = parser.parse_args()

    if args.customers <= 0 or args.rate < 0:
        parser.error("Invalid customers or rate")

    root = Path(__file__).resolve().parents[1]

    customer = json.loads((root / "examples/request.json").read_text(encoding="utf-8"))

    endpoint = "/predict" if args.batch_size == 1 else "/predict/batch"

    latencies = []
    processed = 0

    with httpx.Client(
        base_url=args.base_url,
        timeout=30.0,
        trust_env=False,
    ) as client:
        health = client.get("/health")
        health.raise_for_status()

        if not health.json()["model_loaded"]:
            raise RuntimeError("Model is not loaded")

        started = time.perf_counter()

        while processed < args.customers:
            size = min(
                args.batch_size,
                args.customers - processed,
            )

            if args.rate > 0:
                scheduled = started + processed / args.rate

                time.sleep(max(0, scheduled - time.perf_counter()))

            payload = customer if size == 1 and args.batch_size == 1 else {"items": [customer] * size}

            request_started = time.perf_counter()

            response = client.post(
                endpoint,
                json=payload,
            )
            response.raise_for_status()

            elapsed_ms = (time.perf_counter() - request_started) * 1000

            latencies.append(elapsed_ms)

            if args.batch_size > 1:
                assert response.json()["count"] == size

            processed += size

        elapsed = time.perf_counter() - started

    result = {
        "endpoint": endpoint,
        "batch_size": args.batch_size,
        "customers": processed,
        "requests": len(latencies),
        "elapsed_seconds": elapsed,
        "customers_per_second": processed / elapsed,
        "requests_per_second": len(latencies) / elapsed,
        "total_request_seconds": sum(latencies) / 1000,
        "latency_mean_ms": float(np.mean(latencies)),
        "latency_p50_ms": float(np.percentile(latencies, 50)),
        "latency_p95_ms": float(np.percentile(latencies, 95)),
        "latency_p99_ms": float(np.percentile(latencies, 99)),
    }

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
