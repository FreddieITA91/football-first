# Blocks I and J — original RFC 3161 exchange and controlled TSA transport

Adopted scope after Block H: I adds nonce-bearing original DER requests and
strict offline verification of query/response pairs. J adds an explicitly
confirmed one-commitment HTTPS submission tool. Neither selects or approves
an authority, authenticates reviewers, or activates a production scheduler.

## I — strict offline audit

Use OpenSSL 3.x on the same private POSIX host as Blocks G/H.
For each independently reviewed receipt retain the exact original DER
TimeStampReq as COMMITMENT.tsq alongside COMMITMENT.tsr, roots.pem and
policy.json. Add query_sha256 (SHA-256 of exact original query bytes) to
the Block H receipt declaration. Do not regenerate a request for an existing
response. To check the entire declared exchange:

    python -m ff_timestamp_verify --state /private/ff-state --evidence /private/ff-evidence --require-complete --require-exchange

This checks request digest, SHA-256, policy, nonzero nonce and the signed
response against both the original query and independent ledger commitment,
using Block H trust and chronology checks. Missing, mismatched or malformed
original query evidence fails closed. Without --require-exchange the
original H audit remains available; it does not establish round-trip coverage.
all_query_responses_verified is false for an empty or incomplete ledger.
Do not replace missing original requests or late receipts retroactively.

## J — one explicit submission, not unattended operation

Before use independently approve the real TSA, its licensing, independence,
certificate identity, revocation process, reviewed clock uncertainty, network
destination and private evidence retention. The authority must support the
documented RFC 3161 response and policy. Extend private policy.json with:
- tsa_url: exact reviewed HTTPS endpoint, port 443, no credentials,
  query string or fragment. No redirects, proxy configuration or auth support.
- transport_review_ref: genuine independent review reference.
- transport_approved_at: actual timezone-aware approval date.

Use the existing G command to enumerate eligible commitments privately.
Then, only after approval and explicit operator confirmation:

    python -m ff_timestamp_submit --state /private/ff-state --evidence /private/ff-evidence --commitment COMMITMENT --confirm-submit

The tool checks local policy declarations, trust-bundle digest, prospective
chronology and the current committed ledger under the private writer lock.
It sends only the DER query (digest, algorithm, policy, nonce and certificate
request), not match metadata, sources, observations or results. The HTTP
client uses normal TLS certificate and hostname validation, accepts only
status 200 with application/timestamp-reply and identity encoding, limits
response size, and never follows redirects. The dedicated TSA signing trust
bundle is checked separately from HTTPS transport trust. Socket timeout is
10 seconds, not a hard whole-operation deadline; the signed and local times
are checked before submission and after the exchange.

The original request is exclusively created and fsynced before transmission;
the original response is exclusively created and fsynced before verification.
An interrupted attempt, invalid response or elapsed window must be reviewed
manually. Existing evidence is never overwritten or retried automatically.
No receipt declaration is generated: an independent reviewer must verify
the original evidence and record actual review provenance under Block H/I.
Operate one writer only; keep private policy and evidence unchanged during
the operation. Do not publish private files, URLs, digests or reports.

This tool does not verify DNS destination ownership, constrain resolved IPs,
implement an egress firewall or guarantee storage durability. Configure those
controls on the real host, restrict access to the private policy, and review
service/authority terms. Revocation, independent authority and reviewer
identity remain unverified. No production provider, credentials, real
receipts, actual external requests, or scheduler activation is included.

## Tests and release gates

    python -m unittest -v test_ff_timestamp_exchange
    python -m unittest discover -v

Synthetic local signing and mocked HTTP exercise the positive path, nonce
and digest mismatch, cutoff, interrupted attempts, private retention, strict
audit, explicit confirmation and redirect rejection. No real provider is
contacted by these tests.

The five unavailable historical records, FF-P0, FF-P0-C1, endpoint,
100+100 design, state, model and freeze are unchanged. External timestamp
verification, revocation, actual independent approval, deployment, actual
restore rehearsal and scientific validation remain separate gates. No local
success authorizes enrollment or establishes predictive accuracy.
