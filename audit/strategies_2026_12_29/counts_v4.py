"""Fit and check of the count model v4 (docs/daily_shadow.md, 2026-12-30).

usage: PYTHONPATH=. python3 audit/strategies_2026_12_29/counts_v4.py CSV_DIR   (needs numpy, scipy, scikit-learn)
Replays the engine's v2/v3 means and the form of the last 15 games on every match, fits each season 2019-27 on the
earlier ones, prints stated against landed per band; the last fit (2015-26) is the one in ff_daily_selection.json.
"""
import json,math
import numpy as np
from sklearn.linear_model import PoissonRegressor as PR
from scipy.stats import nbinom
from scipy.optimize import minimize_scalar
from concurrent.futures import ProcessPoolExecutor
import sys,glob,csv,os,pickle,collections
from datetime import datetime
from statistics import mean
from multiprocessing import Pool
import ff_daily_model as mo,ff_daily_select as S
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
        m['f']=mo.shin(o) if o else None
        u=None
        for p in(('Avg>2.5','Avg<2.5'),('BbAv>2.5','BbAv<2.5'),('B365>2.5','B365<2.5')):
            try: u=[float(r[c]) for c in p]; break
            except (KeyError,ValueError,TypeError): pass
        m['u']=(1/u[0])/(1/u[0]+1/u[1]) if u else None; m['ref']=(r.get('Referee') or '').strip(); R.append(m)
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
            if len(e)==4 and m['u']:
                fe={}
                for k in KS:
                    lv=sum(lg[k])/2 if lg.get(k) else None; w=[]
                    for t in(m['h'],m['a']):
                        z=[(x[k] if x['h']==t else x[k][::-1]) for x in T[t] if x[k]][-15:]; n=len(z)
                        w+=[(sum(v[0] for v in z)+4*lv)/(n+4)/lv,(sum(v[1] for v in z)+4*lv)/(n+4)/lv]
                    fe[k]=w
                zr=[sum(x['cards']) for x in G if x['ref'] and x['ref']==m['ref'] and x['cards']][-25:]; b=sum(lg['cards'])
                out.append((os.path.basename(f)[:-4],m['d'],e,fe,lg,m['f'],m['u'],(sum(zr)+8*b)/(len(zr)+8)/b,m['h'],m['a']))
        for m in R[i:j]: H[m['h']].append(m);A[m['a']].append(m);T[m['h']].append(m);T[m['a']].append(m);G.append(m)
        i=j
    return out
KS=('shots','shots_on_target','corners','cards','fouls');FI={'corners':'corners','shots':'shots','sot':'shots_on_target','cards':'cards'}
def lr(a,b): return math.log(max(a,.05)/max(b,.05))
with Pool(4) as _p: L=[x for z in _p.map(one,sorted(glob.glob(sys.argv[1]+'/*.csv'))) for x in z]
SE=np.array([x[0][:4] for x in L])
def mat(kind,v):
    R=[];O=[]
    for i in(0,1):
        for x in L:
            e,fe,lg,f,u,ref=x[2],x[3],x[4],x[5],x[6],x[7];l=lg[FI[kind]][i];s=math.log(f[0]/f[2])*(1 if i==0 else -1);uu=math.log(u/(1-u))-.05
            r=[1-i,math.log(e[kind][i]/l)]
            if v>=1: r+=[s,s*s,uu,s*uu]
            if v>=2:
                for k in KS: r+=[math.log(max(fe[k][2*i],.1)),math.log(max(fe[k][2*(1-i)+1],.1))]
            if v>=3: r+=[math.log(ref)]
            R.append(r);O.append(l)
    return np.array(R),np.array(O)
def al_of(mu,Y): return minimize_scalar(lambda a:-nbinom.logpmf(Y,1/a,1/(1+a*mu)).mean(),bounds=(1e-4,.3),method='bounded').x
LINES={'corners':(range(6,14),range(2,9)),'shots':(range(18,36),range(6,22)),'sot':(range(4,15),range(1,10)),'cards':(range(1,9),range(0,5))}
def fit(a):
    kind,s=a;X,O=mat(kind,2);n=len(L);y=np.array([x[2][kind][3][i] for i in(0,1) for x in L],float);se=np.r_[SE,SE];tr=se<s;te=(se==s)[:n]
    A=np.c_[X,np.log(O)];m=PR(alpha=3e-4,max_iter=400).fit(A[tr],y[tr]);p=m.predict(A);t=tr[:n]
    mt=p[:n]+p[n:];yt=y[:n]+y[n:]
    size=1/al_of(p[tr],y[tr]);ts=1/al_of(mt[t],yt[t]);out=[]
    for nm,mu,yy,sz,ls in(('tot',mt,yt,ts,LINES[kind][0]),('sq',p[:n],y[:n],size,LINES[kind][1]),('sq',p[n:],y[n:],size,LINES[kind][1])):
        for l in ls:
            q=nbinom.sf(l,sz,sz/(sz+mu[te]));out+= [(nm,l,a,b) for a,b in zip(q,yy[te]>l)]
    ol=[]
    if s=='2627':
        ol=[(float(np.mean(yt[te]-mt[te])),float(np.mean(yt[te])))]
    return kind,s,[float(m.intercept_)]+[float(c) for c in m.coef_],size,ts,out,ol
if __name__=='__main__':
    import collections
    S=['1920','2021','2122','2223','2324','2425','2526','2627']
    with ProcessPoolExecutor(4) as p: R=list(p.map(fit,[(k,s) for k in FI for s in S]))
    J={}
    for kind in FI:
        z=[r for r in R if r[0]==kind];l=z[-1];J[kind]={'beta':[round(b,5) for b in l[2]],'size':round(min(l[3],400),2),'total_size':round(min(l[4],400),2),'checked':{}}
        print(kind,J[kind],'26-27 scarto totale',l[6])
        for nm in('tot','sq'):
            B=collections.defaultdict(list)
            for r in z:
                for n,ln,q,b in r[5]:
                    if n!=nm: continue
                    s=q>=.5;q=q if s else 1-q;B[min(int((q*100+5)//10),9)].append((q,b==s,r[1]=='2627',s))
            J[kind]['checked'][nm]=[[round(float(np.mean([a[0] for a in v])),3),round(float(np.mean([a[1] for a in v])),3),len(v)] for k,v in sorted(B.items())]
            print('  ',nm,' '.join(f'[{k*10-5}-{k*10+5}: {np.mean([a[0] for a in v]):.1%}→{np.mean([a[1] for a in v]):.1%} | 26-27 {np.mean([a[0] for a in v if a[2]]):.1%}→{np.mean([a[1] for a in v if a[2]]):.1%} | O {np.mean([a[1]-a[0] for a in v if a[3]])*100:+.1f} U {np.mean([a[1]-a[0] for a in v if not a[3]])*100:+.1f}]' for k,v in sorted(B.items())))
    print(json.dumps(J))
