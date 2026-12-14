import sys,numpy as np,pandas as pd
from demargin import shin,power
from sklearn.linear_model import LogisticRegression
d=pd.read_pickle('m.pkl'); d=d[d.Division!='I2']
O=d[['OddHome','OddDraw','OddAway']].values
d[['sh','sd','sa']]=np.array([shin(o) for o in O]); d[['wh','wd','wa']]=np.array([power(o) for o in O])
d.to_pickle('m2.pkl')
Y=d[['yh','yd','ya']].values
def sc(P,m): P=P[m]/P[m].sum(1,keepdims=True); y=Y[m]; return ((P-y)**2).sum(1).mean(), -np.log((P*y).sum(1)).mean()
for name,c in (('proportional',['ph','pd','pa']),('shin',['sh','sd','sa']),('power',['wh','wd','wa'])):
    P=d[c].values
    for lab,m in (('2017-23',d.season.between(2017,2023).values),('2024-25',d.season.between(2024,2025).values)):
        b,l=sc(P,m); print(f'{name:13s} {lab} brier {b:.5f} ll {l:.5f}')
# multinomial logistic on log-odds of shin probs, fit 2012-2019, test 2020-2025
X=np.log(d[['sh','sd','sa']].values); y=np.argmax(Y,1)
tr=d.season.between(2010,2019).values; te=d.season.between(2020,2025).values
lr=LogisticRegression(C=1e4,max_iter=2000).fit(X[tr],y[tr]); P=lr.predict_proba(X)
print('mnlogit(shin) 2020-25',sc(P,te),' vs shin',sc(d[['sh','sd','sa']].values,te),' prop',sc(d[['ph','pd','pa']].values,te))
