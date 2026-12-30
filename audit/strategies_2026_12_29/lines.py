"""Per-line check of the count models on eleven seasons (docs/daily_shadow.md, 2026-12-30).

usage: PYTHONPATH=. python3 audit/strategies_2026_12_29/lines.py CSV_DIR   (files as in strategies.py)
Every match is forecast from the matches of earlier days only. Prints stated against landed overs per line.
"""
import collections
import csv
import functools
import glob
import os
import sys
from datetime import datetime
from multiprocessing import Pool
from statistics import mean

import ff_daily_model as mo
import ff_daily_select as S

C={'shots':('HS','AS'),'shots_on_target':('HST','AST'),'corners':('HC','AC'),'fouls':('HF','AF')}
def one(f):
    R=[]
    for r in csv.DictReader(open(f,encoding='utf-8-sig',errors='replace')):
        try:
            d=r['Date'];d=datetime.strptime(d,'%d/%m/%Y' if len(d)==10 else '%d/%m/%y').date().isoformat(); m={'d':d,'h':r['HomeTeam'],'a':r['AwayTeam'],'g':(int(r['FTHG']),int(r['FTAG']))}
        except (KeyError,ValueError,TypeError): continue
        for k,(x,y) in C.items():
            try: m[k]=(int(float(r[x])),int(float(r[y])))
            except (KeyError,ValueError,TypeError): m[k]=None
        try: m['cards']=(int(float(r['HY']))+int(float(r['HR'])),int(float(r['AY']))+int(float(r['AR'])))
        except (KeyError,ValueError,TypeError): m['cards']=None
        o=None
        for p in(('AvgH','AvgD','AvgA'),('BbAvH','BbAvD','BbAvA'),('B365H','B365D','B365A')):
            try: o=[float(r[c]) for c in p]; break
            except (KeyError,ValueError,TypeError): pass
        m['f']=mo.shin(o) if o else None; R.append(m)
    R.sort(key=lambda m:m['d']); out=[]; H=collections.defaultdict(list);A=collections.defaultdict(list);T=collections.defaultdict(list);G=[];i=0
    while i<len(R):
        j=i
        while j<len(R) and R[j]['d']==R[i]['d']: j+=1
        lg={k:(lambda z:(mean(v[0] for v in z),mean(v[1] for v in z)) if len(z)>=20 else S.prior(k))([g[k] for g in G if g[k]]) for k in(*C,'cards')}
        for m in R[i:j]:
            st={}
            for k in(*C,'cards'):
                h=[x[k] for x in H[m['h']][-8:] if x[k]];a=[x[k] for x in A[m['a']][-8:] if x[k]]
                st[k]=((mean(v[0] for v in h),mean(v[0] for v in a),mean(v[1] for v in a),mean(v[1] for v in h)),(len(h),len(a)),lg[k]) if len(h)>=3 and len(a)>=3 else None
            e={}
            for kind,(fi,cr) in S.FIELDS.items():
                if not st[fi] or not st[cr] or not m[fi] or not m['f']: continue
                rec=None
                if kind=='cards':
                    rec=[]
                    for t in(m['h'],m['a']):
                        z=[(x['cards'] if x['h']==t else x['cards'][::-1]) for x in T[t] if x['cards']][-10:]
                        rec.append((mean(v[0] for v in z),mean(v[1] for v in z)) if len(z)>=5 else None)
                if rec and None not in rec: e[kind]=(*S.expected_cards_v3(st[fi],st[cr],m['f'],rec,len(T[m['h']])/34),'cards_v3',m[fi])
                else: e[kind]=(*S.expected_v2(kind,st[fi],st[cr],m['f']),None,m[fi])
            if e: out.append((os.path.basename(f)[:-4],m['d'],e))
        for m in R[i:j]: H[m['h']].append(m);A[m['a']].append(m);T[m['h']].append(m);T[m['a']].append(m);G.append(m)
        i=j
    return out
@functools.lru_cache(None)
def lines(kind, home, away, model):
    return S.probabilities(kind, home, away, model)


def main(folder):
    with Pool() as pool:
        rows = [x for part in pool.imap_unordered(one, sorted(glob.glob(os.path.join(folder, "*.csv")))) for x in part]
    print(len(rows), "matches")
    acc = collections.defaultdict(list)
    for name, _, kinds in rows:
        half = "2015-20" if name[:4] < "2000" else "2026-27" if name[:4] == "2627" else "2020-26"
        for kind, (h, a, model, seen) in kinds.items():
            step = 20 if kind == "cards" else 10  # Rounded means, so that equal cases are computed once.
            for key, p in lines(kind, round(h * step) / step, round(a * step) / step, model).items():
                n = seen[0] if key.startswith("home_") else seen[1] if key.startswith("away_") else sum(seen)
                acc[key, half].append((p, n > float(key.rsplit("_", 1)[1])))
    for (key, half), z in sorted(acc.items()):
        p, hit = mean(x[0] for x in z), mean(x[1] for x in z)
        print(f"{key:24} {half} n={len(z):6} stated {p:.1%} landed {hit:.1%} gap {100 * (hit - p):+.1f}")


if __name__ == "__main__":
    main(sys.argv[1])
