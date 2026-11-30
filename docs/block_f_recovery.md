# Block F — isolated recovery rehearsal (FF-P0-C1)

Adopted scope: close the software portion of the restore-drill item in
Block E. No actual host, approved sources or external anchor supplied.
Simulation only. This is not a production restore or enrollment approval.

On the dedicated private host, stop input writers and backup writers.
Use a previously verified committed backup and an independently retained
manifest digest. Create a new empty owner-only scratch directory outside
the checkout, backup and live state, preferably on reviewed recovery storage.

    python -m ff_recovery --backup /private/backup/unique-id --scratch /private/recovery/scratch --expected-digest DIGEST

The tool checks the digest and full snapshot inventory, reconstructs the
snapshot's input directory in a temporary isolated location, validates both
ledger hash chains, checks disjointness and capacity, and runs the existing
read-only preflight. It compares counts and verifies the source and copied
snapshot again. It removes the temporary rehearsal directory on ordinary
completion or exception; a crash can leave private scratch files requiring
manual inspection. No CURRENT in live state is modified. No cohort runner
is invoked, no new observation is created, and nothing is published.
Do not place scratch under any live state or shared filesystem.

A successful rehearsal means that the supplied snapshot was readable and
passed these local structural checks. A successful rehearsal with
local_checks_passed=false still does not permit enrollment. An independently
verified digest must come from an external trusted record, not from the
backup itself. This tool cannot establish when it was issued, whether the
backup is the latest, whether all earlier generations and raw evidence are
available, or whether the storage is durable. A live recovery requires
a separate reviewed procedure and rollback/replay review; never automatically
activate a restored CURRENT, and never reuse a stale backup to enroll.

Tests: python -m unittest -v test_ff_recovery; python -m unittest discover -v.
Tests use synthetic records only. The five historical unavailable records,
FF-P0, FF-P0-C1, 100+100 design and endpoint remain unchanged.
Real deployment, independent source approval, persistence approval, external
anchoring, real recovery drill and scientific audit remain outstanding.
