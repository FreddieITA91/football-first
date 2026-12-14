import numpy as np,pandas as pd
from sklearn.linear_model import LogisticRegression
d=pd.read_csv('Matches.csv',low_memory=False,usecols=['Division','MatchDate','HomeTeam','AwayTeam','FTHome','FTAway','HomeTarget','AwayTarget','HomeShots','AwayShots','HomeCorners','AwayCorners','Over25','Under25','MaxOver25','MaxUnder25','HomeElo','AwayElo'])
d=d[d.Division.isin(['E0','I1','D1','SP1','F1','N1'])].dropna(subset=['FTHome','Over25','Under25','HomeTarget'])
d['MatchDate']=pd.to_datetime(d.MatchDate); d=d.sort_values('MatchDate').reset_index(drop=True)
d['season']=np.where(d.MatchDate.dt.month>=7,d.MatchDate.dt.year,d.MatchDate.dt.year-1)
io,iu=1/d.Over25,1/d.Under25; d['po']=io/(io+iu); d['y']=(d.FTHome+d.FTAway>2).astype(int)
# rolling last-6 team stats (pre-match)
hist={}
F=[]
for r in d.itertuples():
    row=[]
    for team in (r.HomeTeam,r.AwayTeam):
        h=hist.get((r.Division,team),[])[-6:]
        if len(h)>=4: a=np.array(h).mean(0); row+=list(a)
        else: row+=[np.nan]*4
    F.append(row)
    hist.setdefault((r.Division,r.HomeTeam),[]).append((r.FTHome,r.FTAway,r.HomeTarget,r.AwayTarget))
    hist.setdefault((r.Division,r.AwayTeam),[]).append((r.FTAway,r.FTHome,r.AwayTarget,r.HomeTarget))
F=np.array(F); cols=['hgf','hga','hsf','hsa','agf','aga','asf','asa']
for i,c in enumerate(cols): d[c]=F[:,i]
d=d.dropna(subset=cols)
d['lg']=np.log(d.po/(1-d.po))
d['goal_form']=np.log((d.hgf+d.aga+d.agf+d.hga+0.5)/4)
d['sot_form']=np.log((d.hsf+d.asa+d.asf+d.hsa+0.5)/4)
d['fin']=d.goal_form-d.sot_form   # finishing luck proxy
tr=d.season.between(2012,2018); te=d.season.between(2019,2025)
def ll(p,y): p=np.clip(p,1e-6,1-1e-6); return -(y*np.log(p)+(1-y)*np.log(1-p))
b=ll(d.po[te].values,d.y[te].values)
rng=np.random.default_rng(1)
for feats in (['lg'],['lg','goal_form'],['lg','sot_form'],['lg','fin'],['lg','goal_form','sot_form']):
    m=LogisticRegression(C=1e4).fit(d.loc[tr,feats],d.y[tr]); p=m.predict_proba(d.loc[te,feats])[:,1]
    g=b-ll(p,d.y[te].values); bs=[g[rng.integers(0,len(g),len(g))].mean() for _ in range(300)]
    print(feats,'gain %.3f mnats CI [%.3f,%.3f]'%(g.mean()*1000,np.percentile(bs,2.5)*1000,np.percentile(bs,97.5)*1000),np.round(m.coef_,3))
# calibration of O/U market
for lo,hi in ((0,.4),(.4,.5),(.5,.6),(.6,.7),(.7,1)):
    m=te&(d.po>=lo)&(d.po<hi); print(lo,hi,m.sum(),round(d.po[m].mean(),3),round(d.y[m].mean(),3))
d.to_pickle('ou.pkl')
