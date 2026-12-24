from copy import deepcopy

from src.flows.canary import (
    calculate_p95,
    compare_variants,
)

CONFIG = {
    "canary_min_predictions": 50,
    "canary_max_error_rate": 0.05,
    "canary_max_p95_seconds": 0.5,
}

METRICS = {
    "champion": {
        "requests": 950,
        "error_rate": 0.0,
        "p95_seconds": 0.03,
    },
    "canary": {
        "requests": 50,
        "error_rate": 0.0,
        "p95_seconds": 0.03,
    },
}


def test_healthy_canary():
    assert compare_variants(METRICS, CONFIG)


def test_canary_high_error_rate():
    metrics = deepcopy(METRICS)
    metrics["canary"]["error_rate"] = 0.1

    assert not compare_variants(metrics, CONFIG)


def test_canary_high_latency():
    metrics = deepcopy(METRICS)
    metrics["canary"]["p95_seconds"] = 0.8

    assert not compare_variants(metrics, CONFIG)


def test_canary_insufficient_traffic():
    metrics = deepcopy(METRICS)
    metrics["canary"]["requests"] = 10

    assert not compare_variants(metrics, CONFIG)


def test_canary_missing_latency():
    metrics = deepcopy(METRICS)
    metrics["canary"]["p95_seconds"] = None

    assert not compare_variants(metrics, CONFIG)


def test_p95_calculation():
    buckets = {
        0.05: 90,
        0.1: 100,
        float("inf"): 100,
    }

    assert abs(calculate_p95(buckets) - 0.075) < 1e-9
