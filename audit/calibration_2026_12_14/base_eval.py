import sys,numpy as np,pandas as pd,collections
sys.path.insert(0,'../..'); from ff_model import probabilities
d=pd.read_pickle('m2.pkl'); d=d[d.season.between(2015,2025)].sort_values('MatchDate')
venue=collections.defaultdict(list); out=[]
for r in d.itertuples():
    hk=(r.Division,r.season,r.HomeTeam,'h'); ak=(r.Division,r.season,r.AwayTeam,'a')
    H,A=venue[hk][-8:],venue[ak][-8:]
    if len(H)>=3 and len(A)>=3:
        hs=np.mean([x[0] for x in H]); hc=np.mean([x[1] for x in H]); as_=np.mean([x[0] for x in A]); ac=np.mean([x[1] for x in A])
        p=probabilities(hs,ac,as_,hc)
        y=np.array([r.yh,r.yd,r.ya]); b=np.array([p['home'],p['draw'],p['away']]); m=np.array([r.sh,r.sd,r.sa])
        prom=int((r.h_prom==1) or (r.a_prom==1)); early=int(min(r.h_n,r.a_n)<12)
        out.append((((b-y)**2).sum(),((m-y)**2).sum(),prom,early,abs(b-m).sum()/2))
    venue[hk].append((r.FTHome,r.FTAway)); venue[ak].append((r.FTAway,r.FTHome))
O=pd.DataFrame(out,columns=['base','market','prom','early','tvd'])
print('n',len(O)); print(O.groupby(['prom','early'])[['base','market','tvd']].agg(['mean','size']).round(4))
O['split']=pd.cut(O.tvd,[0,.1,.2,.3,1])
print(O.groupby('split',observed=True)[['base','market']].agg(['mean','size']).round(4))
