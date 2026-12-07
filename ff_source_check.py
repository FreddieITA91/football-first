"""Manual, read-only subscription diagnostic: no match data or keys persisted."""
import json
import os
from datetime import datetime, timezone
from urllib.error import HTTPError
from ff_daily_fd import get, HOST

TARGETS = ("PL", "PD", "SA", "BL1", "FL1", "CL", "EL", "ECL", "DED",
           "PPL", "ELC", "WC", "EC", "BSA")


def check(token, fetch=get):
    if (not isinstance(token, str) or not token or len(token) > 256
            or not token.isascii() or any(not 33 <= ord(c) <= 126 for c in token)):
        return {"status": "credential_missing_or_invalid"}
    try:
        payload = json.loads(fetch(HOST + "/competitions", token))
        rows = payload["competitions"]
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("Invalid competition list")
        codes = sorted(c for c in TARGETS if any(r.get("code") == c for r in rows))
        return {"status": "subscription_list_ok", "listed_target_codes": codes,
                "unlisted_target_codes": sorted(set(TARGETS) - set(codes)),
                "match_endpoint_access_verified": False}
    except HTTPError as exc:
        return {"status": "http_error", "code": exc.code}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"status": "invalid_or_unavailable"}


def main():
    report = check(os.environ.get("FF_FD_TOKEN"))
    report.update(checked_at=datetime.now(timezone.utc).isoformat(),
                  live_collection=False, scientific_enrollment=False,
                  attribution="Football data provided by the Football-Data.org API")
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "subscription_list_ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
