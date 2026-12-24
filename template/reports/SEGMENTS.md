# Model quality by segments

Overall ROC-AUC: **0.807486**
Segment threshold: **0.70**

| Dimension | Segment | Rows | ROC-AUC | Delta | Gate |
|---|---|---:|---:|---:|---|
| contract_type | month-to-month | 2015 | 0.778263 | -0.029224 | PASS |
| contract_type | one_year | 1095 | 0.803334 | -0.004152 | PASS |
| contract_type | two_year | 890 | 0.794111 | -0.013375 | PASS |
| internet_service | dsl | 1674 | 0.804240 | -0.003247 | PASS |
| internet_service | fiber | 1664 | 0.778005 | -0.029481 | PASS |
| internet_service | none | 662 | 0.761295 | -0.046191 | PASS |
| tenure_group | 0-12 | 657 | 0.749135 | -0.058352 | PASS |
| tenure_group | 13-36 | 1382 | 0.755092 | -0.052394 | PASS |
| tenure_group | 37+ | 1961 | 0.765915 | -0.041572 | PASS |

Gate applies to segments with more than 200 rows
and both target classes.
