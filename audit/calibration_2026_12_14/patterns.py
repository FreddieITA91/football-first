import numpy as np,pandas as pd
from scipy.optimize import minimize
d=pd.read_pickle('m2.pkl')
d=d[d.season.between(2005,2025)].copy()
L=np.log(d[['sh','sd','sa']].values); Y=d[['yh','yd','ya']].values
# features
elo_d=(d.HomeElo-d.AwayElo)/100
d['elo_d']=elo_d
d['mkt_d']=np.log(d.sh/d.sa)
d['form_d']=(d.Form5Home-d.Form5Away)/5
d['bal']=1-abs(d.sh-d.sa)
d['early_h']=((d.h_prom==1)&(d.h_n<10)).astype(float); d['early_a']=((d.a_prom==1)&(d.a_n<10)).astype(float)
d['prom_h']=(d.h_prom==1).astype(float); d['prom_a']=(d.a_prom==1).astype(float)
d['late']=((d.h_n>=33)|(d.a_n>=33)).astype(float)
d['gap_h']=np.log(d.MaxHome/d.OddHome); d['gap_a']=np.log(d.MaxAway/d.OddAway); d['gap_d']=np.log(d.MaxDraw/d.OddDraw)
d['po_c']=d.po.fillna(d.po.mean())-0.5
d['first5']=((d.h_n<5)|(d.a_n<5)).astype(float)
def fit(X,L,Y,lam=1.0):
    k=X.shape[1]
    def f(w):
        B=w.reshape(2,k); Z=L.copy(); Z[:,0]+=X@B[0]; Z[:,2]+=X@B[1]
        Z-=Z.max(1,keepdims=True); P=np.exp(Z); P/=P.sum(1,keepdims=True)
        return -np.log((P*Y).sum(1)).mean()+lam*1e-4*(w**2).sum()
    return minimize(f,np.zeros(2*k),method='L-BFGS-B').x.reshape(2,k)
def pred(B,X,L):
    Z=L.copy(); Z[:,0]+=X@B[0]; Z[:,2]+=X@B[1]; Z-=Z.max(1,keepdims=True); P=np.exp(Z); return P/P.sum(1,keepdims=True)
def ll(P,Y): return -np.log((P*Y).sum(1))
tr=d.season.between(2005,2017).values; te=d.season.between(2018,2025).values
base=ll(np.exp(L[te])/np.exp(L[te]).sum(1,keepdims=True),Y[te])
rng=np.random.default_rng(0)
def test(cols,name,draw=False):
    X=d[cols].fillna(0).values
    if draw:  # draw-only effect: put feature on both home and away negatively -> equivalently fit draw shift
        pass
    m=np.isfinite(X).all(1)
    B=fit(X[tr&m],L[tr&m],Y[tr&m]); P=pred(B,X[te],L[te]); g=base-ll(P,Y[te])
    bs=[g[rng.integers(0,len(g),len(g))].mean() for _ in range(300)]
    print(f'{name:28s} gain {g.mean()*1000:+.3f} mnats  95%CI [{np.percentile(bs,2.5)*1000:+.3f},{np.percentile(bs,97.5)*1000:+.3f}]  coefs {np.round(B,3).tolist()}')
print('train',tr.sum(),'test',te.sum())
d['one']=1.0
test(['one'],'intercept (home/away bias)')
test(['elo_d'],'Elo difference')
test(['form_d'],'Form5 difference')
test(['prom_h','prom_a'],'promoted (whole season)')
test(['early_h','early_a'],'promoted first 10 games')
test(['first5'],'first 5 rounds')
test(['late'],'late season (33+)')
test(['gap_h','gap_a','gap_d'],'max vs b365 gap')
test(['bal','po_c'],'balance+goal expectation')
test(['elo_d','form_d','gap_h','gap_a','gap_d','early_h','early_a'],'combined')
