# Final operational handoff (2026-12-02)

No new development phase. All scientific gates remain unchanged.

1. The owner reported no scheduler logs before the first hourly execution. Check the actual log and pause the diagnostic after the smoke test.
2. Run deploy/tsa_candidate_probe.sh manually once on alwaysdata. It downloads the current public FreeTSA certificates and CRL, compares certificate hashes to those published at https://freetsa.org/index_en.php, verifies the CRL and signer chain with full revocation checking, then sends one synthetic nonce-bearing SHA-256 query to https://freetsa.org/tsr. It does not import trust, write evidence or create approvals. Temporary files are cleaned. The public website hashes are not independently authenticated. A failure must be diagnosed, not bypassed. The probe is not run against live data and does not prove clock accuracy or reviewer independence. The actual host test is pending.
3. Football-Data.org source-origin and long-term archival rights require a provider response; an email draft has been prepared, not sent. OpenFootball/OpenLigaDB independence remains unestablished. No automatic source approval.
4. alwaysdata scheduled tasks access NFS, not a local disk on the writer host. Under the unchanged durable_local requirement, the current host remains diagnostic only. Do not equate the NFS tests or provider backups with local durable storage. An independent backup and real eligible host must be reviewed. Do not run ff_private_runner against real state or enable scientific scheduling.
5. The first 100 prospective observations must be independently matched before freezing calibration and admitting the next 100. No retrospective enrollment. Keep model FF-P0, cohort FF-P0-C1 and five excluded legacy observations unchanged.
