"""Block I: create RFC 3161 requests and verify the original query/response pair."""
from pathlib import Path
import tempfile
import re

from ff_anchor_audit import HEX
from ff_tsa_oid import request_policy
from ff_timestamp_verify import MAX_BYTES, field, openssl, verify_token


def check_inputs(commitment, oid):
    if not isinstance(commitment, str) or not HEX.fullmatch(commitment):
        raise ValueError("Invalid commitment")
    if not isinstance(oid, str) or not re.fullmatch(r"[0-2](?:\.[0-9]+){2,}", oid):
        raise ValueError("Numeric policy OID required")


def check_nonce(details):
    nonce = field(details, "Nonce")
    if not re.fullmatch(r"0x[0-9a-fA-F]+", nonce) or int(nonce, 16) == 0:
        raise ValueError("Nonzero request nonce required")


def make_query(commitment, oid):
    check_inputs(commitment, oid)
    with tempfile.TemporaryDirectory(prefix="ff-query-") as tmp:
        folder = Path(tmp)
        query = folder / "request.tsq"
        roots = folder / "roots.pem"
        (folder / "empty").mkdir(mode=0o700)
        openssl(["-query", "-digest", commitment, "-sha256", "-tspolicy", oid,
                 "-cert", "-out", str(query)], folder, roots)
        details = openssl(["-query", "-in", str(query), "-text"], folder, roots)
        check_nonce(details)
        return query.read_bytes()


def verify_exchange(query, token, trust, commitment, oid):
    """Check both independent digest binding and original request nonce/policy."""
    check_inputs(commitment, oid)
    for value in (query, token, trust):
        if not isinstance(value, bytes) or not 0 < len(value) <= MAX_BYTES:
            raise ValueError("Invalid evidence bytes")
    issued = verify_token(token, trust, commitment, oid)
    with tempfile.TemporaryDirectory(prefix="ff-exchange-") as tmp:
        folder = Path(tmp)
        roots = folder / "roots.pem"
        response = folder / "response.tsr"
        request = folder / "request.tsq"
        (folder / "empty").mkdir(mode=0o700)
        roots.write_bytes(trust)
        response.write_bytes(token)
        request.write_bytes(query)
        details = openssl(["-query", "-in", str(request), "-text"], folder, roots)
        check_nonce(details)
        if field(details, "Hash Algorithm") != "sha256" or request_policy(query) != oid:
            raise ValueError("Unexpected query hash or policy")
        result = openssl(["-verify", "-in", str(response), "-queryfile", str(request),
                          "-CAfile", str(roots), "-CApath", str(folder / "empty"),
                          "-CAstore", roots.as_uri(), "-attime", str(int(issued.timestamp())),
                          "-auth_level", "2"], folder, roots)
        if result.strip() != "Verification: OK":
            raise ValueError("RFC 3161 request/response mismatch")
    return issued
