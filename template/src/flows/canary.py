from __future__ import annotations

import json
import time

import httpx
from mlflow import MlflowClient
from prefect import get_run_logger, task
from prometheus_client.parser import (
    text_string_to_metric_families,
)

from src.config import load_params, resolve
from src.retraining.registry import (
    register_candidate,
    set_challenger,
)


def read_metrics(client: httpx.Client) -> dict:
    response = client.get("/metrics")
    response.raise_for_status()

    result = {
        variant: {
            "ok": 0.0,
            "error": 0.0,
            "buckets": {},
        }
        for variant in ("champion", "canary")
    }

    process_start = None

    for family in text_string_to_metric_families(response.text):
        for sample in family.samples:
            if sample.name == "process_start_time_seconds":
                process_start = sample.value

            labels = sample.labels

            if labels.get("endpoint") != "predict":
                continue

            variant = labels.get("model_variant")

            if variant not in result:
                continue

            if sample.name == ("prediction_variant_requests_total"):
                status = labels.get("status")

                if status in ("ok", "error"):
                    result[variant][status] = sample.value

            elif sample.name == ("prediction_variant_latency_seconds_bucket"):
                result[variant]["buckets"][float(labels["le"])] = sample.value

    return {
        "process_start": process_start,
        "variants": result,
    }


def calculate_p95(buckets: dict) -> float | None:
    total = buckets.get(float("inf"), 0)

    if total <= 0:
        return None

    target = total * 0.95

    previous_limit = 0.0
    previous_count = 0.0

    for limit, count in sorted(buckets.items()):
        if count >= target:
            if limit == float("inf"):
                return None

            if count == previous_count:
                return float(limit)

            fraction = (target - previous_count) / (count - previous_count)

            return float(previous_limit + fraction * (limit - previous_limit))

        previous_limit = limit
        previous_count = count

    return None


def calculate_window(
    before: dict,
    after: dict,
) -> dict:
    if before["process_start"] != after["process_start"]:
        raise RuntimeError("API restarted during canary observation")

    result = {}

    for variant in ("champion", "canary"):
        start = before["variants"][variant]
        end = after["variants"][variant]

        ok = end["ok"] - start["ok"]
        errors = end["error"] - start["error"]

        buckets = {limit: value - start["buckets"].get(limit, 0) for limit, value in end["buckets"].items()}

        if ok < 0 or errors < 0 or any(value < 0 for value in buckets.values()):
            raise RuntimeError("Metrics counters were reset")

        total = ok + errors

        result[variant] = {
            "requests": int(total),
            "errors": int(errors),
            "error_rate": errors / total if total else None,
            "p95_seconds": calculate_p95(buckets),
        }

    return result


def compare_variants(metrics: dict, cfg: dict) -> bool:
    champion = metrics["champion"]
    canary = metrics["canary"]

    for variant in (champion, canary):
        if variant["requests"] < cfg["canary_min_predictions"]:
            return False

        if variant["p95_seconds"] is None:
            return False

        if variant["error_rate"] is None:
            return False

    error_limit = min(
        cfg["canary_max_error_rate"],
        champion["error_rate"] + 0.01,
    )

    latency_limit = min(
        cfg["canary_max_p95_seconds"],
        max(
            champion["p95_seconds"] * 1.25,
            champion["p95_seconds"] + 0.02,
        ),
    )

    return canary["error_rate"] <= error_limit and canary["p95_seconds"] <= latency_limit


def send_demo_traffic(
    client: httpx.Client,
    duration: int,
) -> None:
    log = get_run_logger()

    customer = json.loads(resolve("examples/request.json").read_text(encoding="utf-8-sig"))

    deadline = time.monotonic() + duration

    index = 0
    errors = 0

    while time.monotonic() < deadline:
        started = time.monotonic()

        payload = dict(
            customer,
            customer_id=f"canary-demo-{index}",
        )

        response = client.post(
            "/predict",
            json=payload,
        )

        if response.status_code != 200:
            errors += 1

        index += 1

        time.sleep(
            max(
                0.0,
                0.05 - (time.monotonic() - started),
            )
        )

    log.info(
        "Demo traffic: requests=%s; errors=%s",
        index,
        errors,
    )


