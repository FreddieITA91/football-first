# Operational activation — FF-P0-C1 (2026-11-30)

This is the deployment handoff for A–N, not a new development roadmap or
an approval record. The hosted research workflow is exploratory only.
Its aggregate audit reported zero approved pairs, zero admitted records
and hosted persistence not configured. Do not copy test approvals.

## 1. Source pilot
Use only Bundesliga de.1 as the proposed pilot, subject to approval.
See SOURCE_REVIEW.md for reviewed terms and unresolved provenance.
Before unattended collection: implement and review the OpenLigaDB
change-date/cache/backoff/jitter/contact requirements; review actual
OpenFootball upstream provenance and the source mapping. Retain exact
raw payloads and genuine final/kickoff timestamps privately. Resolve
identity/date mismatches only against evidence; do not infer missing
scores or final times. A distinct named reviewer must document the
actual source origins, licenses and scope before policy creation.
The owner must arrange that review and provide a contactable application
identifier. Do not publish private data or approval records.

## 2. Host setup, after selecting an existing private POSIX machine
Recommended: dedicated Linux machine or VM with persistent local disk,
Python 3.12, OpenSSL 3.x, systemd, reliable UTC clock, and a separately
reviewed backup location. No new cloud service or expense is authorized
by this document. The operator must supply access and verify storage,
ownership, clock, egress, and service-account privileges.

Use a reviewed commit from main, a root-managed checkout at
/opt/football-first, and the dedicated football-first system account.
Create owner-only /var/lib/football-first and its inputs subdirectory,
plus separate owner-only evidence, backup and empty scratch directories.
Keep the scheduler disabled. The deployment templates are in deploy/.
As the service account, run the preflight:

    python -m ff_operations preflight --state /var/lib/football-first --require-ready

Missing approvals or inputs should return exit 2, not be bypassed.
Populate genuine reviewed inputs as described in docs/evidence_contract.md.
Current collector is not an end-to-end private evidence intake: the service
consumes reviewed input files, not raw network feeds. A controlled intake
and independent review must actually be arranged.

## 3. Controlled go-live
Independently review a real RFC 3161 TSA, trust roots, CRLs, transport,
licensing and clock accuracy as in docs/block_i_j_timestamp_exchange.md
and docs/block_k_l_revocation_review.md. No TSA selected by this handoff.
Review persistence and backup arrangements before creating a genuine
persistence approval. Re-run preflight. Only if all real approvals are
in place and the operator has reviewed a prospective eligible fixture,
run the existing private runner once, immediately obtain the original
timestamp exchange before kickoff, and independently review it.
Export a backup, retain its digest independently, rehearse restore,
then run the combined M/N acceptance on the real host with strict
timestamp and backup evidence. Never backdate a receipt or observation.

Only after a successful real pilot and a reviewed repeatable intake/
anchoring/outcome procedure should the operator install and enable the
systemd timer. Its hourly cadence alone does not automate timestamp
submission or independent review. An unattended end-to-end system is
not established merely by enabling this timer. No production service,
account, scheduler, external approval, or actual host access was
available or activated during this handoff.

Keep the five legacy observations separate and the 100+100 prospective
design intact. Public readiness.json may still show the older FF-P0
legacy registry gate; use cohort.json and the private C1 preflight
for C1 operational state. Never treat synthetic 100+100 lifecycle
tests as observations or validation.
