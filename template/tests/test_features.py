from __future__ import annotations

import numpy as np

from src.features import build_preprocessor


def test_unknown_category_does_not_crash(params, prepared_splits, cols):
    """Неизвестная категория не должна ломать инференс."""
    df = prepared_splits["train"][cols]
    preprocessor = build_preprocessor(params).fit(df)

    unseen = df.head(1).copy()
    unseen.loc[:, "contract_type"] = "lifetime"

    transformed = preprocessor.transform(unseen)

    assert transformed.shape[0] == 1
    assert np.isfinite(transformed).all()


def test_column_order_does_not_matter(params, prepared_splits, cols):
    """Препроцессор использует имена колонок, а не их позиции."""
    df = prepared_splits["train"][cols]
    preprocessor = build_preprocessor(params).fit(df)

    original = df.head(10)
    shuffled = original[list(reversed(cols))]

    np.testing.assert_allclose(
        preprocessor.transform(original),
        preprocessor.transform(shuffled),
    )
