from __future__ import annotations

from copy import deepcopy

import pandas as pd
import pytest

from src.config import TARGET, feature_columns, load_params
from src.data import prepare
from src.data.generate import generate
from src.train import build_pipeline


@pytest.fixture(scope="session")
def params():
    return load_params()


@pytest.fixture(scope="session")
def cols(params):
    return feature_columns(params)


@pytest.fixture(scope="session")
def raw_df():
    return generate(n=2000, seed=7)


@pytest.fixture(scope="session")
def prepare_splits(params, raw_df):
    """Запускает реальную подготовку данных во временной папке."""

    def run(directory):
        directory.mkdir(parents=True, exist_ok=True)

        raw_path = directory / "raw.csv"
        processed_dir = directory / "processed"

        raw_df.to_csv(raw_path, index=False)

        config = deepcopy(params)
        config["data"]["raw_path"] = str(raw_path)
        config["data"]["processed_dir"] = str(processed_dir)

        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setattr(
                prepare,
                "load_params",
                lambda: config,
            )
            prepare.main()

        return {name: pd.read_csv(processed_dir / f"{name}.csv") for name in ("train", "val", "test")}

    return run


@pytest.fixture(scope="session")
def prepared_splits(tmp_path_factory, prepare_splits):
    directory = tmp_path_factory.mktemp("prepared_data")
    return prepare_splits(directory)


@pytest.fixture(scope="session")
def trained_pipeline(params, prepared_splits, cols):
    """Обучает тестовую модель один раз за сессию pytest."""
    train = prepared_splits["train"]

    pipe = build_pipeline(params)
    pipe.fit(train[cols], train[TARGET])

    return pipe


@pytest.fixture(scope="session")
def heldout_df(prepared_splits):
    """Независимые данные для проверки качества модели."""
    return prepared_splits["test"]
