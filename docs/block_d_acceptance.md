# Block D — integrated technical acceptance (FF-P0-C1)

Scope adopted: reproducible synthetic lifecycle qualification of blocks A–C.
This is not a source approval, a host installation or statistical validation.

Run from the checkout:

    python -m unittest -v test_ff_lifecycle_integration
    python -m unittest discover -v

The dedicated integration test uses a temporary private directory, a mocked
clock and synthetic providers, fixtures, historical records and results.
It exercises the real local transactional runner, admission gates, evidence
reconciliation, reviewed outcomes, hash-chained ledgers, ten-event batches,
100 calibration events, coefficient freeze, 100 disjoint holdout events,
no interim holdout scoring, raw and calibrated final metrics, immutable
freeze and capacity limit. It never persists synthetic records in the
repository or real research state. The test is a technical acceptance
criterion; successful execution does not prove model performance.

## Operational checklist (all still require real evidence)

- Independently review the source pair, licenses, origin and mapping.
- Provision a dedicated private POSIX host and reviewed durable state path.
- Verify external timestamp anchoring, backups and restore in a controlled drill.
- Obtain actual persistence approval and reviewed source inputs; do not use
  synthetic approval records in production.
- Schedule single-writer execution on the reviewed host, not an ephemeral CI runner.
- Verify first real enrollment before kickoff and independent result review.
- Collect 100 real prospective calibration observations, freeze, then 100
  distinct real holdout observations. No synthetic or legacy observations count.
- Perform independent scientific audit before declaring validation.

No changes to FF-P0, the primary endpoint, or the five excluded legacy records.
The public CI must execute tests only, with no source collection, no secret
inputs and no writes to research state. Real enrollment remains fail-closed.
