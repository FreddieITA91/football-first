"""Block L: check documentary review bindings, without authenticating reviewers."""
from ff_data import timestamp
from ff_timestamp_verify import label, sha

def review_binding(review, policy, policy_bytes, crls, now):
    if not isinstance(review, dict) or review.get("cohort") != "FF-P0-C1":
        raise ValueError("Invalid independent review declaration")
    if review.get("policy_sha256") != sha(policy_bytes) or review.get("crls_sha256") != sha(crls):
        raise ValueError("Review evidence digest mismatch")
    if review.get("authority") != label(policy, "authority"):
        raise ValueError("Review authority mismatch")
    if label(review, "reviewer_id") == label(review, "operator_id"):
        raise ValueError("Declared reviewer and operator must differ")
    reviewed = timestamp(label(review, "reviewed_at"))
    if not max(timestamp(label(policy, "approved_at")),
               timestamp(label(policy, "transport_approved_at"))) <= reviewed <= now:
        raise ValueError("Review chronology invalid")
    for key in ("independence_ref", "certificate_identity_ref", "licensing_ref",
                "clock_ref", "revocation_ref", "transport_ref", "retention_ref"):
        label(review, key)
    return reviewed

def receipt_binding(receipt, review, issued, now):
    if label(receipt, "reviewer_id") != label(review, "reviewer_id"):
        raise ValueError("Receipt reviewer mismatch")
    if label(receipt, "review_ref") == label(review, "independence_ref"):
        raise ValueError("Receipt-specific review reference required")
    reviewed = timestamp(label(receipt, "reviewed_at"))
    if not issued <= reviewed <= now:
        raise ValueError("Receipt review chronology invalid")
