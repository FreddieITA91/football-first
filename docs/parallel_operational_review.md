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
