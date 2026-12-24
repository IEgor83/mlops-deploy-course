# Data drift experiments

Original test ROC-AUC: **0.807486**
Fresh drift ROC-AUC: **0.788335**
ROC-AUC change: **-0.019152**

The same previously trained model is used in all experiments.

## Distribution comparison

| Statistic | Train | Fresh | Difference |
|---|---:|---:|---:|
| Monthly charges | 58.113888 | 75.734188 | +17.620300 |
| Support calls | 1.094429 | 1.695200 | +0.600771 |
| Fiber share | 0.418714 | 0.583600 | +0.164886 |
| Churn rate | 0.205857 | 0.312200 | +0.106343 |

## Drift intensity experiments

| Intensity | Rows | Seed | Drift share | Dataset drift | ROC-AUC | Delta |
|---:|---:|---:|---:|---|---:|---:|
| 25% | 2000 | 1043 | 30% | True | 0.816977 | +0.009491 |
| 50% | 3000 | 1044 | 30% | True | 0.794486 | -0.013001 |
| 75% | 4000 | 1045 | 30% | True | 0.792632 | -0.014854 |
| 100% | 5000 | 1046 | 40% | True | 0.803139 | -0.004347 |

## Control experiment

Validation rows: 2000
Validation ROC-AUC: 0.808731
Dataset drift: False
Drift share: 0%

## Feature importance

| Feature | Mean ROC-AUC decrease |
|---|---:|
| tenure_months | 0.114313 |
| contract_type | 0.069054 |
| monthly_charges | 0.054035 |
| num_support_calls | 0.021999 |
| has_tech_support | 0.008401 |
| total_charges | 0.004424 |
| internet_service | 0.002427 |
| payment_method | 0.002242 |
| is_senior | 0.000913 |
| avg_monthly_gb | -0.000040 |
