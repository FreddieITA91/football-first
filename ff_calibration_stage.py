"""Offline research only. No prospective output or retrospective reconstruction."""
from ff_calibration import fit,apply
from ff_metrics import evaluate
from ff_data import timestamp

def assess(rows):
    ordered=sorted(rows,key=lambda r:(timestamp(r["kickoff"]),r["id"]))
    if len({r["id"] for r in ordered})!=len(ordered):
        raise ValueError("Duplicate observation")
    result={"calibration_n":min(len(ordered),100),"holdout_n":0,"status":"collecting_calibration"}
    if len(ordered)<100:
        return result
    calibration=ordered[:100]
    frozen=fit(calibration)
    result["status"]="awaiting_independent_frozen_holdout"
    result["calibration_metrics"]=evaluate(calibration)
    # A historical fit cannot certify that calibrated forecasts existed before kickoff.
    # Holdout evaluation requires a separately persisted ex-ante freeze and forecasts.
    return result
