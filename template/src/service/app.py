from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from threading import Lock

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.config import feature_columns, load_params
from src.logging_setup import request_id_context, setup_logging
from src.service.metrics import (
    LATENCY,
    MODEL_LOADED,
    PREDICTION_ENDPOINTS,
    PROBA,
    REQUESTS,
)
from src.service.model_loader import ModelHolder
from src.service.schemas import (
    BatchPrediction,
    BatchRequest,
    Customer,
    Explanation,
    FeatureContribution,
    HealthResponse,
    Prediction,
    VersionResponse,
)

log = setup_logging()


@dataclass(frozen=True)
class Runtime:
    holder: ModelHolder
    columns: list[str]
    threshold: float


def load_runtime() -> Runtime:
    params = load_params()

    holder = ModelHolder()
    holder.load()

    if not holder.loaded:
        raise RuntimeError("Модель не загружена")

    return Runtime(
        holder=holder,
        columns=feature_columns(params),
        threshold=float(params["evaluate"]["threshold"]),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.runtime = None
    app.state.reload_lock = Lock()
    MODEL_LOADED.set(0)

    try:
        app.state.runtime = load_runtime()
        MODEL_LOADED.set(1)

        log.info(
            "Сервис готов. Модель: %s",
            app.state.runtime.holder.version,
        )
    except Exception:
        MODEL_LOADED.set(0)
        log.exception("Не удалось загрузить модель")

    try:
        yield
    finally:
        app.state.runtime = None
        MODEL_LOADED.set(0)
        log.info("Сервис остановлен")


app = FastAPI(
    title="Churn Prediction Service",
    description="REST API для прогнозирования оттока клиентов",
    version="1.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def request_logging(request: Request, call_next):
    supplied_id = request.headers.get("X-Request-ID")

    if supplied_id and len(supplied_id) <= 128 and supplied_id.isascii() and supplied_id.isprintable():
        request_id = supplied_id
    else:
        request_id = str(uuid.uuid4())

    token = request_id_context.set(request_id)
    started = time.perf_counter()

    endpoint = PREDICTION_ENDPOINTS.get(request.url.path) if request.method == "POST" else None
    status_code = 500

    try:
        try:
            response = await call_next(request)
        except Exception:
            log.exception("Ошибка обработки запроса")
            response = JSONResponse(
                status_code=500,
                content={"detail": "Внутренняя ошибка сервиса"},
            )

        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id

        elapsed_ms = (time.perf_counter() - started) * 1000

        log.info(
            "%s %s status=%s duration_ms=%.3f",
            request.method,
            request.url.path,
            status_code,
            elapsed_ms,
        )

        return response

    finally:
        if endpoint is not None:
            status = "ok" if 200 <= status_code < 300 else "error"

            REQUESTS.labels(endpoint, status).inc()
            LATENCY.labels(endpoint).observe(time.perf_counter() - started)

        request_id_context.reset(token)


def require_runtime(request: Request) -> Runtime:
    runtime = request.app.state.runtime

    if runtime is None:
        raise HTTPException(
            status_code=503,
            detail="Модель не загружена",
        )

    return runtime


def make_dataframe(
    customers: list[Customer],
    runtime: Runtime,
) -> pd.DataFrame:
    df = pd.DataFrame([customer.model_dump() for customer in customers])

    df["total_charges"] = pd.to_numeric(
        df["total_charges"],
        errors="raise",
    ).astype(float)

    return df[runtime.columns]


def make_prediction(
    probability: float,
    runtime: Runtime,
) -> Prediction:
    result = Prediction(
        churn_probability=round(probability, 6),
        churn=int(probability >= runtime.threshold),
        threshold=runtime.threshold,
        model_version=runtime.holder.version,
    )

    PROBA.observe(result.churn_probability)

    return result


@app.get("/metrics", tags=["service"])
def metrics() -> Response:
    return Response(
        content=generate_latest(),
        headers={"Content-Type": CONTENT_TYPE_LATEST},
    )


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["service"],
)
def health(request: Request) -> HealthResponse:
    runtime = request.app.state.runtime

    return HealthResponse(
        status="ok" if runtime is not None else "degraded",
        model_loaded=runtime is not None,
        model_version=(runtime.holder.version if runtime is not None else "not-loaded"),
    )


@app.get(
    "/version",
    response_model=VersionResponse,
    tags=["service"],
)
def version(request: Request) -> VersionResponse:
    runtime = request.app.state.runtime

    return VersionResponse(
        service_version=request.app.version,
        model_version=(runtime.holder.version if runtime is not None else "not-loaded"),
    )


@app.post(
    "/predict",
    response_model=Prediction,
    tags=["inference"],
)
def predict(
    customer: Customer,
    request: Request,
) -> Prediction:
    runtime = require_runtime(request)
    df = make_dataframe([customer], runtime)

    probability = float(runtime.holder.model.predict_proba(df)[0, 1])

    return make_prediction(probability, runtime)


@app.post(
    "/predict/batch",
    response_model=BatchPrediction,
    tags=["inference"],
)
def predict_batch(
    batch: BatchRequest,
    request: Request,
) -> BatchPrediction:
    runtime = require_runtime(request)
    df = make_dataframe(batch.items, runtime)

    probabilities = runtime.holder.model.predict_proba(df)[:, 1]

    predictions = [make_prediction(float(probability), runtime) for probability in probabilities]

    return BatchPrediction(
        predictions=predictions,
        count=len(predictions),
    )


@app.post(
    "/explain",
    response_model=Explanation,
    tags=["inference"],
)
def explain(
    customer: Customer,
    request: Request,
) -> Explanation:
    runtime = require_runtime(request)
    pipeline = runtime.holder.model

    df = make_dataframe([customer], runtime)

    preprocessor = pipeline.named_steps["preprocess"]
    estimator = pipeline.named_steps["model"]

    names = preprocessor.get_feature_names_out()

    if hasattr(estimator, "coef_"):
        transformed = np.asarray(preprocessor.transform(df))[0]

        coefficients = np.asarray(estimator.coef_)[0]

        contributions = coefficients * transformed
        method = "linear_contribution"

        description = (
            "Индивидуальные вклады преобразованных признаков "
            "в логарифм отношения шансов оттока. "
            "Они не являются изменениями вероятности."
        )

    elif hasattr(estimator, "feature_importances_"):
        contributions = estimator.feature_importances_
        method = "global_importance"

        description = (
            "Глобальная важность признаков модели. "
            "Это не индивидуальное объяснение "
            "предсказания конкретного клиента."
        )

    else:
        raise HTTPException(
            status_code=501,
            detail="Модель не поддерживает объяснение",
        )

    indices = np.argsort(np.abs(contributions))[::-1][:5]

    top_features = [
        FeatureContribution(
            feature=str(names[index]),
            contribution=round(
                float(contributions[index]),
                6,
            ),
        )
        for index in indices
    ]

    return Explanation(
        method=method,
        top_features=top_features,
        model_version=runtime.holder.version,
        description=description,
    )


@app.post(
    "/reload",
    response_model=HealthResponse,
    tags=["service"],
)
def reload_model(request: Request) -> HealthResponse:
    with request.app.state.reload_lock:
        try:
            candidate = load_runtime()
        except Exception as exc:
            log.exception("Не удалось перезагрузить модель")
            MODEL_LOADED.set(1 if request.app.state.runtime is not None else 0)

            raise HTTPException(
                status_code=503,
                detail="Не удалось перезагрузить модель",
            ) from exc

        request.app.state.runtime = candidate
        MODEL_LOADED.set(1)

        log.info(
            "Модель перезагружена: %s",
            candidate.holder.version,
        )

        return HealthResponse(
            status="ok",
            model_loaded=True,
            model_version=candidate.holder.version,
        )
