# Block E — deployment preparation (FF-P0-C1)

Adopted scope: private host preflight, backup integrity and scheduler template.
No host is provisioned, no external timestamp is issued, no provider or
persistence approval is created. The public repository stays simulation-only.

## Operator checklist (not executable approval)
1. Provision a reviewed dedicated POSIX service account, immutable code
   checkout at a reviewed commit, owner-only durable state outside checkout
   and owner-only inputs directory. Follow docs/private_runner.md. A systemd
   sandbox is not evidence that the underlying storage is durable.
2. Independently review licensing, source origins, source mapping, external
   timestamping, backup retention and restore procedures. Supply only genuine
   reviewed inputs described in docs/evidence_contract.md. Do not copy test
   approvals or change the model/cohort.
3. As the service account, run:
   
       python -m ff_operations preflight --state /var/lib/football-first --require-ready

   Exit 2 means missing local prerequisites. Malformed or corrupt input fails
   with nonzero exit. Local success verifies declarations and structure only;
   it is not operational or scientific authorization. Preflight does not
   enroll or call a provider; the runner rechecks admission separately.
4. After a controlled first commit, create a new empty owner-only backup
   directory on reviewed storage outside the checkout and live state. Run:

       python -m ff_operations backup --state /var/lib/football-first --destination /private/backup/unique-id
       python -m ff_operations verify-backup --destination /private/backup/unique-id --expected-digest <independently-retained-digest>

   Retain the manifest digest through an independent trusted timestamp
   mechanism before applicable kickoffs; this tool does not contact one.
   Verify the digest from the independent record, not from an untrusted
   backup. The export only copies the current committed generation, including
   its private input snapshot and scientific state. It is not a full historical
   archive or automated restore; retain all generations and raw source
   evidence under the reviewed backup policy. A separate device is only a
   diagnostic, not proof of offsite storage. Never publish private snapshots,
   their contents, or source references. Conduct a controlled isolated restore
   drill before unattended operation; never replace live CURRENT automatically.
5. The deploy/ systemd examples use an hourly cadence (operator may adjust).
   Install and enable them only after the actual source, storage, anchoring
   and recovery controls have been reviewed. The schedule consumes reviewed
   input files; it does not automatically gather or approve them. A separate
   reviewed input collection/review procedure is required. No hosted bypass.
6. Verify real ex-ante enrollment, independent results and 100+100 collection
   under the unchanged protocol. External scientific audit is still mandatory.

Run `python -m unittest -v test_ff_operations` and the full suite.
Tests use temporary synthetic snapshots only; a technical pass cannot
establish source independence, durable storage, timestamping or performance.
