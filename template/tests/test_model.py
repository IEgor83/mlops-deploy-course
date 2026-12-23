from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import roc_auc_score

from src.config import TARGET, feature_columns
from src.train import build_pipeline


def test_more_support_calls_increase_churn_risk(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Рост числа обращений в поддержку повышает риск оттока."""
    base = heldout_df[cols].head(200).copy()

    calm = base.copy()
    angry = base.copy()

    calm.loc[:, "num_support_calls"] = 0
    angry.loc[:, "num_support_calls"] = 8

    calm_risk = trained_pipeline.predict_proba(calm)[:, 1]
    angry_risk = trained_pipeline.predict_proba(angry)[:, 1]

    assert angry_risk.mean() > calm_risk.mean()


def test_long_contract_reduces_churn_risk(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Долгосрочный контракт снижает средний риск оттока."""
    base = heldout_df[cols].head(200).copy()

    short_contract = base.copy()
    long_contract = base.copy()

    short_contract.loc[:, "contract_type"] = "month-to-month"
    long_contract.loc[:, "contract_type"] = "two_year"

    short_risk = trained_pipeline.predict_proba(short_contract)[:, 1]
    long_risk = trained_pipeline.predict_proba(long_contract)[:, 1]

    assert long_risk.mean() < short_risk.mean()


def test_probabilities_are_valid(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Вероятности корректны и не являются константой."""
    proba = trained_pipeline.predict_proba(heldout_df[cols])

    assert np.isfinite(proba).all()
    assert ((proba >= 0) & (proba <= 1)).all()

    np.testing.assert_allclose(
        proba.sum(axis=1),
        1.0,
        atol=1e-9,
    )

    assert proba[:, 1].std() > 0.01, "Модель выдаёт почти одинаковые вероятности"


def test_prediction_is_row_independent(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Соседние строки в батче не меняют предсказание клиента."""
    x = heldout_df[cols].head(50)

    single = trained_pipeline.predict_proba(x.head(1))[0, 1]
    batch = trained_pipeline.predict_proba(x)[0, 1]

    assert abs(single - batch) < 1e-9


def test_model_passes_quality_threshold(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Модель превосходит минимальный ROC-AUC на отложенных данных."""
    proba = trained_pipeline.predict_proba(heldout_df[cols])[:, 1]

    score = roc_auc_score(
        heldout_df[TARGET],
        proba,
    )

    assert score > 0.70, f"Недостаточное качество: ROC-AUC={score:.4f}"


@pytest.mark.slow
def test_retraining_is_deterministic(
    trained_pipeline,
    params,
    prepared_splits,
    heldout_df,
    cols,
):
    """Повторное обучение даёт те же предсказания."""
    train = prepared_splits["train"]

    second_pipeline = build_pipeline(params)

    second_pipeline.fit(
        train[cols],
        train[TARGET],
    )

    first = trained_pipeline.predict_proba(heldout_df[cols])
    second = second_pipeline.predict_proba(heldout_df[cols])

    np.testing.assert_allclose(
        first,
        second,
        rtol=0,
        atol=1e-9,
    )


def test_no_target_or_id_leakage(
    params,
    trained_pipeline,
):
    """Таргет и идентификатор клиента не используются как признаки."""
    cols = feature_columns(params)

    assert TARGET not in cols
    assert "customer_id" not in cols
    assert len(cols) == len(set(cols))

    model_features = set(trained_pipeline.named_steps["preprocess"].feature_names_in_)

    assert TARGET not in model_features
    assert "customer_id" not in model_features


def test_duplicate_row_does_not_change_prediction(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Метаморфный тест: дублирование клиента не меняет прогноз."""
    row = heldout_df[cols].head(1)

    doubled = pd.concat(
        [row, row],
        ignore_index=True,
    )

    original = trained_pipeline.predict_proba(row)[0, 1]
    duplicated = trained_pipeline.predict_proba(doubled)[:, 1]

    np.testing.assert_allclose(
        duplicated,
        [original, original],
        rtol=0,
        atol=1e-12,
    )


def test_extra_column_does_not_change_prediction(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Метаморфный тест: посторонняя колонка не меняет прогноз."""
    original = heldout_df[cols].head(20).copy()

    extended = original.copy()
    extended["customer_note"] = "unused information"

    first = trained_pipeline.predict_proba(original)
    second = trained_pipeline.predict_proba(extended)

    np.testing.assert_allclose(
        first,
        second,
        rtol=0,
        atol=1e-12,
    )


@pytest.mark.slow
def test_batch_inference_is_fast_enough(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Инференс 1000 строк должен занимать менее одной секунды."""
    batch = heldout_df[cols].sample(
        1000,
        replace=True,
        random_state=0,
    )

    start = time.perf_counter()
    proba = trained_pipeline.predict_proba(batch)
    elapsed = time.perf_counter() - start

    print(f"Inference: 1000 rows in {elapsed:.6f} seconds")

    assert proba.shape == (1000, 2)
    assert elapsed < 1.0, f"Инференс 1000 строк занял {elapsed:.2f} с"


def test_single_row_prediction(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Модель корректно работает с DataFrame из одной строки."""
    row = heldout_df[cols].head(1)

    proba = trained_pipeline.predict_proba(row)

    assert proba.shape == (1, 2)
    assert np.isfinite(proba).all()

    np.testing.assert_allclose(
        proba.sum(axis=1),
        1.0,
        atol=1e-9,
    )


def test_longer_tenure_reduces_churn_risk(
    trained_pipeline,
    heldout_df,
    cols,
):
    """Ловит перепутанный или инвертированный смысл признака стажа клиента.

    При прочих равных длительные отношения с оператором должны
    снижать средний риск оттока. total_charges пересчитывается
    согласованно, чтобы сформировать реалистичные сценарии.
    """
    base = heldout_df[cols].head(200).copy()

    new_customer = base.copy()
    loyal_customer = base.copy()

    new_customer.loc[:, "tenure_months"] = 1
    loyal_customer.loc[:, "tenure_months"] = 72

    for customers in (new_customer, loyal_customer):
        customers.loc[:, "total_charges"] = customers["monthly_charges"] * customers["tenure_months"]

    new_risk = trained_pipeline.predict_proba(new_customer)[:, 1]
    loyal_risk = trained_pipeline.predict_proba(loyal_customer)[:, 1]

    assert loyal_risk.mean() < new_risk.mean()
