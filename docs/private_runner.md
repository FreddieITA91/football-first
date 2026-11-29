# Block C — private durable runner (FF-P0-C1)

Local POSIX execution, not GitHub Actions. Simulation only. No approval is
created, and no provider is declared independent.

Create an owner-only directory outside the checkout and an owner-only
inputs subdirectory, on a reviewed durable local filesystem:

    mkdir -m 700 /absolute/private/ff-state
    mkdir -m 700 /absolute/private/ff-state/inputs
    python -m ff_private_runner --state /absolute/private/ff-state

Put only reviewed inputs in inputs/ (files mode 600), using the evidence
contracts. Update inputs atomically while the runner is stopped; no other
writer may modify the state. The runner uses a nonblocking POSIX file lock,
copies the prior scientific state, snapshots inputs, checks the old state is
unchanged, and commits a new generation through a same-filesystem atomic
CURRENT replacement. It fsyncs the files and directories; old generations
are retained. An invalid manifest, missing CURRENT with prior generations,
or corrupt ledger fails closed. Orphan generations require operator review,
not automatic promotion. No private files are committed to GitHub.

The runner does not independently prove durable hardware, external ex-ante
anchoring, licensing or source independence. A real persistence approval,
reviewed independent provider pair, approved data inputs and external
anchoring/backups are still required. Do not create approval files merely to
pass the gate. No existing local ledger is implicitly migrated; if one exists,
stop and conduct a reviewed migration before starting a new state directory.
The five unavailable historical observations remain excluded. Do not run
other ledger writers against these snapshots. Do not expose the state in
public logs, artifacts, or backups. Retention and external backup operation
must be established before unattended use. The runner is local only; a
dedicated reviewed host and scheduler are still needed for automatic execution.
Unit tests use synthetic or empty inputs only.
