"""Block J: explicit, one-commitment TSA submission on a private host."""
import argparse
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
import ssl
from urllib.parse import urlsplit

from ff_anchor_audit import commitments
from ff_data import timestamp
from ff_operations import backup_root, locked_state
from ff_private_runner import sync_dir
from ff_timestamp_verify import MAX_BYTES, label, read_private, sha
from ff_timestamp_exchange import check_inputs, make_query, verify_exchange


def endpoint(value):
    p = urlsplit(value)
    if (p.scheme != "https" or not p.hostname or p.username or p.password
            or p.fragment or p.query or p.port not in (443, None)
            or not p.path or not p.path.startswith("/") or not p.hostname.isascii()):
        raise ValueError("Reviewed HTTPS endpoint on port 443 required")
    return p


def post(url, query):
    p = endpoint(url)
    connection = http.client.HTTPSConnection(p.hostname, 443, timeout=10,
                                             context=ssl.create_default_context())
    try:
        connection.request("POST", p.path, body=query, headers={
            "Content-Type": "application/timestamp-query",
            "Accept": "application/timestamp-reply",
            "Accept-Encoding": "identity", "Connection": "close"})
        response = connection.getresponse()
        if (response.status != 200
                or response.headers.get_content_type() != "application/timestamp-reply"
                or response.headers.get("Content-Encoding", "identity") != "identity"):
            raise ValueError("Unexpected TSA HTTP response")
        data = response.read(MAX_BYTES + 1)
        if not 0 < len(data) <= MAX_BYTES:
            raise ValueError("Invalid TSA response length")
        return data
    finally:
        connection.close()


def retain(path, data):
    # Exclusive creation; interrupted writes must be investigated, never replaced.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    sync_dir(path.parent)


def submit(state, evidence, commitment, *, confirmed=False, transport=post,
           clock=lambda: datetime.now(timezone.utc)):
    if not confirmed:
        raise ValueError("Explicit operator confirmation required")
    with locked_state(state) as root:
        folder = backup_root(evidence)
        if folder == root or root in folder.parents or folder in root.parents:
            raise ValueError("Evidence and research state must be separate")
        policy = json.loads(read_private(folder / "policy.json"))
        if not isinstance(policy, dict) or policy.get("cohort") != "FF-P0-C1":
            raise ValueError("Invalid trust policy")
        label(policy, "authority")
        label(policy, "review_ref")
        label(policy, "transport_review_ref")
        url = label(policy, "tsa_url")
        endpoint(url)
        oid = label(policy, "policy_oid")
        check_inputs(commitment, oid)
        approved = timestamp(label(policy, "approved_at"))
        transport_approved = timestamp(label(policy, "transport_approved_at"))
        margin = policy.get("clock_error_seconds")
        if type(margin) is not int or not 1 <= margin <= 300:
            raise ValueError("Invalid clock margin")
        delta = timedelta(seconds=margin)
        trust = read_private(folder / "roots.pem")
        if sha(trust) != policy.get("roots_sha256"):
            raise ValueError("Trust bundle digest mismatch")
        rows = commitments(root)
        if commitment not in rows:
            raise ValueError("Unknown commitment")
        _, start, end = rows[commitment]
        now = clock()
        if not max(start, approved, transport_approved) <= now - delta or now + delta >= end:
            raise ValueError("Outside prospective submission window")
        qpath = folder / (commitment + ".tsq")
        rpath = folder / (commitment + ".tsr")
        if any(p.exists() or p.is_symlink() for p in (qpath, rpath)):
            raise ValueError("Existing evidence or interrupted attempt: manual review required")
        query = make_query(commitment, oid)
        retain(qpath, query)
        # Recheck after query preparation; never submit after cutoff.
        sent = clock()
        if not max(start, approved, transport_approved) <= sent - delta or sent + delta >= end:
            raise ValueError("Submission window closed")
        token = transport(url, query)
        if not isinstance(token, bytes) or not 0 < len(token) <= MAX_BYTES:
            raise ValueError("Invalid TSA response bytes")
        retain(rpath, token)
        issued = verify_exchange(query, token, trust, commitment, oid)
        received = clock()
        if (max(start, approved, transport_approved) > issued - delta
                or issued + delta >= end or issued < sent - delta
                or issued > received + delta or received >= end):
            raise ValueError("Timestamp exchange outside prospective window")
        # No receipt declaration is generated. The operator must independently review.
        return {"cohort": "FF-P0-C1", "query_response_verified": True,
                "review_pending": True, "external_timestamp_verified": False,
                "enrollment_authorized": False, "scientific_validation": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--commitment", required=True)
    parser.add_argument("--confirm-submit", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    result = submit(args.state, args.evidence, args.commitment,
                    confirmed=args.confirm_submit)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
