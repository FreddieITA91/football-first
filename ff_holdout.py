"""Offline holdout integrity and scoring; never enrolls or refits a model."""
import json
import math
from pathlib import Path
from ff_calibration import apply
from ff_data import timestamp
from ff_registry import digest, read
from ff_outcomes import join
from ff_metrics import evaluate


def _ordered(rows):
    return sorted(rows, key=lambda r: (timestamp(r["kickoff"]), r["id"]))


def _metrics(rows):
    result = evaluate(rows)
    result["accuracy"] = sum((r["probability"] >= .5) == bool(r["outcome"])
                             for r in rows) / len(rows)
    result["ece"] = sum(b["count"] * abs(b["predicted"] - b["observed"])
                        for b in result["reliability"]) / len(rows)
    return result


def assess(root=Path(".")):
    root = Path(root)
    data = root / "data"
    freeze_path = data / "calibration_freeze.json"
    ledger = data / "holdout_observations.jsonl"
    originals = read(ledger)
    report = {"target": 100, "recorded": len(originals), "verified": 0,
              "status": "awaiting_freeze", "metrics": None,
              "official_validation": False}
    if not freeze_path.exists():
        if originals:
            raise ValueError("Holdout exists without calibration freeze")
        return report
    item = json.loads(freeze_path.read_text())
    body = item["body"]
    if digest(body) != item["hash"] or body["version"] != "FF-P0":
        raise ValueError("Invalid calibration freeze")
    frozen_at = timestamp(body["frozen_at"])
    ids = body["ids"]
    params = body["parameters"]
    if (len(ids) != 100 or len(set(ids)) != 100 or params["n"] != 100
            or any(not math.isfinite(params[k]) for k in ("intercept", "slope", "penalty"))
            or params["penalty"] <= 0):
        raise ValueError("Invalid calibration parameters or cohort")
    outcome_path = data / "verified_outcomes.json"
    outcomes = json.loads(outcome_path.read_text()) if outcome_path.exists() else []
    calibration_ledger = data / "original_observations.jsonl"
    calibration_originals = read(calibration_ledger)
    calibration = _ordered(join(calibration_ledger, outcomes))
    if (len(calibration) != 100 or [r["id"] for r in calibration] != ids
            or digest(calibration) != body["cohort_hash"]):
        raise ValueError("Freeze does not match verified calibration cohort")
    # Every calibration outcome must have been available at freeze time.
    known_at = {r["id"]: timestamp(r["observed_at"]) for r in outcomes
                if r.get("outcome_verified") is True and r.get("status") == "FINISHED"
                and len(set(r.get("verification_sources", []))) >= 2}
    if any(known_at[r["id"]] > frozen_at or timestamp(r["kickoff"]) >= frozen_at
           for r in calibration):
        raise ValueError("Calibration outcome unavailable at freeze")
    if len(originals) > 100:
        raise ValueError("Holdout exceeds predeclared sample size")
    calibration_ids = {e["body"]["id"] for e in calibration_originals}
    last = None
    for entry in originals:
        b = entry["body"]
        key = (timestamp(b["kickoff"]), b["id"])
        if b["id"] in calibration_ids or (last is not None and key <= last):
            raise ValueError("Overlapping or nonchronological holdout")
        last = key
        if not (frozen_at <= timestamp(b["prediction_at"]) < key[0]):
            raise ValueError("Invalid holdout chronology")
        if b["version"] != "FF-P0" or b["freeze_hash"] != item["hash"]:
            raise ValueError("Holdout model or freeze mismatch")
        raw = b["probabilities"]["total_ge_3"]
        calibrated = b["calibrated_probability"]
        if (type(calibrated) not in (float, int) or not 0 <= calibrated <= 1
                or not math.isclose(calibrated, apply(raw, params), rel_tol=0, abs_tol=1e-12)):
            raise ValueError("Stored calibrated probability mismatch")
    matched = join(ledger, outcomes)
    report.update(verified=len(matched), freeze_hash=item["hash"],
                  status="collecting_holdout")
    # No interim scores: prevent tuning against a partially observed holdout.
    if len(matched) == len(originals) == 100:
        lookup = {e["body"]["id"]: e["body"] for e in originals}
        adjusted = [dict(r, probability=lookup[r["id"]]["calibrated_probability"])
                    for r in matched]
        report.update(status="complete_pending_external_audit",
                      metrics={"raw": _metrics(matched), "calibrated": _metrics(adjusted)})
    return report
