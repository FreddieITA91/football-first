"""Can a model on many data find odds the bookmaker got wrong? (docs/daily_shadow.md, 2026-12-30)

usage: PYTHONPATH=. python3 audit/strategies_2026_12_29/edge.py CSV_DIR   (needs numpy and scikit-learn)
Each season 2018-27 is forecast by a model trained on the earlier ones only; "dati" sees results, shots, shots on
target, corners, fouls, Elo, rest and month, "tutto" also the average odds. ROI at bet365's odds.
"""
import sys,glob,csv,os,math,pickle,collections
from datetime import datetime
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import ff_daily_model as mo
def fl(r,*k):
    for x in k:
        try:
            v=float(r[x]); 
            if v>1.005: return v
        except: pass
def load(f):
    out=[]
    for r in csv.DictReader(open(f,encoding='utf-8-sig',errors='replace')):
        try: d=datetime.strptime(r['Date'],'%d/%m/%Y' if len(r['Date'])==10 else '%d/%m/%y'); g=(int(r['FTHG']),int(r['FTAG']))
        except: continue
        st=[]
        for a,b in(('HS','AS'),('HST','AST'),('HC','AC'),('HF','AF')):
            try: st.append((float(r[a]),float(r[b])))
            except: st.append((np.nan,np.nan))
        T=lambda *ps:next((o for p in ps for o in [[fl(r,p+x) for x in 'HDA']] if all(o)),None); U=lambda *ps:next((o for p in ps for o in [[fl(r,p+x) for x in('>2.5','<2.5')]] if all(o)),None)
        b,av,mx=T('B365'),T('Avg','BbAv'),T('Max','BbMx'); ub,uav,umx=U('B365'),U('Avg','BbAv'),U('Max','BbMx'); c=T('PSC','AvgC'); uc=U('PC','AvgC')
        if not av or not uav: 
            fa=fu=None
        else: fa=mo.shin(av);fu=mo.shin(uav)
        out.append((os.path.basename(f)[:4],os.path.basename(f)[5:-4],d.toordinal(),r['HomeTeam'],r['AwayTeam'],g,st,b,ub,mx,umx,fa,fu,mo.shin(c) if c else None,mo.shin(uc) if uc else None))
    return out
def feats(L):
    L.sort(key=lambda m:(m[2],m[3])); elo=collections.defaultdict(lambda:1500.);H={};last={};X=[];M=[]
    LG=sorted({m[1] for m in L})
    def ew(k): return H.get(k,np.full(10,np.nan))
    i=0
    while i<len(L):
        j=i
        while j<len(L) and L[j][2]==L[i][2]: j+=1
        for m in L[i:j]:
            h,a=m[3],m[4]
            v=[elo[h]-elo[a],elo[h],elo[a],min(m[2]-last.get(h,m[2]-30),30),min(m[2]-last.get(a,m[2]-30),30),LG.index(m[1]),datetime.fromordinal(m[2]).month]
            v+=[*ew((h,'t')),*ew((a,'t')),*ew((h,'h')),*ew((a,'a'))]
            q=[math.log(m[11][0]/m[11][2]),math.log(m[11][1]/(1-m[11][1])),math.log(m[12][0]/m[12][1])] if m[11] else [np.nan]*3
            X.append(v+q);M.append(m)
        for m in L[i:j]:
            h,a,(x,y)=m[3],m[4],m[5]; e=1/(1+10**(-(elo[h]+60-elo[a])/400)); s=1 if x>y else .5 if x==y else 0; k=18*(1+.5*max(0,abs(x-y)-1)); elo[h]+=k*(s-e);elo[a]-=k*(s-e)
            vh=np.array([x,y]+[z for p in m[6] for z in p]);va=np.array([y,x]+[z for p in m[6] for z in p[::-1]])
            for key,v,al in(((h,'t'),vh,.12),((a,'t'),va,.12),((h,'h'),vh,.18),((a,'a'),va,.18)):
                o=H.get(key); H[key]=v if o is None else np.where(np.isnan(o),v,np.where(np.isnan(v),o,o*(1-al)+v*al))
            last[h]=last[a]=m[2]
        i=j
    return np.array(X,float),M
