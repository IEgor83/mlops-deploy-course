from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import TARGET, feature_columns
from src.data.generate import generate
from src.data.prepare import clean


def test_schema_is_complete(raw_df, params):
    """Все необходимые признаки и целевая колонка существуют."""
    required = set(feature_columns(params) + [TARGET])
    missing = required - set(raw_df.columns)

    assert not missing, f"Отсутствуют колонки: {missing}"


def test_target_is_not_degenerate(raw_df):
    """Целевая переменная содержит оба класса."""
    assert set(raw_df[TARGET].unique()) == {0, 1}

    rate = raw_df[TARGET].mean()
    assert 0.05 < rate < 0.60, f"Подозрительная доля оттока: {rate:.3f}"


def test_generation_is_reproducible():
    """Одинаковый seed создаёт одинаковые данные."""
    first = generate(n=500, seed=123)
    second = generate(n=500, seed=123)

    pd.testing.assert_frame_equal(first, second)


def test_values_are_in_expected_ranges(raw_df):
    """Числовые признаки находятся в допустимых диапазонах."""
    assert raw_df["tenure_months"].between(1, 72).all()
    assert raw_df["monthly_charges"].between(15, 180).all()
    assert raw_df["num_support_calls"].ge(0).all()


def test_clean_removes_missing_values(raw_df):
    """Пропуски заполняются по предусмотренной формуле."""
    missing = raw_df["total_charges"].isna()
    assert missing.any()

    cleaned = clean(raw_df)

    assert not cleaned.isna().any().any()

    expected = raw_df.loc[missing, "monthly_charges"] * raw_df.loc[missing, "tenure_months"]

    np.testing.assert_allclose(
        cleaned.loc[missing, "total_charges"],
        expected,
    )

    assert len(cleaned) == len(raw_df)


def test_customer_ids_are_unique(raw_df, prepared_splits):
    """Клиенты не дублируются в исходных и подготовленных данных."""
    assert raw_df["customer_id"].is_unique

    combined = pd.concat(
        prepared_splits.values(),
        ignore_index=True,
    )

    assert combined["customer_id"].is_unique
    assert not combined.duplicated().any()


def test_split_sizes_and_no_overlap(raw_df, prepared_splits, params):
    """Разделение сохраняет объём данных и не смешивает клиентов."""
    n = len(raw_df)

    expected_test = round(n * params["data"]["test_size"])
    expected_val = round(n * params["data"]["val_size"])
    expected_train = n - expected_test - expected_val

    assert len(prepared_splits["train"]) == expected_train
    assert len(prepared_splits["val"]) == expected_val
    assert len(prepared_splits["test"]) == expected_test

    train_ids = set(prepared_splits["train"]["customer_id"])
    val_ids = set(prepared_splits["val"]["customer_id"])
    test_ids = set(prepared_splits["test"]["customer_id"])

    assert train_ids.isdisjoint(val_ids)
    assert train_ids.isdisjoint(test_ids)
    assert val_ids.isdisjoint(test_ids)

    assert train_ids | val_ids | test_ids == set(raw_df["customer_id"])


def test_split_is_stratified(raw_df, prepared_splits):
    """Доля оттока сохраняется во всех трёх выборках."""
    expected_rate = raw_df[TARGET].mean()

    for name, part in prepared_splits.items():
        actual_rate = part[TARGET].mean()

        assert (
            abs(actual_rate - expected_rate) < 0.005
        ), f"Нарушена стратификация выборки {name}: {actual_rate:.3f}"


def test_split_is_reproducible(tmp_path, prepare_splits, prepared_splits):
    """Повторная подготовка создаёт идентичные выборки."""
    repeated = prepare_splits(tmp_path / "repeated")

    for name in ("train", "val", "test"):
        pd.testing.assert_frame_equal(
            prepared_splits[name],
            repeated[name],
        )


def test_target_stays_with_customer(raw_df, prepared_splits):
    """Целевая метка не должна переходить от одного клиента к другому."""
    combined = pd.concat(
        prepared_splits.values(),
        ignore_index=True,
    )

    expected = raw_df.set_index("customer_id")[TARGET].sort_index()

    actual = combined.set_index("customer_id")[TARGET].sort_index()

    pd.testing.assert_series_equal(
        expected,
        actual,
        check_names=False,
    )
