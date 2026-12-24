from __future__ import annotations

import json
import os
import socket
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import joblib

from src.config import feature_columns, load_params, resolve
from src.logging_setup import setup_logging

log = setup_logging()


class SignatureMismatchError(RuntimeError):
    """Raised when the registered model expects different input features."""


class ModelHolder:
    def __init__(self) -> None:
        self.model: Any | None = None
        self.version = "not-loaded"
        self._details: dict[str, Any] = {}

    @property
    def loaded(self) -> bool:
        return self.model is not None

    def load(self) -> None:
        self.model = None
        self.version = "not-loaded"
        self._details = {}

        params = load_params()

        registry_enabled = (
            params["mlflow"]["enabled"] and os.getenv("MLFLOW_ENABLED", "true").lower() == "true"
        )

        if registry_enabled and self._try_registry(params):
            return

        self._load_local(params)

    def load_registry_alias(self, alias: str) -> None:
        self.model = None
        self.version = "not-loaded"
        self._details = {}

        params = load_params()

        registry_enabled = (
            params["mlflow"]["enabled"] and os.getenv("MLFLOW_ENABLED", "true").lower() == "true"
        )

        if not registry_enabled:
            raise RuntimeError("MLflow Registry is disabled")

        params["service"]["model_alias"] = alias

        if not self._try_registry(params):
            raise RuntimeError(f"Cannot load model alias: {alias}")

    def _try_registry(self, params: dict[str, Any]) -> bool:
        try:
            cfg = params["mlflow"]
            tracking_uri = cfg["tracking_uri"]
            self._check_registry_server(tracking_uri)

            import mlflow
            import mlflow.sklearn
            from mlflow import MlflowClient

            mlflow.set_tracking_uri(tracking_uri)
            name = cfg["registered_model_name"]
            alias = params["service"]["model_alias"]

            client = MlflowClient(tracking_uri=tracking_uri)
            model_version = client.get_model_version_by_alias(name, alias)

            model_uri = f"models:/{name}/{model_version.version}"

            self.check_signature(model_uri)
            model = mlflow.sklearn.load_model(model_uri)

            run = client.get_run(model_version.run_id)

            registered_at = datetime.fromtimestamp(
                model_version.creation_timestamp / 1000,
                tz=timezone.utc,
            ).isoformat()
            git_sha = run.data.tags.get("git_sha", "unknown")
            self.version = f"registry:{name}/{model_version.version}"
            self._details = {
                "version": str(model_version.version),
                "registered_at": registered_at,
                "git_sha": git_sha,
                "alias": alias,
            }
            self.model = model
            return True
        except SignatureMismatchError:
            raise
        except Exception as exc:
            log.warning("MLflow Registry недоступен (%s), берём локальный файл", exc)
            return False

    @staticmethod
    def _check_registry_server(tracking_uri: str) -> None:
        """Fail fast when the tracking server is down instead of waiting for HTTP retries."""
        parsed = urlparse(tracking_uri)
        if parsed.scheme not in {"http", "https"} or parsed.hostname is None:
            return
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            with socket.create_connection((parsed.hostname, port), timeout=1):
                pass
        except OSError as exc:
            raise ConnectionError(f"MLflow server недоступен: {tracking_uri}") from exc

    def check_signature(self, model_uri: str) -> None:
        import mlflow

        signature = mlflow.models.get_model_info(model_uri).signature
        if signature is None:
            log.warning("у модели нет сигнатуры — обучите с input_example")
            return

        expected = set(feature_columns(load_params()))
        actual = {column.name for column in signature.inputs.inputs}
        if actual != expected:
            raise SignatureMismatchError(
                "сигнатура модели разошлась с конфигом: "
                f"лишние признаки {actual - expected}, "
                f"недостающие признаки {expected - actual}"
            )

    def _load_local(self, params: dict[str, Any]) -> None:
        model_path = resolve(params["service"]["model_path"])
        self.model = joblib.load(model_path)
        meta_path = resolve("models/model_meta.json")
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            metadata = {}

        git_sha = metadata.get("git_sha", "unknown")
        self.version = f"local:{git_sha}"
        self._details = {
            "version": "local",
            "registered_at": None,
            "git_sha": git_sha,
        }
        log.warning("модель загружена из локального файла: %s", model_path)

    def get_details(self) -> dict[str, Any]:
        """Return details for the currently loaded model version."""
        return dict(self._details)


holder = ModelHolder()