from sklearn.ensemble import HistGradientBoostingClassifier as HG
with ProcessPoolExecutor(4) as _p:
    X,M=feats([m for z in _p.map(load,sorted(glob.glob(sys.argv[1]+'/*.csv'))) for m in z])
se=np.array([m[0] for m in M]); g=np.array([m[5] for m in M])
ok=np.array([m[11] is not None for m in M]); Y={'1X2':np.where(g[:,0]>g[:,1],0,np.where(g[:,0]==g[:,1],1,2)),'OU':(g.sum(1)>2).astype(int)}
S=['1819','1920','2021','2122','2223','2324','2425','2526','2627']
def job(a):
    s,k,mode=a; tr=ok&(se<s);te=ok&(se==s); c=slice(0,-3) if mode=='dati' else slice(None)
    pr=0
    for seed in(1,): pr=pr+HG(max_iter=130,learning_rate=.04,max_leaf_nodes=8,min_samples_leaf=150,l2_regularization=20,random_state=seed,max_features=.4).fit(X[tr][:,c],Y[k][tr]).predict_proba(X[te][:,c])
    return s,k,mode,np.where(te)[0],pr
if __name__=='__main__':
    R={}
    with ProcessPoolExecutor(4) as p:
        for s,k,mode,ix,pr in p.map(job,[(s,k,m) for s in S for k in Y for m in('dati','tutto')]):
            for i,q in zip(ix,pr): R[mode,k,i]=q
    ids=sorted({i for _,_,i in R})
    print('log loss stagioni mai viste 2018-27, n',len(ids))
    for k in Y:
        f=lambda i:np.array(M[i][11]) if k=='1X2' else np.array(M[i][12])[::-1]
        print(k,'quote',round(np.mean([-np.log(f(i)[Y[k][i]]) for i in ids]),5),*[(m,round(np.mean([-np.log(R[m,k,i][Y[k][i]]) for i in ids]),5)) for m in('dati','tutto')])
    B=[]
    for m in('dati','tutto'):
        for i in ids:
            for k,oi,mi,fr in(('1X2',7,9,11),('OU',8,10,12)):
                q=R[m,k,i]; o,mx,f,cl=M[i][oi],M[i][mi],M[i][fr],M[i][13 if k=='1X2' else 14]
                if not o or not f: continue
                for j,(y,pq) in enumerate([(0,q[0]),(1,q[1]),(2,q[2])] if k=='1X2' else [(1,q[1]),(0,q[0])]): B.append((m,k,pq,o[j],mx[j],f[j],Y[k][i]==y,cl[j] if cl else np.nan))
    def out(n,z):
        if len(z)<20: print(f'{n:52} n={len(z)}'); return
        o=np.array([b[3] for b in z]);w=np.array([b[6] for b in z],float);r=o*w-1; c=np.array([b[7] for b in z])
        print(f'{n:52} n={len(z):5} quota {o.mean():.2f} modello {np.mean([b[2] for b in z]):.1%} book {np.mean([b[5] for b in z]):.1%} uscito {w.mean():.1%} ROI {r.mean():+.1%}±{196*r.std()/len(z)**.5:.1f} chius {np.nanmean(c*o)-1:+.1%}')
    for m in('dati','tutto'):
        for lo in(.6,.68):
            for ev in(0,.03,.05,.1,.2): out(f'{m}: p>={lo:.0%}, quota>=1.30, valore>{ev:.0%}',[b for b in B if b[0]==m and b[2]>=lo and b[3]>=1.3 and b[2]*b[3]-1>ev])
        out(f'{m}: p>=80% e quota>=1.50',[b for b in B if b[0]==m and b[2]>=.8 and b[3]>=1.5])
        out(f'{m}: p>=70% e quota>=1.70',[b for b in B if b[0]==m and b[2]>=.7 and b[3]>=1.7])
        out(f'{m}: qualsiasi p, valore>5%',[b for b in B if b[0]==m and b[2]*b[3]-1>.05])
