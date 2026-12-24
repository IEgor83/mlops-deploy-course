
ARG PYTHON_BASE=python@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# ---------- Стадия сборки ----------
FROM ${PYTHON_BASE} AS builder

ARG INSTALL_MLFLOW=false

WORKDIR /build

RUN python -m venv /opt/venv

COPY docker/requirements-service.txt .

RUN if [ "$INSTALL_MLFLOW" = "true" ]; then \
        /opt/venv/bin/pip install \
            --no-cache-dir --no-compile --only-binary=:all: \
            -r requirements-service.txt \
            "mlflow==2.22.5" "SQLAlchemy==2.0.35"; \
    else \
        /opt/venv/bin/pip install \
            --no-cache-dir --no-compile --only-binary=:all: \
            -r requirements-service.txt; \
    fi

RUN find /opt/venv/lib/python3.12/site-packages/numpy \
         /opt/venv/lib/python3.12/site-packages/pandas \
         /opt/venv/lib/python3.12/site-packages/scipy \
         /opt/venv/lib/python3.12/site-packages/sklearn \
         -type d -name tests -prune -exec rm -rf {} + \
    && /opt/venv/bin/python -m pip uninstall -y pip

# ---------- Финальный образ ----------
FROM ${PYTHON_BASE} AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 appuser \
    && useradd --create-home --uid 10001 --gid 10001 appuser

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv

COPY --chown=10001:10001 src/ ./src/
COPY --chown=10001:10001 params.yaml ./params.yaml
COPY --chown=10001:10001 models/model.joblib models/model_meta.json ./models/

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LOG_LEVEL=INFO \
    MLFLOW_ENABLED=false

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import httpx, sys; r = httpx.get('http://127.0.0.1:8000/health', timeout=2); sys.exit(0 if r.status_code == 200 and r.json()['model_loaded'] else 1)"

CMD ["python", "-m", "uvicorn", "src.service.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
