import sys,numpy as np,pandas as pd,collections
sys.path.insert(0,'../..')
import ff_daily_select as s, ff_daily_markets as mk
d=pd.read_pickle('m2.pkl'); d=d[d.season.between(2017,2025)&d.po.notna()]
rows=[]
for r in d.itertuples():
    P=mk.goal_markets(mk.score_matrix(*mk.implied_rates(r.sh,r.sa,r.po),-0.05))
    y=mk.truth((int(r.FTHome),int(r.FTAway)))
    for k,p in P.items():
        if k not in y: continue
        fam=s.family(k)
        for side,q,yy in (('yes',p,y[k]),('no',1-p,1-y[k])):
            if .6<=q<=.85 and not (side=='no' and 'multigol' in k): rows.append((fam,q,yy,s.recalibrate(q,fam)))
R=pd.DataFrame(rows,columns=['fam','p','y','rec'])
g=R.groupby('fam').agg(n=('y','size'),raw=('p','mean'),recal=('rec','mean'),freq=('y','mean'))
g['brier_raw']=R.assign(b=(R.p-R.y)**2).groupby('fam').b.mean(); g['brier_rec']=R.assign(b=(R.rec-R.y)**2).groupby('fam').b.mean()
print(g.round(4))
