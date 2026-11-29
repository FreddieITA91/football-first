# Evidence and reverse-audit contracts

Offline and simulation only. No real source approvals are supplied.

## Source review
Local data/source_approvals.json is an object with providers and pairs arrays.
Provider fields: provider, origin_group, license_ref, approval_ref, research_use
(true), approved_at (timezone-aware ISO 8601).
Pair fields: providers (two approved IDs), independence_ref, approved_at.
Distinct origin groups are required. Approval must precede evidence collection.
A reference records a human review; the program cannot prove its truth.

Local data/outcome_evidence.json is an array. Each record requires id (canonical
match ID), competition, home_id, away_id, provider, provider_event_id, source_ref,
payload_hash (SHA-256 of retained raw evidence), kickoff, final_at, observed_at,
status (FINISHED), score (two nonnegative integers for regulation time).
Canonical match mapping, final timestamps and raw payload hashes must be
independently reviewed before use. Candidate evidence is reconciled by exact
identity, kickoff instant and score. Conflicting valid evidence is quarantined.
Both source references and payload hashes must differ. Approval is not inferred
from URLs. Outputs are candidate matches only; no automatic promotion into
verified_outcomes.json or opening the readiness gate.

## Reverse audit
Call ff_reverse_audit.append(path, event) locally (single writer).
Use data/reverse_audit.jsonl. Required for all events: unique id, case_id,
model_version, stage, evidence_ref, evidence_hash (SHA-256), recorded_at.
The identified event also requires category (methodology, data,
statistical_variability, undetermined) and description.
An implemented event requires candidate_version (different from diagnosed
version) and implementation_hash. A validation_documented event must repeat
candidate_version and implementation_hash and supply validation_ref and
independent_validation_hash. This records evidence of a claim, not proof that
the independent validation succeeded. No automatic promotion. Variability
and undetermined diagnoses cannot progress to corrective implementation.
Reclassification requires a new documented case, retaining the original.
The hash chain detects local changes but requires external anchoring for
trusted chronology; append requires a single writer. Only aggregate counts
are emitted by the automated report, not case details or raw evidence.

No source approvals, fabricated outcomes or real error records are created
by tests. All fixtures are synthetic.

## FF-P0-C1 admission (Block B)
The cohort runner requires an explicitly approved independent provider pair,
with approval no later than the observation time. Only qualifying fixture
and history rows are accepted. A candidate feed is not an approved source.

Local data/persistence_approval.json must contain cohort ("FF-P0-C1"),
mode ("durable_local"), approved (true), approved_at (timezone-aware ISO
8601) and review_ref (nonempty). The review must cover durable storage,
single writer, backups, and independent ex-ante timestamp anchoring.
The gate checks the declared review and ledger integrity, not the actual
external controls. GitHub Actions remains blocked for enrollment until a
durable private state mechanism is connected. Do not commit raw data or
approval files to this public repository.

A scientific outcome requires the full matching candidate from assess(),
candidate_hash (digest of that candidate), review_ref, and reviewed_at.
The reviewer must verify canonical fixture identity and source evidence.
The runner rejects conflicting, duplicate, unreviewed or future outcomes,
rather than promoting them automatically. Retain the exact policy and
evidence snapshots used for review; changed candidate hashes require
explicit reconciliation, never silent replacement. The separate offline
scientific assessor still accepts its original input contract.

The five unavailable legacy observations are untouched. FF-P0 coefficients
and primary endpoint are unchanged. Unit-test fixtures are synthetic;
approval, private persistence, and live source independence are not claimed.
