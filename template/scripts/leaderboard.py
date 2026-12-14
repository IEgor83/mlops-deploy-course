from __future__ import annotations

import sys
from pathlib import Path

import mlflow
import pandas as pd
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_params, resolve  # noqa: E402


def format_params(row: pd.Series) -> str:
    model_name = row.get("params.model", "—")
    prefix = f"params.{model_name}."
    params = [f"{key.removeprefix(prefix)}={value}" for key, value in row.items() if key.startswith(prefix)]
    return ", ".join(params) if params else "—"


def registered_champion_run_id(client: MlflowClient, model_name: str) -> str | None:
    try:
        model = client.get_registered_model(model_name)
    except MlflowException:
        return None
    if not model.latest_versions:
        return None
    latest = max(model.latest_versions, key=lambda version: int(version.version))
    return latest.run_id


def main() -> None:
    params = load_params()
    cfg = params["mlflow"]
    mlflow.set_tracking_uri(cfg["tracking_uri"])
    client = MlflowClient(tracking_uri=cfg["tracking_uri"])
    runs = mlflow.search_runs(
        experiment_names=[cfg["experiment_name"]],
        order_by=["metrics.roc_auc DESC"],
        max_results=5,
    )
    champion_run_id = registered_champion_run_id(client, cfg["registered_model_name"])

    lines = [
        "# MLflow leaderboard",
        "",
        f"Эксперимент: `{cfg['experiment_name']}`. Топ-5 прогонов отсортированы по ROC-AUC.",
        f"Текущий зарегистрированный чемпион: `{cfg['registered_model_name']}`.",
        "",
        "| Чемпион | Run ID | Дата | Модель | Гиперпараметры | ROC-AUC | PR-AUC | git_sha |",
        "|---|---|---|---|---|---:|---:|---|",
    ]
    if runs.empty:
        lines.append("| — | — | — | — | — | — | — | — |")
    else:
        for _, row in runs.iterrows():
            run_id = str(row.get("run_id", "—"))
            start_time = row.get("start_time")
            date = pd.Timestamp(start_time).strftime("%Y-%m-%d %H:%M:%S") if pd.notna(start_time) else "—"
            model = row.get("params.model", "—")
            roc_auc = row.get("metrics.roc_auc")
            pr_auc = row.get("metrics.pr_auc")
            git_sha = row.get("tags.git_sha", "—") or "—"
            champion = "🏆" if run_id == champion_run_id else "—"
            lines.append(
                f"| {champion} | `{run_id}` | {date} | {model} | {format_params(row)} "
                f"| {roc_auc:.5f} | {pr_auc:.5f} | `{git_sha}` |"
            )
    if champion_run_id is None:
        lines.extend(["", "**Нет зарегистрированной версии модели; чемпион пока не назначен.**"])

    report = resolve("reports/LEADERBOARD.md")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Leaderboard сохранён: {report}")


if __name__ == "__main__":
    main()
