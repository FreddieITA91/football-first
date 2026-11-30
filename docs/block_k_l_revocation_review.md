# Blocks K/L — CRL checks and independent-review declarations

Scope adopted from remaining I/J technical gates. This is a conservative offline
check, not real authority selection, independent approval or deployment.

## K
On the same private host and outside the checkout retain crls.pem, containing
only PEM X509 CRLs issued by the reviewed certificate issuers. Add crls_sha256
to policy.json (digest of the exact bytes). Obtain and independently review
authentic, complete, current CRLs for the full chain; no download is performed.
The strict auditor first verifies original query/response and prospective signed
time, then checks the certificate chain with OpenSSL -crl_check_all at audit time.
Missing, expired, wrong-issuer and revoked evidence fails closed. This deliberately
also rejects certificates expired at audit time. Current CRL verification is not
historical revocation proof, does not support OCSP or delta CRLs and does not
establish completeness of publication by the issuer. Retain historical evidence
separately. Do not edit past observations or replace original query/response.

## L
Retain owner-only independent_review.json with cohort (FF-P0-C1), authority,
policy_sha256 (exact policy bytes), crls_sha256, reviewer_id, operator_id
(distinct declared identifiers), reviewed_at (aware time), independence_ref,
certificate_identity_ref, licensing_ref, clock_ref, revocation_ref, transport_ref,
retention_ref. Each receipt additionally records reviewer_id and a receipt-specific
review_ref. Re-review current policy and CRLs whenever those files change.
The tool checks consistency and chronology, not reviewer identity, actual
organizational independence, the content of references or their authenticity.

    python -m ff_timestamp_verify --state /private/ff-state --evidence /private/ff-evidence --require-complete --require-exchange --require-revocation --require-review

All flags are explicit; review requires revocation and revocation requires
original exchange. A missing receipt never counts as checked. The aggregate
flags revocation_checked and review_declarations_checked require nonempty full
coverage. Neither flag authorizes enrollment. No production service is contacted.
Keep all evidence/reports private. A genuine independent reviewer, source/provider
approval, real host setup and restore rehearsal remain external prerequisites.
The five unavailable historical records, FF-P0, FF-P0-C1 and 100+100 design
are unchanged. Scientific validation remains separate.

## Regression
    python -m unittest -v test_ff_timestamp_revocation
    python -m unittest discover -v

Disposable local certificates, signed synthetic timestamps and CRLs only.
