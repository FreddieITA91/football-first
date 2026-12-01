# Parallel operational due diligence — 2026-12-01

Owner-provided screenshots report that the alwaysdata SSH checkout at the tested M/N revision passed 132 unit tests in 35.042s and 21 selected tests with TMPDIR on the home NFS in 4.058s. Home filesystem was reported as nfs. The subsequent preflight correctly blocked source approval, persistence approval, and missing eligible fixtures/history; real calibration/holdout counts were zero. These observations are operator-provided evidence, not an independently witnessed host inspection. No credentials, account identifiers or IP addresses are included. The provider ticket is pending as reported by the owner. NFS is not automatically equivalent to the local durable mode; do not create persistence_approval.json, enable scheduled research, or run real enrollment until the storage requirement is satisfied without changing the protocol and independent backup/restore has been reviewed.

## FreeTSA candidate — not approved

Official service page: https://www.freetsa.org/index_en.php
Usage policy: https://www.freetsa.org/freetsa.html
CPS: https://www.freetsa.org/freetsa_cps.pdf
Public HTTPS endpoint: https://freetsa.org/tsr
Provider publishes a root certificate, signing certificate and CRL. The service page announces a new P-384 signing certificate from March 16, 2026; the prior certificate must not be used for new timestamps. The public service permits at most one request per second per IP address; it is best-effort, without SLA. Usage policy permits commercial use without a separate commercial license, voluntary attribution/donations; it declares abuse-related IP logging and no hash retention. It claims independent project status, not proof of actual independence. Its public certificate notifications are website-only.

Open items: independent verification of current root/signing identities, exact policy OID accepted with SHA-256 and nonce, chain and CRL authenticity/freshness, signed time accuracy/uncertainty in the required 1–300 second range, actual upstream clock and independence, HTTPS response compatibility with I/J, historical retention and permission for required evidence archival. The rendered CPS PDF screenshot and extracted text available during review differ in certificate hash presentation and apparent vintage; use current authoritative bytes and independently verify, never copy a digest from this note. Provider descriptions are not independent review evidence. No live timestamp request, trust import, policy.json or receipt created. If subsequently approved, use one-at-a-time requests respecting the per-IP limit (shared hosting can share IPs); do not retry failed/late commitments retroactively. A qualified legal timestamp is not claimed or required by this note.

## Source and host blockers

See SOURCE_REVIEW.md for the newly documented OpenFootball/OpenLigaDB relationship and alternative candidate. The owner or a designated independent reviewer should obtain and record actual provenance and retention rights before source pair approval. Do not confuse independent operator, independent source origin and independent scientific holdout. Preserve unchanged FF-P0, FF-P0-C1, 100+100 design and five excluded historical records. No new development block. No paid resources. 

## 2026-12-01 — alwaysdata support response (operator-provided screenshot)

The support response dated 2026-12-01 09:13 confirms that storage is local to the HTTP server and that remote-access, scheduled-task and service servers access it via NFS 4.2. It explicitly permits the proposed lightweight hourly Python task with a few HTTPS requests to authorized sources, provided the task is short. The provider refers the operator to NFS documentation rather than giving specific guarantees about cross-client flock, atomic replacement or fsync durability. This is not a persistence approval or evidence of local storage on the actual writer host.

Linux NFS locking semantics depend on client mount options (including local_lock); see https://man7.org/linux/man-pages/man5/nfs.5.html . Single-client synthetic tests do not establish cross-host lock exclusion or crash durability. The existing durable_local admission requirement is unchanged. No approval file or real observation may be created on this basis.

A diagnostic-only scheduler smoke test may be configured through Advanced > Scheduled tasks (https://help.alwaysdata.com/en/docs/web-hosting/tasks/), frequency every 60 minutes, Command type:
    cd "$HOME/ff-engine" && PYTHON_VERSION=3.12 PYTHONDONTWRITEBYTECODE=1 python -m ff_operations preflight --state "$HOME/ff-state"
This command runs preflight only (no cohort runner, no network acquisition, no predictions, no scientific enrollment); a local lock file and temporary verification directory may be used. Omitting --require-ready allows the expected blocker report to be logged without treating missing approvals as a job crash. A successful process exit does not imply readiness. Disable the diagnostic schedule after confirming a log entry. Scheduler creation and actual execution have not been independently observed. Continue independent source, TSA and backup review separately. Do not enable the scientific scheduler.

## 2026-12-01 — diagnostic schedule configured and Football-Data.org authentication

Operator screenshots show creation of a diagnostic-only alwaysdata scheduled task named Football First - Diagnostic with crontab expression 0 * * * *, unpaused. It invokes ff_operations preflight, not the cohort runner. The numeric interval 60 was rejected by the form; use cron syntax instead. Actual scheduler execution/logs remain unverified.

The operator reports receipt of a Football-Data.org free-tier API token. An authenticated GET to https://api.football-data.org/v4/competitions/BL1/matches from alwaysdata initially returned HTTP 400 with an invalid-token message; after the operator re-entered the token, the screenshot shows HTTP 200. No token, response payload, IP, or other credentials are included here. This confirms connectivity and authentication as reported by the operator, not source independence, archival rights, parsed payload quality, or scientific approval. The credential remains outside the repository. No scientific observation was enrolled. Next diagnostic may count returned match rows and status categories in memory only, without retaining payloads. Provider and independent review of lineage and retention remain required. Do not promote the candidate or enable scientific scheduling.
