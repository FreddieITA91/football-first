# Block H — offline RFC 3161 verification (FF-P0-C1)

Adopted scope: extend Block G from documentary receipt coverage to offline
cryptographic verification of RFC 3161 DER TimeStampResp files. No live TSA
integration, credentials, actual authority selection or enrollment approval.

## Private evidence contract

On the private POSIX host use OpenSSL 3.x, in a reviewed installation. Keep
the state and evidence directories separate, outside the checkout, owner-only
(0700), and all evidence files 0600. A single independently reviewed authority
and numeric policy OID are supported per audit. Do not copy any of these files
into the public repository:

- policy.json: cohort (FF-P0-C1), authority, review_ref, approved_at (aware
  ISO timestamp), policy_oid (numeric OID as displayed by OpenSSL),
  roots_sha256 (SHA-256 of exact roots.pem bytes), clock_error_seconds
  (reviewed conservative bound, integer 1–300).
- roots.pem: dedicated, reviewed TSA trust anchors; not a general CA bundle.
- receipts.json: the Block G receipt list, including original token SHA-256,
  commitment, authority, timestamp_at, reviewed_at and review_ref.
- One original DER TimeStampResp file per declared receipt, named with its
  ledger commitment followed by .tsr. It must include the signer and any
  needed intermediate certificates. The imprint must be the SHA-256 ledger
  entry commitment itself; do not hash its hexadecimal text a second time.

Run:

    python -m ff_timestamp_verify --state /private/ff-state --evidence /private/ff-evidence --require-complete

Under the existing single-writer lock, the program validates the current
snapshot and both hash chains, rejects duplicate or unknown commitments,
verifies exact token and trust bundle digests, requires Granted status,
SHA-256 and the reviewed numeric policy, and checks the RFC 3161 signature,
message imprint and certificate chain using the explicit trust bundle.
Certificate validity is assessed at signed genTime with OpenSSL auth level 2.
The signed time must equal the declared time, with the reviewed uncertainty
margin fully within the approval/prediction-to-kickoff window. Review time
must be no earlier than genTime and no later than the audit clock.
No network call is made. Only aggregate counts are returned.

Exit 0: valid audit of supplied declarations (complete when requested).
Exit 2: incomplete coverage with --require-complete. Invalid evidence, unsafe
state or unavailable OpenSSL fails nonzero. Empty ledgers cannot pass complete
coverage. Keep the report private. No automatic changes to state, model,
freeze, inputs or cohort.

## Limits and release gates

The policy file is a locally supplied declaration, not independently
authenticated authorization. The trust bundle digest detects mismatch with
that declaration, not coordinated tampering with both. This verifier does not
check revocation/CRLs, validate the authority's real clock accuracy (including
the conservative bound), establish legal/organizational independence,
authenticate reviewer identity, prove the actual approval date or prove
that a particular approved authority operated a shared CA hierarchy.
It accepts only the documented response form and precision; no nonce or
request round-trip check is implemented. An independent reviewer must
check these issues, authority/certificate identity and retention of original
evidence before real operation; an actual approved TSA and integration
remain outstanding.

Even complete cryptographic coverage leaves external_timestamp_verified,
trust_independence_verified, revocation_checked, enrollment_authorized and
scientific_validation false. It does not repair late/missing observations,
change the five preserved historical records, or waive 100+100 independent
calibration and holdout. No retroactive replacements.

## Technical tests

    python -m unittest -v test_ff_timestamp_verify
    python -m unittest discover -v

Tests generate disposable synthetic RSA keys, a local synthetic TSA, and real
DER signatures in temporary directories, with positive and negative checks.
No real receipts, authority credentials, keys or observations are published.
