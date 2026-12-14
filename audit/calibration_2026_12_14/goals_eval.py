import sys,numpy as np,pandas as pd,collections
sys.path.insert(0,'../..')
import ff_daily_select as s, ff_daily_markets as mk
d=pd.read_pickle('m2.pkl'); d=d[d.season.between(2017,2023)&d.po.notna()]
acc=collections.defaultdict(lambda:[0,0.0,0.0,0.0,0.0])  # n, brier raw, brier table, sum raw, sum y
for r in d.itertuples():
    for src,(h,a) in (('prop',(r.ph,r.pa)),):
        P=mk.goal_markets(mk.score_matrix(*mk.implied_rates(h,a,r.po),-0.05))
        y=mk.truth((int(r.FTHome),int(r.FTAway)))
        for k,p in P.items():
            if k not in y or k not in s.PARAMS['calibration']: continue
            c=s.calibrated(k,p); a=acc[k]; a[0]+=1; a[1]+=(p-y[k])**2; a[2]+=(c-y[k])**2; a[3]+=p; a[4]+=y[k]
tot=[0,0,0]
for k,a in sorted(acc.items()):
    n=a[0]; print(f'{k:20s} n={n} raw {a[1]/n:.5f} table {a[2]/n:.5f} diff {(a[2]-a[1])/n*1000:+.2f}e-3  mean p {a[3]/n:.3f} freq {a[4]/n:.3f}')
    tot[0]+=n;tot[1]+=a[1];tot[2]+=a[2]
print('ALL goal keys raw %.5f table %.5f'%(tot[1]/tot[0],tot[2]/tot[0]))
