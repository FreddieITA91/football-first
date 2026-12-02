# football-first
Automated football statistical research and model validation engine.

Simulation only. Official enrollment remains blocked by PROTOCOL.md.

## Offline holdout audit (FF-P0)
Run `python -m ff_scientific` to generate `reports/scientific.json`.
The holdout assessor reads the existing hash-chained calibration ledger,
verified outcomes, a frozen calibration artifact (data/calibration_freeze.json),
and a separate hash-chained ledger (data/holdout_observations.jsonl).
Each holdout body must retain the FF-P0 raw primary probability in
probabilities.total_ge_3, calibrated_probability, freeze_hash, id,
prediction_at, kickoff and version. It checks the exact 100-match calibration
cohort, freeze chronology, disjoint IDs, ordered holdout, frozen probability,
and a maximum of 100 observations. It reports raw and calibrated metrics
only after all 100 holdout outcomes have been verified by the input contract.
Accuracy uses threshold 0.5; ECE uses ten equal-width bins.
No code in this assessor creates forecasts or authorizes enrollment.

A local hash chain and timestamps do not independently prove ex-ante
publication or source independence. Even complete holdout scoring remains
pending external audit; no official validation is declared.

Run tests: `python -m unittest -v`. Test fixtures are synthetic.

## Source provenance and correction audit
The scientific report includes aggregate evidence diagnostics. Local inputs
(data/source_approvals.json, data/outcome_evidence.json and
data/reverse_audit.jsonl) are optional and must not be published.
See docs/evidence_contract.md for schemas and limitations.
No outcome is automatically promoted to the scientific dataset.

## Consolidated private acceptance (M/N)
See docs/block_m_n_acceptance.md. Local technical checks do not authorize
real enrollment or establish predictive validity.

## Autonomous calendar and private simulation

See [daily scanner and learning](docs/daily_shadow.md). This deliberately separate cycle does not change FF-P0 or FF-P0-C1.

Historical model checks: [Bundesliga replay and Serie A transfer](docs/historical_backtest.md).
