import sys,numpy as np,pandas as pd
sys.path.insert(0,'../..')
import ff_daily_select as s
d=pd.read_pickle('m.pkl')
T=d[d.season.between(2017,2023)&(d.Division!='I2')].copy()
print('test matches',len(T))
cal=np.vectorize(lambda k,p: s.calibrated(k,p))
for k,c in (('home','ph'),('draw','pd'),('away','pa')): T['c'+c]=cal(k,T[c].values)
T['csum']=T.cph+T.cpd+T.cpa
print('sum calibrated: mean %.3f  p5 %.3f p95 %.3f  share |dev|>2pt %.3f'%(T.csum.mean(),T.csum.quantile(.05),T.csum.quantile(.95),(abs(T.csum-1)>.02).mean()))
for c in ('ph','pd','pa'): T['n'+c]=T['c'+c]/T.csum
Y=T[['yh','yd','ya']].values
def brier(P): return ((P-Y)**2).sum(1).mean()
def ll(P): P=np.clip(P,1e-6,1);return -np.log((P*Y).sum(1)).mean()
for name,cols in (('market raw',['ph','pd','pa']),('tables (engine)',['cph','cpd','cpa']),('tables normalized',['nph','npd','npa'])):
    P=T[cols].values; print(f'{name:20s} brier {brier(P):.5f}  logloss {ll(P/P.sum(1,keepdims=True)):.5f}')
# reliability by bins for each outcome
def rel(p,y,edges):
    out=[]
    for lo,hi in zip(edges,edges[1:]):
        m=(p>=lo)&(p<hi)
        if m.sum()>=30: out.append((lo,hi,int(m.sum()),round(p[m].mean(),3),round(y[m].mean(),3)))
    return out
E=[0,.03,.06,.1,.15,.2,.3,.4,.5,.6,.7,.75,.8,.85,.9,1]
for k,c,y in (('home','ph','yh'),('draw','pd','yd'),('away','pa','ya')):
    print('==',k,'(lo,hi,n,mean market p, freq) | engine-cal mean in bin')
    for lo,hi,n,mp,f in rel(T[c].values,T[y].values,E):
        m=(T[c]>=lo)&(T[c]<hi); print(f'  {lo:.2f}-{hi:.2f} n={n:5d} market={mp:.3f} freq={f:.3f} engine={T.loc[m,"c"+c].mean():.3f} norm={T.loc[m,"n"+c].mean():.3f}')
