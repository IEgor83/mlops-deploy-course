import pandas as pd

from src.evaluate import segment_failures, segment_scores


def test_segment_gate_passes():
    segments = [
        {"size": 500, "roc_auc": 0.80},
        {"size": 300, "roc_auc": 0.75},
    ]

    assert segment_failures(segments, 0.70) == []


def test_segment_gate_detects_local_degradation():
    segments = [
        {"size": 1000, "roc_auc": 0.90},
        {"size": 300, "roc_auc": 0.65},
    ]

    failures = segment_failures(segments, 0.70)

    assert len(failures) == 1
    assert failures[0]["roc_auc"] == 0.65


def test_small_segments_are_skipped():
    segments = [
        {"size": 200, "roc_auc": 0.50},
        {"size": 201, "roc_auc": 0.50},
    ]

    failures = segment_failures(segments, 0.70)

    assert len(failures) == 1
    assert failures[0]["size"] == 201


def test_single_class_segment_is_skipped():
    segments = [
        {"size": 500, "roc_auc": None},
    ]

    assert segment_failures(segments, 0.70) == []


def test_exact_threshold_passes():
    segments = [
        {"size": 500, "roc_auc": 0.70},
    ]

    assert segment_failures(segments, 0.70) == []


def test_segment_scores():
    data = pd.DataFrame(
        {
            "contract_type": ["one_year"] * 4,
            "internet_service": ["fiber"] * 4,
            "tenure_months": [1, 5, 10, 12],
            "churn": [0, 1, 0, 1],
        }
    )

    results = segment_scores(
        data,
        [0.1, 0.9, 0.2, 0.8],
    )

    assert len(results) == 3
    assert all(item["roc_auc"] == 1.0 for item in results)
