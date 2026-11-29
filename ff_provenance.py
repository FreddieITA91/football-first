"""Offline evidence contract. No provider is implicitly approved."""
import re
from collections import defaultdict, Counter
from ff_data import timestamp
from ff_registry import digest


def sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def assess(policy, evidence):
    providers = {}
    for p in policy["providers"]:
        name = p["provider"]
        if (not nonempty(name) or name in providers or
                not nonempty(p["origin_group"]) or not nonempty(p["license_ref"])
                or not nonempty(p["approval_ref"]) or p["research_use"] is not True):
            raise ValueError("Invalid provider approval")
        timestamp(p["approved_at"])
        providers[name] = p
    pairs = set()
    for p in policy["pairs"]:
        a, b = p["providers"]
        if (a == b or a not in providers or b not in providers or
                providers[a]["origin_group"] == providers[b]["origin_group"] or
                not nonempty(p["independence_ref"])):
            raise ValueError("Invalid independence approval")
        approved = timestamp(p["approved_at"])
        if any(approved < timestamp(providers[x]["approved_at"]) for x in (a, b)):
            raise ValueError("Pair approved before provider")
        key = frozenset((a, b))
        if key in pairs:
            raise ValueError("Duplicate approved pair")
        pairs.add(key)
    pair_dates = {frozenset(p["providers"]): timestamp(p["approved_at"])
                  for p in policy["pairs"]}
    accepted = defaultdict(list)
    event_mapping = defaultdict(set)
    reasons = Counter()
    for r in evidence:
        try:
            p = providers.get(r["provider"])
            if p is None:
                raise ValueError("unapproved_provider")
            observed = timestamp(r["observed_at"])
            kickoff = timestamp(r["kickoff"])
            final = timestamp(r["final_at"])
            if observed < timestamp(p["approved_at"]):
                raise ValueError("before_provider_approval")
            if r["status"] != "FINISHED" or not kickoff < final <= observed:
                raise ValueError("not_verified_final")
            if not all(nonempty(r[k]) for k in ("id", "competition", "home_id",
                                               "away_id", "source_ref", "provider_event_id")):
                raise ValueError("missing_identity_or_source")
            if r["home_id"] == r["away_id"] or not sha(r["payload_hash"]):
                raise ValueError("invalid_identity_or_hash")
            score = r["score"]
            if not isinstance(score, list) or len(score) != 2 or any(type(x) is not int or x < 0 for x in score):
                raise ValueError("invalid_score")
            accepted[r["id"]].append(r)
            event_mapping[(r["provider"], r["provider_event_id"])].add(r["id"])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            known = {"unapproved_provider", "before_provider_approval", "not_verified_final",
                     "missing_identity_or_source", "invalid_identity_or_hash", "invalid_score"}
            reasons[str(exc) if str(exc) in known else "malformed_evidence"] += 1
    verified = []
    conflicts = 0
    insufficient = 0
    ambiguous_ids = set().union(*(ids for ids in event_mapping.values() if len(ids) > 1))
    for match_id, rows in sorted(accepted.items()):
        if match_id in ambiguous_ids:
            conflicts += 1
            continue
        signatures = {(r["competition"], r["home_id"], r["away_id"],
                       timestamp(r["kickoff"]), tuple(r["score"])) for r in rows}
        provider_events = defaultdict(set)
        for r in rows:
            provider_events[r["provider"]].add(r["provider_event_id"])
        if len(signatures) != 1 or any(len(s) != 1 for s in provider_events.values()):
            conflicts += 1
            continue
        eligible = []
        for i, a in enumerate(rows):
            for b in rows[i+1:]:
                key = frozenset((a["provider"], b["provider"]))
                if (key in pair_dates and
                    min(timestamp(a["observed_at"]), timestamp(b["observed_at"])) >= pair_dates[key]
                    and a["payload_hash"] != b["payload_hash"]
                    and a["source_ref"] != b["source_ref"]):
                    eligible.append((a, b))
        if not eligible:
            insufficient += 1
            continue
        a, b = min(eligible, key=lambda pair: (
            max(timestamp(r["observed_at"]) for r in pair),
            sorted(digest(r) for r in pair)))
        verified.append(dict(id=match_id, kickoff=a["kickoff"], score=a["score"],
                             status="FINISHED", outcome_verified=True,
                             observed_at=max((a,b), key=lambda r: timestamp(r["observed_at"]))["observed_at"],
                             verification_sources=sorted([a["source_ref"], b["source_ref"]]),
                             verification_providers=sorted([a["provider"], b["provider"]]),
                             evidence_hashes=sorted([digest(a), digest(b)]),
                             policy_hash=digest(policy)))
    return {"matches": verified, "conflicts": conflicts, "insufficient": insufficient,
            "rejections": dict(reasons), "approved_providers": len(providers),
            "approved_pairs": len(pairs)}
