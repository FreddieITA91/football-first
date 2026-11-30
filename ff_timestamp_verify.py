"""Block H: offline RFC 3161 verification against explicitly reviewed trust material."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ff_anchor_audit import commitments, HEX
from ff_data import timestamp
from ff_operations import backup_root, locked_state, private_file

MAX_BYTES = 4 * 1024 * 1024
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def read_private(path):
    with private_file(path).open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Empty or oversized evidence file")
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def label(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing review provenance")
    return value


def signed_time(text):
    # OpenSSL C-locale textual form; reject unsupported precision/formats.
    m = re.fullmatch(r"([A-Z][a-z]{2}) +(\d{1,2}) (\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))? (\d{4}) GMT", text)
    if not m or m[1] not in MONTHS:
        raise ValueError("Unsupported signed timestamp format")
    return datetime(int(m[7]), MONTHS.index(m[1]) + 1, int(m[2]),
                    int(m[3]), int(m[4]), int(m[5]),
                    int((m[6] or "").ljust(6, "0")), tzinfo=timezone.utc)


def field(text, name):
    values = re.findall(r"^" + re.escape(name) + r": (.+)$", text, re.MULTILINE)
    if len(values) != 1:
        raise ValueError("Missing or ambiguous timestamp field")
    return values[0].strip()


def openssl(args, directory, roots):
    binary = shutil.which("openssl", path=os.defpath)
    if not binary:
        raise ValueError("OpenSSL unavailable")
    env = {"PATH": os.defpath, "LC_ALL": "C", "TZ": "UTC",
           "OPENSSL_CONF": os.devnull, "SSL_CERT_FILE": str(roots),
           "SSL_CERT_DIR": str(directory / "empty")}
    try:
        proc = subprocess.run([binary, "ts", *args], cwd=directory, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=15, check=True)
        return proc.stdout.decode("ascii")
    except (subprocess.SubprocessError, OSError, UnicodeError) as exc:
        # Do not expose private paths, response bytes or subprocess output.
        raise ValueError("RFC 3161 OpenSSL verification failed") from None


def verify_token(token, trust, commitment, policy_oid):
    """Return signed genTime only after signature, imprint and chain checks."""
    if not isinstance(commitment, str) or not HEX.fullmatch(commitment):
        raise ValueError("Invalid commitment")
    with tempfile.TemporaryDirectory(prefix="ff-ts-") as tmp:
        directory = Path(tmp)
        roots = directory / "roots.pem"
        response = directory / "response.tsr"
        (directory / "empty").mkdir(mode=0o700)
        roots.write_bytes(trust)
        response.write_bytes(token)
        details = openssl(["-reply", "-in", str(response), "-text"], directory, roots)
        if (field(details, "Status") != "Granted."
                or field(details, "Hash Algorithm") != "sha256"
                or field(details, "Policy OID") != policy_oid):
            raise ValueError("Unsupported response status, hash or policy")
        issued = signed_time(field(details, "Time stamp"))
        result = openssl(["-verify", "-in", str(response), "-digest", commitment,
                          "-CAfile", str(roots), "-CApath", str(directory / "empty"),
                          "-CAstore", roots.as_uri(), "-attime", str(int(issued.timestamp())),
                          "-auth_level", "2"], directory, roots)
        if result.strip() != "Verification: OK":
            raise ValueError("RFC 3161 verification did not succeed")
        return issued


def audit(state, evidence, now=None, require_exchange=False, require_revocation=False,
          require_review=False):
    """Read-only check. Does not confer independence, approval or enrollment."""
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("Timezone required")
    if require_review and not require_revocation:
        raise ValueError("Review requires revocation check")
    if require_revocation and not require_exchange:
        raise ValueError("Revocation requires original exchange")
    with locked_state(state) as root:
        folder = backup_root(evidence)
        if folder == root or root in folder.parents or folder in root.parents:
            raise ValueError("Evidence and research state must be separate")
        policy_bytes = read_private(folder / "policy.json")
        policy = json.loads(policy_bytes)
        if not isinstance(policy, dict) or policy.get("cohort") != "FF-P0-C1":
            raise ValueError("Invalid trust policy")
        authority = label(policy, "authority")
        label(policy, "review_ref")
        approved = timestamp(label(policy, "approved_at"))
        if approved > now:
            raise ValueError("Future trust approval")
        oid = label(policy, "policy_oid")
        if not re.fullmatch(r"[0-2](?:\.[0-9]+){2,}", oid):
            raise ValueError("Numeric policy OID required")
        margin = policy.get("clock_error_seconds")
        if type(margin) is not int or not 1 <= margin <= 300:
            raise ValueError("Reviewed clock uncertainty of 1–300 seconds required")
        uncertainty = timedelta(seconds=margin)
        trust = read_private(folder / "roots.pem")
        if sha(trust) != policy.get("roots_sha256"):
            raise ValueError("Trust bundle digest mismatch")
        if require_revocation:
            from ff_timestamp_revocation import verify_crls
            crls = read_private(folder / "crls.pem")
            if sha(crls) != policy.get("crls_sha256"):
                raise ValueError("CRL bundle digest mismatch")
        if require_review:
            from ff_timestamp_review import review_binding, receipt_binding
            review = json.loads(read_private(folder / "independent_review.json"))
            review_binding(review, policy, policy_bytes, crls, now)
        receipts = json.loads(read_private(folder / "receipts.json"))
        if not isinstance(receipts, list):
            raise ValueError("Receipt list required")
        rows = commitments(root)
        seen = set()
        for row in receipts:
            if not isinstance(row, dict):
                raise ValueError("Invalid receipt")
            h = row.get("commitment")
            if not isinstance(h, str) or h not in rows or h in seen:
                raise ValueError("Unknown or duplicate commitment")
            if row.get("cohort") != "FF-P0-C1" or row.get("authority") != authority:
                raise ValueError("Wrong cohort or authority")
            label(row, "review_ref")
            declared = timestamp(label(row, "timestamp_at"))
            reviewed = timestamp(label(row, "reviewed_at"))
            token = read_private(folder / (h + ".tsr"))
            if sha(token) != row.get("receipt_sha256"):
                raise ValueError("Receipt token digest mismatch")
            if require_exchange:
                from ff_timestamp_exchange import verify_exchange
                query = read_private(folder / (h + ".tsq"))
                if sha(query) != row.get("query_sha256"):
                    raise ValueError("Original query digest mismatch")
                issued = verify_exchange(query, token, trust, h, oid)
            else:
                issued = verify_token(token, trust, h, oid)
            _, start, end = rows[h]
            if (declared != issued or approved > issued - uncertainty
                    or start > issued - uncertainty or issued + uncertainty >= end
                    or not issued <= reviewed <= now):
                raise ValueError("Signed time outside approved prospective window")
            if require_revocation:
                verify_crls(token, trust, crls, h, issued, now)
            if require_review:
                receipt_binding(row, review, issued, now)
            seen.add(h)
        counts = {}
        for phase in ("calibration", "holdout"):
            subset = {h for h, (p, _, _) in rows.items() if p == phase}
            missing = subset - seen
            counts[phase] = {"observations": len(subset),
                             "cryptographically_verified": len(subset & seen),
                             "missing_tokens": len(missing),
                             "missing_after_kickoff": sum(rows[h][2] <= now for h in missing)}
        return {"cohort": "FF-P0-C1", "coverage": counts,
                "all_tokens_cryptographically_verified": bool(rows) and len(seen) == len(rows),
                "all_query_responses_verified": require_exchange and bool(rows) and len(seen) == len(rows),
                "trust_independence_verified": False,
                "revocation_checked": require_revocation and bool(rows) and len(seen) == len(rows),
                "review_declarations_checked": require_review and bool(rows) and len(seen) == len(rows),
                "reviewer_identity_authenticated": False,
                "external_timestamp_verified": False, "enrollment_authorized": False,
                "scientific_validation": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--require-complete", action="store_true")
    parser.add_argument("--require-exchange", action="store_true")
    parser.add_argument("--require-revocation", action="store_true")
    parser.add_argument("--require-review", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    result = audit(args.state, args.evidence, require_exchange=args.require_exchange,
                   require_revocation=args.require_revocation, require_review=args.require_review)
    print(json.dumps(result, sort_keys=True))
    return 2 if args.require_complete and not result["all_tokens_cryptographically_verified"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
