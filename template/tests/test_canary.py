from collections import Counter

import pytest
from fastapi.testclient import TestClient

from src.service.app import app
from src.service.canary import pick_model
from src.service.model_loader import ModelHolder
from src.service.schemas import CUSTOMER_EXAMPLE


def test_disabled_canary():
    assert pick_model("customer-1", 0.0) == "champion"


def test_customer_without_id():
    assert pick_model(None, 0.05) == "champion"


def test_stable_routing():
    variant = pick_model("customer-42", 0.05)

    for _ in range(100):
        assert pick_model("customer-42", 0.05) == variant


def test_five_percent_distribution():
    counts = Counter(pick_model(f"customer-{i}", 0.05) for i in range(10000))

    share = counts["canary"] / 10000

    assert 0.04 <= share <= 0.06


@pytest.fixture
def canary_client(monkeypatch, trained_pipeline):
    def fake_load(self):
        self.model = trained_pipeline
        self.version = "registry:churn-classifier/1"

    def fake_alias(self, alias):
        self.model = trained_pipeline

        version = 1 if alias == "champion" else 2

        self.version = f"registry:churn-classifier/{version}"

    monkeypatch.setattr(ModelHolder, "load", fake_load)

    monkeypatch.setattr(
        ModelHolder,
        "load_registry_alias",
        fake_alias,
    )

    monkeypatch.setenv("CANARY_SHARE", "0")

    with TestClient(app) as client:
        yield client


def test_enable_and_disable_canary(canary_client):
    response = canary_client.post("/reload?canary_share=0.05")

    assert response.status_code == 200

    status = canary_client.get("/canary").json()

    assert status["canary_share"] == 0.05
    assert status["champion_version"].endswith("/1")
    assert status["challenger_version"].endswith("/2")

    customer_id = next(f"customer-{i}" for i in range(1000) if pick_model(f"customer-{i}", 0.05) == "canary")

    customer = dict(
        CUSTOMER_EXAMPLE,
        customer_id=customer_id,
    )

    prediction = canary_client.post(
        "/predict",
        json=customer,
    ).json()

    assert prediction["model_version"].endswith("/2")

    response = canary_client.post("/canary/disable")

    assert response.status_code == 200
    assert response.json()["canary_share"] == 0.0

    prediction = canary_client.post(
        "/predict",
        json=customer,
    ).json()

    assert prediction["model_version"].endswith("/1")


def test_batch_routing(canary_client):
    response = canary_client.post("/reload?canary_share=0.05")

    assert response.status_code == 200

    customers = [
        dict(
            CUSTOMER_EXAMPLE,
            customer_id=f"customer-{i}",
        )
        for i in range(100)
    ]

    response = canary_client.post(
        "/predict/batch",
        json={"items": customers},
    )

    assert response.status_code == 200

    predictions = response.json()["predictions"]

    assert len(predictions) == 100

    for customer, prediction in zip(
        customers,
        predictions,
        strict=True,
    ):
        variant = pick_model(
            customer["customer_id"],
            0.05,
        )

        expected = "/2" if variant == "canary" else "/1"

        assert prediction["model_version"].endswith(expected)


def test_failed_canary_reload(
    canary_client,
    monkeypatch,
):
    def failed_alias(self, alias):
        raise RuntimeError("Registry unavailable")

    monkeypatch.setattr(
        ModelHolder,
        "load_registry_alias",
        failed_alias,
    )

    response = canary_client.post("/reload?canary_share=0.05")

    assert response.status_code == 503

    status = canary_client.get("/canary").json()

    assert status["canary_share"] == 0.0
    assert status["champion_version"].endswith("/1")


def test_variant_metrics(canary_client):
    canary_client.post(
        "/predict",
        json=CUSTOMER_EXAMPLE,
    )

    metrics = canary_client.get("/metrics").text

    assert "prediction_variant_requests_total" in metrics
    assert "prediction_variant_latency_seconds_bucket" in metrics
    assert "prediction_variant_probability_bucket" in metrics
