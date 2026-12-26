# ADR 0007 - Milestone 3 assembly: one pipeline combined from four forks

Status: accepted (M3)

Milestone 3 existed as four divergent implementations across team forks. Rather
than picking one wholesale, this milestone combines them into a single coherent
fraud-modeling pipeline on top of monkeydluffyx183-beep/AegisFlow's M2 feature
store, keeping every public API that the other lineage already used.

## What came from where

| Source fork | Contribution |
|---|---|
| SRIHARI18V/AEGISFLOW---SYSYEM (`v0.3.0-M3`) | Pipeline spine: `training/matrix.py` (point-in-time matrix from M2 definitions), `training/train_fraud.py` (split -> encode -> train -> calibrate -> evaluate -> register), domain rules in `libs/aegis_domain/rules.py`, M3 unit/integration tests, DVC `train_fraud` stage. |
| Hariprasath1x/AegisFlow (`feature/m3-fraud-models`) | Hardened supersets with identical public APIs: input-validating `models/calibration.py` and `models/fraud_models.py`, `evaluation/metrics.py` (deployment-threshold selection, frozen-threshold evaluation), matched-FPR `evaluation/gates.py`, `evaluation/fairness.py`, `evaluation/reports.py`, executable-predicate `evaluation/rules_baseline.py`, typology detectors in `evaluation/typology_eval.py`, maturity-aware `training/splits.py`, alias registry with optional model-name/frequency-encoding metadata (`training/registry.py`, `scripts/champion.py`), the `scenarios/` typology generators, ADR-0003 (pyarrow pin), the retrain CI gate, and their unit tests. Its M2.5 feature-contract rewrite (prod contract, stage features, generation/fencing machinery, M4 scorer service) is deliberately **not** merged here; it targets a different feature identity and is deferred to the M4 line. |
| sivarajs24/AegisFlow (`v0.3.0-M3`) | Complete IEEE-CIS preparation stage (`training/prepare_ieee.py`): pinned time origin, canonicalisation, synthetic-stream fallback. ADR-0005 is identical in this fork and Hariprasath1x's. |
| YogeshP2006/aegis-flow (`v0.3.0-M3`) | Synthetic data generator (`scripts/generate_m3_data.py`), end-to-end verifier (`scripts/verify_m3.py`), populated fraud model card (`docs/model_card_fraud.md`). |

## Glue added at assembly time

- `features/offline.build_point_in_time` and `features/graph_features.load_graph_features`:
  additive adapters so the M3 matrix consumes the existing M2 feature store
  unchanged (M2 definitions/offline/graph APIs such as `compute_features` and
  `feature_names()` are untouched).
- `evaluation.metrics.precision_recall`: retained from the M1/M2 surface.
- `params.yaml`: M2 serving thresholds merged with the M3 training block
  (time split, label horizon, costs, XGBoost/LightGBM hyperparameters).
- `dvc.yaml`: M3 stages plus the retained `seed_known_fraud` stage.
- `pydantic` pinned in `ml/requirements-train.txt` for `aegis_ml.scenarios`.

## Consequences

- One reviewable M3 pipeline: IEEE prep -> point-in-time matrix -> XGBoost
  champion / LightGBM challenger -> isotonic calibration -> recall@FPR, cost
  curves, cohort and disparate-impact evaluation -> gated champion/challenger
  promotion in the alias registry -> auditable rules baseline and typology
  evaluation reports.
- Generated artifacts (metrics JSON/HTML, parquet data) are not vendored from
  any fork; the DVC stages and `scripts/verify_m3.py` regenerate them.
