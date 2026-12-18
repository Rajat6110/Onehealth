# Evaluation

## Benchmark

`ohs-bench-1.0` (`app/ml/evaluation/benchmark.py`) generates seeded synthetic scenarios over six
synthetic districts and five streams (wastewater, clinical, animal, environmental, genomic) in eight
categories: normal baseline, single-source anomaly, multi-source correlated, seasonal variation,
missing data, delayed reporting, false correlation, and geographic confounding. Ground-truth event
windows are known for each scenario. All benchmark data is marked `SIMULATED`.

## Splits and leakage rules

- **Chronological split.** Models train on the first part of each series (default 70%) and are
  scored only on later weeks.
- **Geographic hold-out.** Districts `SYN-D05` and `SYN-D06` are excluded from training by default.
- Thresholds and calibration (Platt scaling) are fitted on the training split only. The test split
  is never used for tuning.

## Metrics

- Detection: precision, recall, F1, PR-AUC, event recall, mean lead time in weeks, false alerts per
  100 site-weeks, Brier score, expected calibration error, and a reliability diagram.
- Architecture: precision, recall, F1, unsupported-conclusion rate, evidence-citation precision,
  contradiction detection rate, task completion, runtime, LLM calls per investigation.
- Sampling: expected information gain, uncertainty reduction compared with random draws, coverage
  improvement, cost.
- Forecasting: MAE, RMSE, 80% interval coverage.

## Reproducibility

Each experiment stores its full configuration and a SHA-256 hash of configuration, benchmark
version and code version. The same configuration always produces the same hash. Experiments run
from the Research lab page or `POST /api/v1/research/experiments`.

## Model registry

Models start as `EXPERIMENTAL` and are never promoted automatically. Changing a model's status
needs an administrator and a successful experiment that evaluated that model; the change is audited.

## Honest caveats

The benchmark is synthetic and small by default (one scenario per category). Results show that the
pipeline and metrics work; they are not evidence of real-world performance. Real validation needs
historical data with confirmed events, which this repository does not include.
