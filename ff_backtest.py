"""Retrospective Bundesliga calibration; no live state or C1 writes."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
import argparse
from bisect import bisect_left
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import mean
import subprocess
from unicodedata import normalize
from zoneinfo import ZoneInfo
from ff_model import probabilities
from ff_calibration import logit, sigmoid

TRAIN = ("2018-19", "2019-20", "2020-21")
SELECT = ("2021-22", "2022-23", "2023-24")
STRICT_VALIDATION = "2024-25"
HOLDOUT = "2025-26"
TRAINING_MODES = ("base", "recent4", "season", "recency8", "league_shrink")
MARKETS = ("over25", "1x2", "btts")
CATEGORIES = ("home", "draw", "away")
REGIME = "retrospective_validation_only"
ZONE = ZoneInfo("Europe/Berlin")
ALIASES = {
    "1. fc heidenheim": "1. fc heidenheim 1846",
    "bayern münchen": "fc bayern münchen",
    "bor. mönchengladbach": "borussia mönchengladbach",
    "fc st. pauli": "fc st. pauli 1910",
    "vfl bochum": "vfl bochum 1848",
    "werder bremen": "sv werder bremen",
    "1899 hoffenheim": "tsg 1899 hoffenheim",
    "bayer leverkusen": "bayer 04 leverkusen",
}


def club(name):
    key = " ".join(normalize("NFKC", name).casefold().split())
    if not key:
        raise ValueError("Missing club name")
    return ALIASES.get(key, key)


def fixtures(raw, season, *, allow_undated=False):
    rows = json.loads(raw)["matches"]
    seen = set()
    for r in rows:
        if allow_undated and not r.get("date"):
            continue
        day = date.fromisoformat(r["date"])
        if not date(int(season[:4]),7,1) <= day < date(int(season[:4])+1,7,1):
            raise ValueError("Date outside season")
        home, away = club(r["team1"]), club(r["team2"])
        if home == away or (home,away) in seen:
            raise ValueError("Invalid or duplicated fixture")
        seen.add((home,away))
        score = r.get("score")
        ft = score.get("ft") if isinstance(score,dict) else None
        if ft is not None and (not isinstance(ft,list) or len(ft)!=2
                               or not all(type(v) is int and 0<=v<=40 for v in ft)):
            raise ValueError("Invalid full-time score")
        yield (day,home,away), tuple(ft) if ft is not None else None


def git(repo, *args):
    return subprocess.check_output(["git","-C",str(repo),*args],stderr=subprocess.PIPE,timeout=25)


def load(repo, rev, season, archived, league="de.1"):
    path=f"{season}/{league}.json"
    full=git(repo,"show",f"{rev}:{path}")
    final=dict(fixtures(full,season))
    expected={"de.1":18,"it.1":20}[league]
    if len(final)!=expected*(expected-1) or len({home for _,home,_ in final})!=expected:
        raise ValueError(f"{season}: unexpected fixture or team count")
    history = []
    undated = 0
    if archived:
        log=git(repo,"log","--first-parent","--full-history","--reverse","--format=%ct %H",rev,"--",path)
        available=0
        for line in log.decode().splitlines():
            t,h=line.split()
            available=max(available,int(t))
            payload=git(repo,"show",f"{h}:{path}")
            undated += sum(not r.get("date") for r in json.loads(payload)["matches"])
            history.append((available,h,dict(fixtures(payload,season,allow_undated=True))))
    return final, history, hashlib.sha256(full).hexdigest(),undated


def cut(day):
    return int(datetime.combine(day,time(),tzinfo=ZONE).astimezone(timezone.utc).timestamp())


def archive_before(revisions, day):
    i=bisect_left([r[0] for r in revisions],cut(day))-1
    return revisions[i] if i>=0 else None


def venue_samples(history, key):
    day,h,a=key
    hosts=[(d,g) for (d,x,_),g in history.items() if d<day and x==h and g is not None]
    guests=[(d,g) for (d,_,y),g in history.items() if d<day and y==a and g is not None]
    return (sorted(hosts,reverse=True), sorted(guests,reverse=True))


def inputs(pools,n,decay=1):
    vectors=[]
    for p in pools:
        sample=p[:n]
        weights=[decay**i for i in range(len(sample))]
        vectors.append([sum(w*r[1][k] for w,r in zip(weights,sample))/sum(weights) for k in (0,1)])
    (hf,ha),(aa,af)=vectors
    return hf,aa,af,ha


def predict(key, history):
    pools=venue_samples(history,key)
    if any(len(p)<3 for p in pools):
        return None
    base=inputs(pools,8)
    historic=[g for (d,_,_),g in history.items() if d<key[0] and g is not None]
    n=len(historic)
    lean=[(sum(g[i] for g in historic)+18*prior)/(n+18) for i,prior in enumerate((1.5,1.2))]
    strengths=[min(8,len(p))/(min(8,len(p))+4) for p in pools]
    # The four inputs are home scored, away conceded, away scored, home conceded.
    pooled=[weight*x+(1-weight)*prior for x,weight,prior in
            zip(base,(strengths[0],strengths[1],strengths[1],strengths[0]),(lean[0],lean[0],lean[1],lean[1]))]
    variants={"base":base,"recent4":inputs(pools,4),"season":inputs(pools,17),
              "recency8":inputs(pools,8,.82),"league_shrink":pooled}
    return {name:probabilities(*values) for name,values in variants.items()}


def replay(final, revisions=None):
    rows, skipped = [], Counter()
    for key, actual in sorted(final.items()):
        day=key[0]
        if revisions is not None:
            snapshot=archive_before(revisions,day)
            if snapshot is None:
                skipped["no_earlier_archive"]+=1
                continue
            t,sha,history=snapshot
            if key not in history or history[key] is not None:
                skipped["fixture_not_listed_or_already_scored"]+=1
                continue
        else:
            t,sha=None,None
            # Sensitivity only: excludes both match day and the preceding calendar day.
            history={k:g for k,g in final.items() if k[0]<=day-timedelta(days=2)}
        estimates=predict(key,history)
        if estimates is None:
            skipped["insufficient_venue_history"]+=1
            continue
        if actual is None:
            skipped["no_final_label"]+=1
            continue
        rows.append((key,actual,estimates,t,sha))
    return rows,dict(skipped)


def outcome(score, market):
    h,a=score
    if market=="1x2":
        return 0 if h>a else 2 if h<a else 1
    return int(h+a>=3) if market=="over25" else int(h>0 and a>0)


def vector(p, market):
    if market=="1x2":
        return tuple(p[k] for k in CATEGORIES)
    y=p["total_ge_3"] if market=="over25" else p["both_score"]
    return (1-y,y)


def loss(p,y):
    # On a binary event report conventional Brier, not twice the binary error.
    return (sum((x-(i==y))**2 for i,x in enumerate(p))/(2 if len(p)==2 else 1),
            -math.log(max(1e-12,p[y])))


def temper(p,t):
    weights=[max(1e-12,x)**(1/t) for x in p]
    return tuple(x/sum(weights) for x in weights)


def calibrate(rows, market):
    ps=[vector(r[2]["base"],market) for r in rows]
    ys=[outcome(r[1],market) for r in rows]
    if len(ys)<100 or len(set(ys))!=len(ps[0]):
        raise ValueError(f"{market}: insufficient training coverage")
    counts=Counter(ys)
    constant=tuple((counts[i]+1)/(len(ys)+len(ps[0])) for i in range(len(ps[0])))
    if market=="1x2":
        ts=(.8,.9,1,1.1,1.25,1.5)
        t=min(ts,key=lambda t:sum(loss(temper(p,t),y)[1] for p,y in zip(ps,ys)))
        return {"temperature":t,"constant":constant,"train_n":len(ys)}
    xs=[logit(p[1]) for p in ps]
    a,b=0.,1.
    penalty=12
    for _ in range(60):
        prob=[sigmoid(a+b*x) for x in xs]
        w=[p*(1-p) for p in prob]
        g=(sum(p-y for p,y in zip(prob,ys))+penalty*a,
           sum((p-y)*x for p,y,x in zip(prob,ys,xs))+penalty*(b-1))
        hh,ha,aa=sum(w)+penalty,sum(v*x for v,x in zip(w,xs)),sum(v*x*x for v,x in zip(w,xs))+penalty
        det=hh*aa-ha*ha
        da,db=(aa*g[0]-ha*g[1])/det,(hh*g[1]-ha*g[0])/det
        a-=da
        b-=db
        if max(abs(da),abs(db))<1e-8:
            if not 0<b<3:
                raise ValueError("Binary calibration not monotone or unstable")
            return {"intercept":a,"slope":b,"constant":constant,"train_n":len(ys)}
    raise ValueError("Binary calibration did not converge")


def prob(row,market,name,cal):
    estimates=row[2]
    if name=="frequency":
        return cal["constant"]
    if name=="calibrated_base":
        p=vector(estimates["base"],market)
        if market=="1x2":
            return temper(p,cal["temperature"])
        v=sigmoid(cal["intercept"]+cal["slope"]*logit(p[1]))
        return 1-v,v
    return vector(estimates[name],market)


def metrics(rows,market,name,cal):
    if not rows:
        return None
    ys=[outcome(r[1],market) for r in rows]
    ps=[prob(row,market,name,cal) for row in rows]
    L=[loss(p,y) for p,y in zip(ps,ys)]
    m={"n":len(rows),"brier":mean(t[0] for t in L),"logloss":mean(t[1] for t in L),
       "mean_probabilities":[mean(c) for c in zip(*ps)],
       "event_frequencies":[ys.count(i)/len(ys) for i in range(len(ps[0]))]}
    if market=="1x2":
        m["hit_rate"]=mean(max(range(3),key=p.__getitem__)==y for p,y in zip(ps,ys))
    return m


def paired_interval(rows, and_market, name, cal):
    bins=defaultdict(list)
    for row in rows:
        day=row[0][0]
        week=(day.isocalendar().year,day.isocalendar().week)
        y=outcome(row[1],and_market)
        bins[week].append(loss(prob(row,and_market,"base",cal),y)[0]
                          -loss(prob(row,and_market,name,cal),y)[0])
    groups=[(sum(v),len(v)) for _,v in sorted(bins.items())]
    if len(groups)<12:
        return None
    rng=random.Random(3107)
    values=[]
    for _ in range(2000):
        sample=rng.choices(groups,k=len(groups))
        values.append(sum(s[0] for s in sample)/sum(s[1] for s in sample))
    ordered=sorted(values)
    return [ordered[49],ordered[1949]]


def lift(baseline,challenger):
    return {k:baseline[k]-challenger[k] for k in ("brier","logloss")}


def assess(bundles):
    train=[r for s in TRAIN for r in bundles[s]["date_replay"]]
    dev=[r for s in SELECT for r in bundles[s]["date_replay"]]
    validation=bundles[STRICT_VALIDATION]["archive_replay"]
    test=bundles[HOLDOUT]["archive_replay"]
    test_proxy=bundles[HOLDOUT]["date_replay"]
    output={}
    for market in MARKETS:
        cal=calibrate(train,market)
        opts=("base","recent4","season","recency8","league_shrink","calibrated_base")
        development={k:metrics(dev,market,k,cal) for k in opts+("frequency",)}
        baseline=development["base"]
        qualifying=[k for k in opts[1:] if all(v>=.003 for v in lift(baseline,development[k]).values())]
        selected=min(qualifying,key=lambda k:development[k]["brier"]) if qualifying else "base"
        val_scores={k:metrics(validation,market,k,cal) for k in dict.fromkeys(("base",selected,"frequency"))}
        passed=(selected!="base" and len(validation)>=100 and all(v>0 for v in
                lift(val_scores["base"],val_scores[selected]).values()))
        locked=selected if passed else "base"
        final_scores={k:metrics(test,market,k,cal) for k in dict.fromkeys(("base",locked,"frequency"))}
        holdout_proxy={k:metrics(test_proxy,market,k,cal) for k in dict.fromkeys(("base",locked,"frequency"))}
        improvement=lift(final_scores["base"],final_scores[locked]) if final_scores["base"] else None
        interval=paired_interval(test,market,locked,cal) if locked!="base" else None
        status=("recommend_shadow_review" if len(test)>=100 and improvement and interval
                and all(v>0 for v in improvement.values()) and interval[0]>0
                else "retain_baseline")
        output[market]={"train":cal,"development":development,"development_choice":selected,
                        "archive_validation":val_scores,"locked_for_final":locked,
                        "archive_holdout":final_scores,"date_only_holdout_sensitivity":holdout_proxy,
                        "archive_holdout_gain":improvement,"paired_week_bootstrap_95":interval,
                        "decision":status}
    return output


def cross_league(repo,rev):
    """Fixed transfer check. Never tunes a rule nor feeds Bundesliga decisions."""
    output={}
    for season in (STRICT_VALIDATION,HOLDOUT):
        final,versions,digest,_=load(repo,rev,season,True,"it.1")
        rows,skipped=replay(final,versions)
        base=metrics(rows,"1x2","base",None)
        candidate=metrics(rows,"1x2","season",None)
        output[season]={"scheduled":len(final),"known_final":sum(v is not None for v in final.values()),
                        "final_sha256":digest,"archive_n":len(rows),"skipped":skipped,
                        "base":base,"fixed_season_rule":candidate,
                        "gain":lift(base,candidate) if base and candidate else None,
                        "paired_week_bootstrap_95":paired_interval(rows,"1x2","season",None)}
    return {"competition":"SA","tuned_on_italy":False,"eligible_for_live_promotion":False,"seasons":output}


def evaluate(repo, rev):
    if not isinstance(rev,str) or len(rev)!=40 or any(c not in "0123456789abcdef" for c in rev):
        raise ValueError("Pin a full OpenFootball commit SHA")
    if git(repo,"rev-parse","--is-shallow-repository").strip()!=b"false":
        raise ValueError("A full upstream history is required")
    if git(repo,"rev-parse","--verify",rev+"^{commit}").decode().strip()!=rev:
        raise ValueError("Pinned commit unavailable")
    stages={}
    provenance={}
    for season in (*TRAIN,*SELECT,STRICT_VALIDATION,HOLDOUT):
        final, revisions, digest, undated=load(repo,rev,season,season in (STRICT_VALIDATION,HOLDOUT))
        date_rows, date_skips=replay(final)
        archive_rows, archive_skips=replay(final,revisions) if revisions else ([],{})
        stages[season]={"date_replay":date_rows,"archive_replay":archive_rows}
        provenance[season]={"scheduled":len(final),"known_final":sum(v is not None for v in final.values()),
                            "final_blob_sha256":digest,"archived_versions":len(revisions),"archive_undated_rows":undated,
                            "date_replay_n":len(date_rows),"date_replay_skipped":date_skips,
                            "archive_replay_n":len(archive_rows),"archive_replay_skipped":archive_skips,
                            "archive_revisions_used":sorted({r[4] for r in archive_rows})}
    result=assess(stages)
    examples=[]
    for row in stages[HOLDOUT]["archive_replay"][:3]:
        key,score,_,t,h=row
        examples.append({"date":key[0].isoformat(),"home":key[1],"away":key[2],
                         "pre_day_archive_utc":datetime.fromtimestamp(t,timezone.utc).isoformat(),
                         "pre_day_archive_revision":h,"actual_score":score,
                         "locked_probabilities":{m:prob(row,m,result[m]["locked_for_final"],result[m]["train"])
                                                 for m in MARKETS}})
    return {"scope":REGIME,"competition":"BL1","source_repo":"https://github.com/openfootball/football.json",
            "source_commit":rev,"train":TRAIN,"development":SELECT,
            "archive_validation_season":STRICT_VALIDATION,"archive_holdout_season":HOLDOUT,
            "kickoff_cutoff":"00:00 Europe/Berlin; archive commit strictly earlier",
            "date_only_assumption":"Prior results only through D-2; actual publication not established",
            "excluded_features":["market_odds","market_movement","xg","players","lineups","team_news"],
            "coverage":provenance,"markets":result,"holdout_examples":examples,
            "non_tuned_serie_a_transfer":cross_league(repo,rev),
            "live_strategy_modified":False,"scientific_observations_added":0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",required=True,type=Path)
    parser.add_argument("--commit",required=True)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    report=evaluate(args.archive,args.commit)
    args.output.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
    print(json.dumps({market:{"choice":x["locked_for_final"],"decision":x["decision"]}
                      for market,x in report["markets"].items()}))


if __name__=="__main__":
    main()
