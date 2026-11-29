"""Append-only correction lifecycle. Recorded claims are not external certification."""
import json
import os
from pathlib import Path
from collections import Counter
from ff_registry import read, digest
from ff_data import timestamp
from ff_provenance import nonempty, sha

CATEGORIES = {"methodology", "data", "statistical_variability", "undetermined"}
STAGES = ("identified", "implemented", "validation_documented")


def replay(events):
    state = {}
    seen = set()
    for event in events:
        eid, case, stage = event["id"], event["case_id"], event["stage"]
        if not all(nonempty(event[k]) for k in ("id", "case_id", "model_version", "evidence_ref")):
            raise ValueError("Missing audit reference")
        if eid in seen or stage not in STAGES or not sha(event["evidence_hash"]):
            raise ValueError("Invalid audit event")
        seen.add(eid)
        at = timestamp(event["recorded_at"])
        prior = state.get(case)
        if prior is None:
            if stage != "identified" or event["category"] not in CATEGORIES:
                raise ValueError("Case must start with diagnosis")
            if not nonempty(event["description"]):
                raise ValueError("Missing diagnosis")
            state[case] = dict(event)
            continue
        if (STAGES.index(stage) != STAGES.index(prior["stage"]) + 1
                or at <= timestamp(prior["recorded_at"])
                or event["model_version"] != prior["model_version"]):
            raise ValueError("Invalid correction transition")
        if any(k in event for k in ("category", "description")):
            raise ValueError("Original diagnosis is immutable")
        if prior["category"] in ("statistical_variability", "undetermined"):
            raise ValueError("No corrective transition for unconfirmed error")
        if stage == "implemented":
            if (not nonempty(event["candidate_version"])
                    or event["candidate_version"] == prior["model_version"]
                    or not sha(event["implementation_hash"])):
                raise ValueError("Separate candidate and implementation evidence required")
        else:
            if (event["candidate_version"] != prior["candidate_version"]
                    or event["implementation_hash"] != prior["implementation_hash"]
                    or not sha(event["independent_validation_hash"])
                    or event["independent_validation_hash"] in (
                        prior["implementation_hash"], prior["evidence_hash"])
                    or not nonempty(event["validation_ref"])):
                raise ValueError("Independent validation evidence required")
        state[case] = dict(prior, **event)
    return state


def append(path, event):
    path = Path(path)
    items = read(path)
    replay([e["body"] for e in items] + [event])
    previous = items[-1]["hash"] if items else "GENESIS"
    entry = {"body": event, "previous": previous}
    entry["hash"] = digest(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(entry, allow_nan=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return entry["hash"]


def summary(path):
    state = replay([e["body"] for e in read(path)])
    return {"cases": len(state),
            "categories": dict(Counter(e["category"] for e in state.values())),
            "stages": dict(Counter(e["stage"] for e in state.values())),
            "externally_validated": False}
