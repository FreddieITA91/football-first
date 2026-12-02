# Final operational handoff (2026-12-02)

No new development phase. All scientific gates remain unchanged.

1. The owner reported no scheduler logs before the first hourly execution. Check the actual log and pause the diagnostic after the smoke test.
2. Run deploy/tsa_candidate_probe.sh manually once on alwaysdata. It downloads the current public FreeTSA certificates and CRL, compares certificate hashes to those published at https://freetsa.org/index_en.php, verifies the CRL and signer chain with full revocation checking, then sends one synthetic nonce-bearing SHA-256 query to https://freetsa.org/tsr. It does not import trust, write evidence or create approvals. Temporary files are cleaned. The public website hashes are not independently authenticated. A failure must be diagnosed, not bypassed. The probe is not run against live data and does not prove clock accuracy or reviewer independence. The actual host test was later reported as completed below.
3. Football-Data.org source-origin and long-term archival rights require a provider response; an email draft has been prepared, not sent. OpenFootball/OpenLigaDB independence remains unestablished. No automatic source approval.
4. alwaysdata scheduled tasks access NFS, not a local disk on the writer host. Under the unchanged durable_local requirement, the current host remains diagnostic only. Do not equate the NFS tests or provider backups with local durable storage. An independent backup and real eligible host must be reviewed. Do not run ff_private_runner against real state or enable scientific scheduling.
5. The first 100 prospective observations must be independently matched before freezing calibration and admitting the next 100. No retrospective enrollment. Keep model FF-P0, cohort FF-P0-C1 and five excluded legacy observations unchanged.

## 2026-12-02 — completed diagnostic smoke tests (operator screenshots)

- alwaysdata scheduled task ran at 00:00:47 CET, exit 0, duration 0.493 seconds. The report contained zero approved pairs, zero eligible fixtures/history, calibration 0, holdout 0, and the four expected admission blockers. Local checks and external/scientific validation were false. The scheduler is operational for diagnostics; the owner should pause it now. Pause is not verified.
- FreeTSA probe ran successfully: published certificate hashes matched; CRL signature and signer chain verified; CRL lastUpdate 2026-09-18 10:30:55 UTC, nextUpdate 2027-09-18 10:30:55 UTC; RFC 3161 SHA-256 query/response verification OK; nonce present; Granted, signed genTime 2026-12-01 23:20:25 UTC; OpenSSL policy label tsa_policy1; Accuracy unspecified. The script deleted temporary evidence by design. This was a synthetic message and no scientific observation was enrolled. The probe did not exercise the engine's exact numerical policy OID check, full strict internal audit or independently authenticate trust roots/reviewer. The exact numerical OID must be extracted from a future synthetic DER response or confirmed against the actual policy, not inferred from the display label. RFC3161 section 2.4.2 allows accuracy to be documented outside the token; no upper bound was established by this probe. Request the current authority policy and evidence of a reviewed clock uncertainty within the existing 1–300s requirement. No approval file created.
- Remaining hard gates: genuinely reviewed source lineage and retention permissions; independent TSA approval; eligible durable-local writer host and independent backup; reviewed input acquisition and first controlled real prospective commitment. The NFS writer host remains diagnostic only under unchanged protocol. No claim of live scientific readiness. No further development block added.

## Technical fixes for the controlled pilot

- The discovery workflow runs by manual dispatch only. The public workflow
  never calls OpenLigaDB. This does not change alwaysdata's scheduler.
- A manually selected Bundesliga matchday can be checked on a private host
  using a single owner-only cache for this league and one writer. This is
  a candidate diagnostic, not full-season intake or scientific evidence.
  From a private working directory outside the checkout:

      install -d -m 0700 /absolute/private/openligadb-cache
      export FF_OPENLIGADB_CONTACT=operator@example.invalid  # replace with a monitored address
      PYTHONPATH=/path/to/football-first python -m ff_secondary --private-cache /absolute/private/openligadb-cache --matchday 8

  The endpoint is documented per matchday, not per season. The probe checks
  the change marker first, fetches only that matchday when necessary, and
  preserves the recorded retrieval time during cache reuse and outages.
  It sets a randomized delay, waits at least six hours between polls per
  shared cache, and increases the delay on failures. Do not copy the cache
  into Git, publish its data, or activate unattended collection.
- OpenSSL may show a policy label rather than a number. The audit now checks
  the numeric policy directly in the DER response and original query, while
  preserving the signature, imprint, nonce, trust and time checks. The
  one-shot synthetic probe now prints the numeric OID after verification.
  This does not approve any provider, authority, policy or clock accuracy.
