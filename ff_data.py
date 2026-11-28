"""Provider-neutral ingestion; no unlicensed downloads."""
from datetime import datetime
from statistics import mean

def timestamp(value):
    t = datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.utcoffset() is None:
        raise ValueError("Timezone required")
    return t

def features(match, history, as_of, minimum=3):
    cutoff = timestamp(as_of)
    if cutoff >= timestamp(match["kickoff"]):
        raise ValueError("Not prospective")
    eligible = {}
    for row in history:
        if row["competition"] != match["competition"] or row["season"] != match["season"]:
            continue
        if row["status"] != "FINISHED" or timestamp(row["observed_at"]) > cutoff or timestamp(row["kickoff"]) >= cutoff:
            continue
        if row["id"] == match["id"]:
            continue
        if row["id"] in eligible and eligible[row["id"]] != row:
            raise ValueError("Conflicting duplicate")
        eligible[row["id"]] = row
    h = [r for r in eligible.values() if r["home"] == match["home"]]
    a = [r for r in eligible.values() if r["away"] == match["away"]]
    if min(len(h),len(a)) < minimum:
        raise ValueError("Insufficient venue history")
    return dict(home_scored=mean(r["home_goals"] for r in h),
                away_conceded=mean(r["home_goals"] for r in a),
                away_scored=mean(r["away_goals"] for r in a),
                home_conceded=mean(r["away_goals"] for r in h),
                home_n=len(h),away_n=len(a),
                history_ids=sorted({r["id"] for r in h+a}))