@task
def promote_and_reload(
    expected_champion: str,
    service_url: str,
    demo_traffic: bool = False,
) -> bool:
    log = get_run_logger()

    params = load_params()
    cfg = params["retraining"]
    mlflow_cfg = params["mlflow"]

    name = mlflow_cfg["registered_model_name"]

    registry = MlflowClient(tracking_uri=mlflow_cfg["tracking_uri"])

    old_version = str(
        registry.get_model_version_by_alias(
            name,
            "champion",
        ).version
    )

    if old_version != expected_champion:
        raise RuntimeError("Champion changed after offline evaluation")

    duration = int(cfg["canary_duration_seconds"])
    share = float(cfg["canary_share"])

    with httpx.Client(
        base_url=service_url,
        timeout=120,
        trust_env=False,
    ) as client:
        response = client.get("/canary")
        response.raise_for_status()

        status = response.json()

        if status["canary_share"] != 0:
            raise RuntimeError("Another canary deployment is active")

        if status["champion_version"] != (f"registry:{name}/{old_version}"):
            raise RuntimeError("API and Registry champion versions differ")

        candidate_version = register_candidate()

        set_challenger(candidate_version)

        log.info(
            "Challenger registered: version=%s",
            candidate_version,
        )

        canary_active = True

        try:
            response = client.post(
                "/reload",
                params={"canary_share": share},
            )

            response.raise_for_status()

            response = client.get("/canary")
            response.raise_for_status()

            status = response.json()

            if (
                status["canary_share"] != share
                or status["champion_version"] != f"registry:{name}/{old_version}"
                or status["challenger_version"] != f"registry:{name}/{candidate_version}"
            ):
                raise RuntimeError("Unexpected canary configuration")

            log.info(
                "Canary enabled: share=%.2f; duration=%ss",
                share,
                duration,
            )

            before = read_metrics(client)

            if demo_traffic:
                send_demo_traffic(client, duration)
            else:
                time.sleep(duration)

            after = read_metrics(client)

            metrics = calculate_window(before, after)

            healthy = compare_variants(metrics, cfg)

            report = {
                "champion_version": old_version,
                "challenger_version": candidate_version,
                "canary_share": share,
                "duration_seconds": duration,
                "metrics": metrics,
                "canary_passed": healthy,
            }

            resolve("reports/canary_metrics.json").write_text(
                json.dumps(report, indent=2) + "\n",
                encoding="utf-8",
            )

            log.info(
                "Canary metrics: %s",
                metrics,
            )

            client.post("/canary/disable").raise_for_status()

            canary_active = False

            if not healthy:
                log.warning("Canary rejected: champion unchanged")
                return False

            current_version = str(
                registry.get_model_version_by_alias(
                    name,
                    "champion",
                ).version
            )

            if current_version != old_version:
                raise RuntimeError("Champion changed during canary")

            try:
                registry.set_registered_model_alias(
                    name,
                    "champion",
                    candidate_version,
                )

                response = client.post(
                    "/reload",
                    params={"canary_share": 0},
                )

                response.raise_for_status()

                if response.json()["model_version"] != (f"registry:{name}/{candidate_version}"):
                    raise RuntimeError("Promoted model was not loaded")

            except Exception as exc:
                registry.set_registered_model_alias(
                    name,
                    "champion",
                    old_version,
                )

                response = client.post(
                    "/reload",
                    params={"canary_share": 0},
                )

                response.raise_for_status()

                if response.json()["model_version"] != (f"registry:{name}/{old_version}"):
                    raise RuntimeError("Rollback model was not loaded") from exc

                log.exception("Promotion failed; old champion restored")

                raise

            log.info(
                "Promotion successful: %s -> %s",
                old_version,
                candidate_version,
            )

            return True

        finally:
            if canary_active:
                client.post("/canary/disable").raise_for_status()
