"""Block K: offline CRL verification with explicitly retained review evidence."""
from pathlib import Path
import tempfile
import re
from ff_timestamp_verify import openssl, MAX_BYTES

def verify_crls(token, trust, crls, commitment, issued, now):
    """Conservative full-chain CRL check at audit time, not historical proof."""
    if not isinstance(crls, bytes) or not 0 < len(crls) <= MAX_BYTES:
        raise ValueError("Invalid CRL evidence")
    if not re.fullmatch(rb"\s*(?:-----BEGIN X509 CRL-----\s+[A-Za-z0-9+/=\r\n]+-----END X509 CRL-----\s*)+", crls):
        raise ValueError("Only PEM CRLs permitted")
    if now < issued:
        raise ValueError("Audit precedes timestamp")
    with tempfile.TemporaryDirectory(prefix="ff-crl-") as tmp:
        folder = Path(tmp)
        roots = folder / "roots.pem"
        bundle = folder / "bundle.pem"
        response = folder / "response.tsr"
        (folder / "empty").mkdir(mode=0o700)
        roots.write_bytes(trust)
        bundle.write_bytes(trust + b"\n" + crls)
        response.write_bytes(token)
        result = openssl(["-verify", "-in", str(response), "-digest", commitment,
                          "-CAfile", str(bundle), "-CApath", str(folder / "empty"),
                          "-CAstore", roots.as_uri(), "-attime", str(int(now.timestamp())),
                          "-auth_level", "2", "-crl_check_all"], folder, roots)
        if result.strip() != "Verification: OK":
            raise ValueError("Full-chain CRL verification failed")
