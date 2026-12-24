from __future__ import annotations

from copy import deepcopy
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from src.config import TARGET
from src.service.app import app
from src.service.model_loader import ModelHolder
from src.service.schemas import CUSTOMER_EXAMPLE
from src.train import build_pipeline

VALID = CUSTOMER_EXAMPLE.copy()


@pytest.fixture
def client(monkeypatch, trained_pipeline):
    """API использует тестовую модель без MLflow и DVC."""

    def fake_load(self):
        self.model = trained_pipeline
        self.version = "test:fixture"

    monkeypatch.setattr(ModelHolder, "load", fake_load)

    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "model_loaded": True,
        "model_version": "test:fixture",
    }


def test_predict_returns_valid_probability(client):
    response = client.post("/predict", json=VALID)

    assert response.status_code == 200

    body = response.json()

    assert 0.0 <= body["churn_probability"] <= 1.0
    assert body["churn"] in (0, 1)
    assert 0.0 <= body["threshold"] <= 1.0
    assert body["model_version"] == "test:fixture"


def test_missing_field_returns_422(client):
    payload = VALID.copy()
    del payload["monthly_charges"]

    response = client.post("/predict", json=payload)

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tenure_months", -5),
        ("monthly_charges", 1001),
        ("num_support_calls", -1),
        ("has_tech_support", 2),
    ],
)
def test_invalid_range_returns_422(
    client,
    field,
    value,
):
    payload = dict(VALID, **{field: value})

    response = client.post("/predict", json=payload)

    assert response.status_code == 422


def test_unknown_category_returns_422(client):
    payload = dict(
        VALID,
        contract_type="lifetime",
    )

    response = client.post("/predict", json=payload)

    assert response.status_code == 422


def test_unexpected_field_returns_422(client):
    payload = dict(VALID, unknown_field=123)

    response = client.post("/predict", json=payload)

    assert response.status_code == 422


@pytest.mark.parametrize("include_null", [True, False])
def test_optional_total_charges(client, include_null):
    payload = VALID.copy()

    if include_null:
        payload["total_charges"] = None
    else:
        del payload["total_charges"]

    response = client.post("/predict", json=payload)

    assert response.status_code == 200


def test_batch_matches_single_prediction(client):
    single = client.post("/predict", json=VALID)

    response = client.post(
        "/predict/batch",
        json={"items": [VALID, VALID]},
    )

    assert response.status_code == 200

    result = response.json()

    assert result["count"] == 2

    assert result["predictions"] == [
        single.json(),
        single.json(),
    ]


def test_empty_batch_returns_422(client):
    response = client.post(
        "/predict/batch",
        json={"items": []},
    )

    assert response.status_code == 422


def test_oversized_batch_returns_422(client):
    response = client.post(
        "/predict/batch",
        json={"items": [VALID] * 1001},
    )

    assert response.status_code == 422


def test_explain_returns_top_five(client):
    response = client.post("/explain", json=VALID)

    assert response.status_code == 200

    body = response.json()

    assert body["method"] == "linear_contribution"
    assert body["model_version"] == "test:fixture"
    assert len(body["top_features"]) == 5

    values = [abs(item["contribution"]) for item in body["top_features"]]

    assert values == sorted(values, reverse=True)


def test_tree_explanation(
    monkeypatch,
    params,
    prepared_splits,
    cols,
):
    tree_params = deepcopy(params)

    tree_params["train"]["model"] = "random_forest"
    tree_params["train"]["random_forest"]["n_estimators"] = 20

    train = prepared_splits["train"]

    model = build_pipeline(tree_params)
    model.fit(train[cols], train[TARGET])

    def fake_load(self):
        self.model = model
        self.version = "test:tree"

    monkeypatch.setattr(ModelHolder, "load", fake_load)

    with TestClient(app) as test_client:
        response = test_client.post("/explain", json=VALID)

    assert response.status_code == 200

    assert response.json()["method"] == "global_importance"
    assert len(response.json()["top_features"]) == 5


