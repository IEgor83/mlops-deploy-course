from prometheus_client import Counter, Gauge, Histogram

REQUESTS = Counter(
    "prediction_requests_total",
    "Number of prediction requests",
    ["endpoint", "status"],
)

LATENCY = Histogram(
    "prediction_latency_seconds",
    "Prediction request duration in seconds",
    ["endpoint"],
    buckets=(
        0.005,
        0.01,
        0.025,
        0.05,
        0.1,
        0.25,
        0.3,
        0.5,
        1.0,
        2.5,
        5.0,
    ),
)

PROBA = Histogram(
    "prediction_probability",
    "Distribution of predicted probabilities",
    buckets=[i / 10 for i in range(11)],
)

MODEL_LOADED = Gauge(
    "model_loaded",
    "Whether the model is loaded: 1 or 0",
)

PREDICTION_ENDPOINTS = {
    "/predict": "predict",
    "/predict/batch": "predict_batch",
}

for endpoint in PREDICTION_ENDPOINTS.values():
    REQUESTS.labels(endpoint, "ok")
    REQUESTS.labels(endpoint, "error")
    LATENCY.labels(endpoint)

VARIANT_REQUESTS = Counter(
    "prediction_variant_requests_total",
    "Number of inference operations by model variant",
    ["endpoint", "model_variant", "status"],
)

VARIANT_LATENCY = Histogram(
    "prediction_variant_latency_seconds",
    "Inference duration by model variant",
    ["endpoint", "model_variant"],
    buckets=(
        0.005,
        0.01,
        0.025,
        0.05,
        0.1,
        0.25,
        0.3,
        0.5,
        1.0,
        2.5,
        5.0,
    ),
)

VARIANT_PROBA = Histogram(
    "prediction_variant_probability",
    "Predicted probabilities by model variant",
    ["model_variant"],
    buckets=[i / 10 for i in range(11)],
)

for variant in ("champion", "canary"):
    VARIANT_PROBA.labels(variant)

    for endpoint in PREDICTION_ENDPOINTS.values():
        VARIANT_REQUESTS.labels(endpoint, variant, "ok")
        VARIANT_REQUESTS.labels(endpoint, variant, "error")
        VARIANT_LATENCY.labels(endpoint, variant)
