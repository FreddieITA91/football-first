import sys,numpy as np,pandas as pd
sys.path.insert(0,'../..')
import ff_daily_select as s
d=pd.read_pickle('m2.pkl'); d=d[d.season.between(2017,2025)&d.MaxHome.notna()]
cal=np.vectorize(lambda k,p: s.calibrated(k,p))
for k,c in (('home','ph'),('draw','pd'),('away','pa')): d['c'+c]=cal(k,d[c].values)
rows=[]
for o,(pc,sc,cc,yc,mx,b3) in enumerate([('ph','sh','cph','yh','MaxHome','OddHome'),('pd','sd','cpd','yd','MaxDraw','OddDraw'),('pa','sa','cpa','ya','MaxAway','OddAway')]):
    rows.append(pd.DataFrame({'out':o,'season':d.season,'p_prop':d[pc],'p_shin':d[sc],'p_eng':d[cc],'y':d[yc],'max':d[mx],'b365':d[b3]}))
R=pd.concat(rows); R=R[(R['max']>1)&(R['max']<60)]
def bt(R,pcol,price,margin=.07,floor=1.30,maxodds=None):
    need=np.maximum(1/R[pcol]*(1+margin),floor); m=R[price]>=need
    if maxodds: m&=R[price]<=maxodds
    x=R[m]; ret=np.where(x.y==1,x[price]-1,-1)
    return len(x),ret.mean() if len(x) else np.nan, (ret.std()/np.sqrt(len(x)) if len(x)>1 else np.nan)
print('overall flat-stake return of every outcome at Max price: %.4f, at b365: %.4f'%(np.where(R.y==1,R['max']-1,-1).mean(),np.where(R.y==1,R.b365-1,-1).mean()))
for pcol in ('p_eng','p_shin','p_prop'):
    for price in ('max','b365'):
        n,r,se=bt(R,pcol,price); print(f'{pcol:7s} @{price:5s}: plays {n:6d} roi {r:+.4f} ±{se:.4f}')
print('-- engine prob @max by odds band')
need=np.maximum(1/R.p_eng*1.07,1.30); P=R[R['max']>=need].copy(); P['ret']=np.where(P.y==1,P['max']-1,-1)
P['band']=pd.cut(P['max'],[1,1.5,2,3,5,8,15,60])
print(P.groupby(['band'],observed=True).ret.agg(['size','mean','sem']).round(4))
print(P.groupby('out').ret.agg(['size','mean','sem']).round(4))
print(P.groupby('season').ret.agg(['size','mean']).round(4).T)