def test_request_id_is_preserved(client):
    request_id = "lesson10-test-001"

    response = client.post(
        "/predict",
        json=VALID,
        headers={"X-Request-ID": request_id},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == request_id


def test_request_id_is_generated(client):
    response = client.get("/health")

    assert response.status_code == 200

    UUID(response.headers["X-Request-ID"])


def test_request_id_on_validation_error(client):
    response = client.post(
        "/predict",
        json={},
        headers={"X-Request-ID": "validation-error"},
    )

    assert response.status_code == 422

    assert response.headers["X-Request-ID"] == "validation-error"


def test_unloaded_model_returns_503(monkeypatch):
    def failed_load(self):
        raise RuntimeError("Test loading failure")

    monkeypatch.setattr(ModelHolder, "load", failed_load)

    with TestClient(app) as test_client:
        health = test_client.get("/health")

        assert health.status_code == 200
        assert health.json()["model_loaded"] is False
        assert health.json()["status"] == "degraded"

        assert test_client.post("/predict", json=VALID).status_code == 503

        assert (
            test_client.post(
                "/predict/batch",
                json={"items": [VALID]},
            ).status_code
            == 503
        )

        assert test_client.post("/explain", json=VALID).status_code == 503


def test_reload_model(client, monkeypatch, trained_pipeline):
    def reload_success(self):
        self.model = trained_pipeline
        self.version = "test:reloaded"

    monkeypatch.setattr(
        ModelHolder,
        "load",
        reload_success,
    )

    response = client.post("/reload")

    assert response.status_code == 200
    assert response.json()["model_version"] == "test:reloaded"

    result = client.post("/predict", json=VALID)

    assert result.json()["model_version"] == "test:reloaded"


def test_failed_reload_preserves_model(client, monkeypatch):
    def reload_failure(self):
        raise RuntimeError("Test reload failure")

    monkeypatch.setattr(
        ModelHolder,
        "load",
        reload_failure,
    )

    response = client.post("/reload")

    assert response.status_code == 503

    result = client.post("/predict", json=VALID)

    assert result.status_code == 200
    assert result.json()["model_version"] == "test:fixture"


def test_model_loaded_once(monkeypatch, trained_pipeline):
    calls = []

    def fake_load(self):
        calls.append(1)
        self.model = trained_pipeline
        self.version = "test:fixture"

    monkeypatch.setattr(ModelHolder, "load", fake_load)

    with TestClient(app) as test_client:
        for _ in range(3):
            response = test_client.post(
                "/predict",
                json=VALID,
            )

            assert response.status_code == 200

    assert len(calls) == 1


def test_swagger_and_openapi(client):
    assert client.get("/docs").status_code == 200

    response = client.get("/openapi.json")

    assert response.status_code == 200

    schema = response.json()

    assert "/predict" in schema["paths"]
    assert "/predict/batch" in schema["paths"]
    assert "/explain" in schema["paths"]
    assert "/reload" in schema["paths"]

    assert schema["components"]["schemas"]["Customer"]["examples"]


def test_version_endpoint(client):
    response = client.get("/version")

    assert response.status_code == 200
    assert response.json() == {
        "service_version": "1.2.0",
        "model_version": "test:fixture",
    }


def test_version_without_loaded_model(monkeypatch):
    def failed_load(self):
        raise RuntimeError("Test loading failure")

    monkeypatch.setattr(ModelHolder, "load", failed_load)

    with TestClient(app) as test_client:
        response = test_client.get("/version")

        assert response.status_code == 200
        assert response.json() == {
            "service_version": "1.2.0",
            "model_version": "not-loaded",
        }


def test_openapi_service_version(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["version"] == "1.2.0"


def test_model_version_consistency(client):
    version = client.get("/version").json()
    health = client.get("/health").json()
    prediction = client.post("/predict", json=VALID).json()

    assert version["model_version"] == health["model_version"] == prediction["model_version"]


def test_prometheus_metrics(client):
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "model_loaded 1.0" in response.text
    assert "prediction_requests_total" in response.text
    assert "prediction_latency_seconds_bucket" in response.text
    assert "prediction_probability_bucket" in response.text


def test_prediction_metrics_increment(client):
    labels = {"endpoint": "predict", "status": "ok"}

    before = (
        REGISTRY.get_sample_value(
            "prediction_requests_total",
            labels,
        )
        or 0
    )

    response = client.post("/predict", json=VALID)

    assert response.status_code == 200

    after = REGISTRY.get_sample_value(
        "prediction_requests_total",
        labels,
    )

    assert after == before + 1


def test_error_metrics_increment(client):
    labels = {"endpoint": "predict", "status": "error"}

    before = (
        REGISTRY.get_sample_value(
            "prediction_requests_total",
            labels,
        )
        or 0
    )

    response = client.post("/predict", json={})

    assert response.status_code == 422

    after = REGISTRY.get_sample_value(
        "prediction_requests_total",
        labels,
    )

    assert after == before + 1


def test_batch_probability_metrics(client):
    before = REGISTRY.get_sample_value("prediction_probability_count") or 0

    response = client.post(
        "/predict/batch",
        json={"items": [VALID] * 100},
    )

    assert response.status_code == 200

    after = REGISTRY.get_sample_value("prediction_probability_count")

    assert after == before + 100


def test_slo_latency_bucket(client):
    response = client.post("/predict", json=VALID)

    assert response.status_code == 200

    value = REGISTRY.get_sample_value(
        "prediction_latency_seconds_bucket",
        {"endpoint": "predict", "le": "0.3"},
    )

    assert value is not None


def test_model_loaded_metric_on_failure(monkeypatch):
    def failed_load(self):
        raise RuntimeError("Test loading failure")

    monkeypatch.setattr(ModelHolder, "load", failed_load)

    with TestClient(app) as test_client:
        response = test_client.get("/metrics")

        assert response.status_code == 200
        assert "model_loaded 0.0" in response.text
