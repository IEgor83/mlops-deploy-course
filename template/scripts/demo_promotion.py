import httpx
import mlflow
import mlflow.sklearn
import pandas as pd
from mlflow import MlflowClient
from sklearn.dummy import DummyClassifier

from src.config import (
    TARGET,
    feature_columns,
    load_params,
    resolve,
)
from src.flows.retrain import retrain_flow
from src.train import build_pipeline, git_sha


def main():
    params = load_params()
    cfg = params["mlflow"]

    name = cfg["registered_model_name"]
    tracking_uri = cfg["tracking_uri"]

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(cfg["experiment_name"])

    registry = MlflowClient(tracking_uri=tracking_uri)

    original = str(
        registry.get_model_version_by_alias(
            name,
            "champion",
        ).version
    )

    original_challenger = str(
        registry.get_model_version_by_alias(
            name,
            "challenger",
        ).version
    )

    print("Original champion:", original)

    features = feature_columns(params)

    train = pd.read_csv(resolve("data/processed/train.csv"))

    baseline = build_pipeline(params)

    baseline.set_params(model=DummyClassifier(strategy="prior"))

    baseline.fit(
        train[features],
        train[TARGET],
    )

    with mlflow.start_run(run_name="canary-demo-baseline") as run:
        mlflow.set_tag("git_sha", git_sha())
        mlflow.set_tag("purpose", "controlled-promotion-demo")

        mlflow.sklearn.log_model(
            baseline,
            artifact_path="model",
            input_example=train[features].head(5),
        )

        run_id = run.info.run_id

    version = mlflow.register_model(
        f"runs:/{run_id}/model",
        name,
    )

    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        timeout=120,
        trust_env=False,
    ) as client:
        try:
            registry.set_registered_model_alias(
                name,
                "champion",
                version.version,
            )

            client.post(
                "/reload",
                params={"canary_share": 0},
            ).raise_for_status()

            status = client.get("/canary").json()

            assert status["champion_version"] == (f"registry:{name}/{version.version}")

            print("Temporary baseline:", version.version)

            result = retrain_flow(
                demo_traffic=True,
            )

            print("Flow result:", result)

            assert result == "promoted", "Canary promotion did not pass"

            print(
                "Promoted version:",
                registry.get_model_version_by_alias(
                    name,
                    "champion",
                ).version,
            )

        finally:
            registry.set_registered_model_alias(
                name,
                "champion",
                original,
            )

            registry.set_registered_model_alias(
                name,
                "challenger",
                original_challenger,
            )

            client.post("/canary/disable").raise_for_status()

            response = client.post(
                "/reload",
                params={"canary_share": 0},
            )

            response.raise_for_status()

            assert response.json()["model_version"] == (f"registry:{name}/{original}")

            print("Original champion restored:", original)


if __name__ == "__main__":
    main()
