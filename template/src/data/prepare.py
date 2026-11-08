from __future__ import annotations

from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

from src.config import load_params, resolve
from src.logging_setup import setup_logging

log = setup_logging()


def clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    missing = df["total_charges"].isna()
    df.loc[missing, "total_charges"] = df.loc[missing, "monthly_charges"] * df.loc[missing, "tenure_months"]
    return df


def main() -> None:
    params = load_params()
    data = params["data"]
    df = clean(pd.read_csv(resolve(data["raw_path"])))
    train_val, test = train_test_split(
        df, test_size=data["test_size"], random_state=params["seed"], stratify=df["churn"]
    )
    val_ratio = data["val_size"] / (1 - data["test_size"])
    train, val = train_test_split(
        train_val, test_size=val_ratio, random_state=params["seed"], stratify=train_val["churn"]
    )
    out = resolve(data["processed_dir"])
    Path(out).mkdir(parents=True, exist_ok=True)
    for name, part in (("train", train), ("val", val), ("test", test)):
        part.to_csv(Path(out) / f"{name}.csv", index=False)
        log.info("%s: %d строк, churn=%.3f", name, len(part), part["churn"].mean())


if __name__ == "__main__":
    main()
