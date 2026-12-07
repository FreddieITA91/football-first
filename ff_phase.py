"""Read-only lifecycle controller. Never authorizes enrollment."""
def assess(original_count, matched_count, holdout, evidence, *, fresh_cohort_authorized=False):
    recorded=holdout.get("recorded",0)
    verified=holdout.get("verified",0)
    if not 0<=matched_count<=original_count<=100 or not 0<=verified<=recorded<=100:
        raise ValueError("Invalid cohort counts")
    if recorded and matched_count!=100:
        raise ValueError("Holdout before completed calibration")
    if verified==100:
        if holdout.get("status")!="complete_pending_external_audit":
            raise ValueError("Missing terminal evaluation")
        phase="complete_pending_external_audit"
    elif recorded==100:
        phase="awaiting_holdout_outcomes"
    elif holdout.get("freeze_hash"):
        phase="holdout"
    elif matched_count==100:
        phase="awaiting_freeze"
    elif original_count==100:
        phase="awaiting_calibration_outcomes"
    elif not original_count:
        phase="awaiting_first_prospective_record" if fresh_cohort_authorized else "awaiting_original_registry"
    else:
        phase="calibration"
    return {"phase":phase,"calibration_remaining":100-original_count,
            "holdout_remaining":100-recorded,"collection_complete":verified==100,
            "new_enrollment_allowed":False,
            "source_pairs_reported":evidence.get("approved_pairs",0)}
