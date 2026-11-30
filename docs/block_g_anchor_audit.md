# Block G — prospective commitment and receipt coverage (FF-P0-C1)

Adopted scope: offline support for the outstanding external ex-ante
timestamp control from Blocks E–F. No timestamp authority or independently
verified token is supplied. This is not a new enrollment gate or approval.

On the dedicated private host, immediately after each committed generation,
run under the service account (never hosted):

    python -m ff_anchor_audit requests --state /private/ff-state

Only SHA-256 ledger entry commitments whose prediction time is no later
than now and kickoff strictly later than now are emitted. The hash commits
to the complete canonical ledger entry, including the previous link.
Transmit only the digest(s) through a separately approved independent
timestamp service. Do not send match metadata, state or raw evidence.
Requests can repeat: deduplicate at the operator/service. Do not obtain a
late token and represent it as prospective. A local digest is not a timestamp.

An independent reviewer must authenticate the original timestamp token,
check its trusted time, trust chain, digest binding, authority independence,
and retain original token bytes and evidence in reviewed private storage.
Record a JSON array in an owner-only file outside the repository:

- cohort: FF-P0-C1
- commitment: exact ledger entry hash
- receipt_sha256: SHA-256 of retained original token bytes
- authority: reviewed authority identifier
- timestamp_at: trusted issuance time, timezone-aware
- reviewed_at: actual review time, timezone-aware
- review_ref: independent review reference

    python -m ff_anchor_audit coverage --state /private/ff-state --receipts /private/evidence/receipts.json --require-complete

The report counts coverage separately for calibration and holdout, flags
missing receipts after kickoff, rejects duplicate or unknown commitments,
wrong cohort, missing review provenance and invalid chronology. Empty
cohorts cannot pass completeness. Exit 2 means incomplete documentation;
invalid data raises a nonzero error. Both commands validate the current
snapshot and hash chains under the existing single-writer lock. No ledger,
approval, CURRENT, model, freeze or observation is changed. Keep all reports
private. Only digest requests are intended for the external service.

Important: coverage validates declarations, not signatures, original token
bytes, authority independence or trusted chronology itself. It cannot
establish actual external anchoring. Even complete coverage reports
external_timestamp_verified=false, enrollment_authorized=false and
scientific_validation=false. Real independent timestamp verification and a
reviewed integration with the operational workflow remain necessary.
Do not use missing or late receipts as proof of prospective enrollment;
do not delete or retroactively replace observations. Escalate to independent
audit. The five historical unavailable records and 100+100 design are
unchanged.

Tests: python -m unittest -v test_ff_anchor_audit; python -m unittest discover -v.
All receipts and timestamps in tests are synthetic.
