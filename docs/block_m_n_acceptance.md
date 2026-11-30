# Blocks M/N — consolidated operational acceptance and final regression

Adopted finite scope: consolidate the existing A–L local checks; no new
model, cohort, external approval, scheduler or production activation.

## M — private acceptance

Stop the service and all external input/evidence/backup writers first.
On the reviewed POSIX host, run:

    python -m ff_acceptance --state /private/ff-state

After a genuinely approved first prospective commitment, independently
retain the current backup manifest digest, obtain reviewed original TSA
evidence and run:

    python -m ff_acceptance --state /private/ff-state --evidence /private/ff-evidence --backup /private/ff-backup --scratch /private/empty-scratch --expected-digest DIGEST --require-local-complete

All directories must be disjoint and owner-only. The backup must match
the current generation, not merely be a valid older backup. The scratch
directory must be empty. Preflight and strict H–L timestamp checks execute
under the same live writer lock, as does the isolated F restore drill.
This does not lock external input/evidence/backup writers: keep them
stopped. The scratch copy is temporary. No new enrollment or TSA request
is made. Missing optional evidence and an empty ledger are blockers,
not successful validation. Malformed/tampered evidence raises an error.
Exit 2 with --require-local-complete means local checks are incomplete.
The report contains counts and blocker names, not commitments or digests.
It never authenticates reviewers or authorizes enrollment, even when
all local checks pass. This is a retrospective check of the first real
and subsequent committed observations, not a gate that requires receipts
before their own commitment exists.

## N — technical closure

    python -m unittest -v test_ff_acceptance
    python -m unittest discover -v

Synthetic certificates and disposable state exercise real strict crypto,
backup/restore, missing evidence, revocation, digest mismatch, overlap,
hosted refusal and immutable live state. The existing CI executes the
full suite. No live data, credentials or provider are used.

No further development blocks are introduced by this document. The
remaining operational prerequisites are genuine source and TSA approval,
independent reviewer authentication, a real private durable host,
controlled first commitment/anchoring and independently retained backup
digest, actual restore drill and reviewed scheduler. Scientific
validation still requires the separate real 100+100 cohort and external
audit. Do not count synthetic tests, fabricate approvals or reconstruct
the five unavailable legacy records. FF-P0 and FF-P0-C1 are unchanged.
