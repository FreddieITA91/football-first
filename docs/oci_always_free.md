# OCI Always Free — controlled FF-P0-C1 host setup

Decision 2026-11-30: the owner selected free cloud without changes to the scientific protocol. This is a deployment procedure, not a provisioning claim, source approval, persistence approval or new development block.

## 1. Owner creates the free tenancy and VM

Use https://www.oracle.com/it/cloud/free/ and the official Always Free limits:
https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm .
Do not upgrade to paid billing, select resources labeled Always Free-eligible, and review the console's current quotas before creating anything. The current documentation specifies 1,500 A1 OCPU-hours and 9,000 GB-hours monthly, 200 GB combined block storage and five volume backups. Proposed VM: VM.Standard.A1.Flex, 1 OCPU, 4 GB RAM, Ubuntu 24.04 LTS ARM64, 50 GB boot volume. Choose Milan if available as the tenancy home region; otherwise select an available EU region after reviewing capacity. Name: football-first. Assign a public IPv4 only if covered by free quotas; restrict inbound TCP 22 to the administrator's IP, no application ports. Keep the private SSH key locally; upload only the public key. Identity/payment verification, region availability and cloud terms must be handled by the owner. Free VM idle reclamation and free account inactivity are genuine risks; do not generate artificial load to evade them.

Attach a separate 50 GB Always Free block volume and use the OCI instructions for the chosen attachment type. Inspect lsblk and confirm the exact device in the console; never format an existing volume or the boot disk. For a confirmed new blank data disk, the administrator may initialize a Linux filesystem, mount it at /var/lib/football-first, and configure a persistent mount using its UUID. Reboot and confirm mountpoint and filesystem. Do not initialize a new state if any prior C1 state exists: use the reviewed recovery procedure. No real data may be written until durable storage has been reviewed.

## 2. Install the existing software, no enrollment or scheduler activation

Connect from the administrator's terminal using the public IP shown in the console:

    ssh ubuntu@VM_PUBLIC_IP

On a fresh reviewed Ubuntu VM, install dependencies and check versions:

    sudo apt-get update
    sudo apt-get install -y git python3 openssl ca-certificates
    python3 --version
    openssl version
    timedatectl status
    lsblk -f
    findmnt --mountpoint /var/lib/football-first

Python 3.12 and OpenSSL 3.x are required by the existing acceptance procedure. Verify UTC clock synchronization and reviewed persistent mount before proceeding. No disk formatting command is automated.

For a fresh checkout only, clone the existing repository as the administrator and pin the already tested M/N revision:

    sudo git clone https://github.com/FreddieITA91/football-first.git /opt/football-first
    sudo git -C /opt/football-first checkout --detach 86d1324f47b8ff36ffe17f771411d8a1b26faec7
    sudo git -C /opt/football-first rev-parse HEAD

Review any subsequent code commit and CI before changing this pin. Do not run these commands against an existing installation. Create the dedicated account and the private directories only on a fresh machine, after confirming the state volume is mounted:

    sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin football-first
    sudo mountpoint -q /var/lib/football-first
    sudo chown football-first:football-first /var/lib/football-first
    sudo chmod 0700 /var/lib/football-first
    sudo install -d -m 0700 -o football-first -g football-first /var/lib/football-first/inputs
    sudo install -d -m 0700 -o football-first -g football-first /var/lib/ff-evidence /var/lib/ff-scratch

If the account or any existing state is present, stop and inspect before proceeding. Keep research state and evidence separate. Evidence on the boot disk is not an independent backup; preserve all evidence and generations outside the VM as well. Choose a separate reviewed private backup location; do not put it inside the state directory.

Run synthetic tests and the read-only local preflight as the service account:

    cd /opt/football-first
    sudo -u football-first env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -v
    sudo -u football-first env PYTHONDONTWRITEBYTECODE=1 python3 -m ff_operations preflight --state /var/lib/football-first --require-ready

Expected initial preflight: exit 2 with missing genuine independent source approval, persistence approval and reviewed fixtures/history. This is correct fail-closed behavior, not an installation failure. Preserve the aggregate test summary and blocker codes; never copy private input records, SSH keys, tokens or passwords into chat or public GitHub.

The templates deploy/football-first.service and deploy/football-first.timer remain disabled and uninstalled until the controlled pilot and repeatable intake/anchoring process are reviewed. Before installation, add a systemd unit drop-in with RequiresMountsFor=/var/lib/football-first and a mountpoint condition to prevent writes to the boot disk if the data volume is absent. The service runs only reviewed inputs, not an autonomous data-acquisition or timestamp-review process.

## 3. Storage and go-live gates

Use the free OCI volume backups and private Object Storage only within the console quotas, with encryption, no public access and a reviewed retention policy. Retain independently accessible copies of all committed generations, original raw inputs and TSA exchanges outside the VM and preferably outside the OCI account, not merely a current-generation export or a digest retained on the same host. Test recovery without activating the restored snapshot. No backup is claimed to exist until verified. No paid resources, account upgrades or automated load generation are authorized.

Complete the outstanding independent source review, provider terms compliance, actual independent TSA review, and persistence approval described in docs/operational_activation.md. Run the first real controlled prospective commitment and strict M/N acceptance before enabling the scheduler. No new model/cohort, fabricated approval or retrospective prediction. The 100 calibration plus 100 independent holdout design and five excluded historical records are unchanged.

Status: configuration selected and runbook prepared. OCI tenancy, VM, separate disk, independent backup, SSH access, host preflight, provider pair, TSA approval and scientific scheduler are not yet verified or activated.
