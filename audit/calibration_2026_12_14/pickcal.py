import sys,numpy as np,pandas as pd
sys.path.insert(0,'../..')
import ff_daily_select as s
d=pd.read_pickle('m2.pkl'); d=d[d.season.between(2017,2025)]
rows=[]
for key,pc,yc in (('home','sh','yh'),('draw','sd','yd'),('away','sa','ya')):
    for side in ('yes','no'):
        p=d[pc] if side=='yes' else 1-d[pc]; y=d[yc] if side=='yes' else 1-d[yc]
        rows.append(pd.DataFrame({'k':key+'_'+side,'p':p,'y':y}))
R=pd.concat(rows); R=R[(R.p>=.6)&(R.p<=.9)]
R['rec']=[s.recalibrate(p,'1X2') for p in R.p]
R['bin']=pd.cut(R.p,[.6,.68,.75,.8,.85,.9])
g=R.groupby(['bin'],observed=True).agg(n=('y','size'),shin=('p','mean'),recal=('rec','mean'),freq=('y','mean'))
print(g.round(3))
print(R.groupby('k').agg(n=('y','size'),shin=('p','mean'),freq=('y','mean')).round(3))
