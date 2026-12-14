import pandas as pd, numpy as np
COLS=['Division','MatchDate','HomeTeam','AwayTeam','HomeElo','AwayElo','FTHome','FTAway','OddHome','OddDraw','OddAway','MaxHome','MaxDraw','MaxAway','Over25','Under25','MaxOver25','MaxUnder25','Form5Home','Form5Away','Form3Home','Form3Away']
def load(divs=('E0','I1','D1','SP1','F1','N1','I2')):
    d=pd.read_csv('Matches.csv',low_memory=False,usecols=COLS)
    d=d[d.Division.isin(divs)].copy()
    d['MatchDate']=pd.to_datetime(d['MatchDate'])
    d['season']=np.where(d.MatchDate.dt.month>=7,d.MatchDate.dt.year,d.MatchDate.dt.year-1)
    d=d.dropna(subset=['FTHome','FTAway','OddHome','OddDraw','OddAway'])
    d=d[(d.OddHome>1)&(d.OddDraw>1)&(d.OddAway>1)]
    inv=1/d[['OddHome','OddDraw','OddAway']].values; s=inv.sum(1,keepdims=True)
    d['over_round']=s[:,0]-1
    P=inv/s; d['ph'],d['pd'],d['pa']=P[:,0],P[:,1],P[:,2]
    d['yh']=(d.FTHome>d.FTAway).astype(int); d['yd']=(d.FTHome==d.FTAway).astype(int); d['ya']=(d.FTHome<d.FTAway).astype(int)
    d['goals']=d.FTHome+d.FTAway
    ok=d.Over25.gt(1)&d.Under25.gt(1)
    io,iu=1/d.Over25,1/d.Under25
    d['po']=np.where(ok,io/(io+iu),np.nan)
    d=d.sort_values('MatchDate').reset_index(drop=True)
    # promoted: team absent from same division previous season
    teams={(r.Division,r.season):set() for r in d[['Division','season']].drop_duplicates().itertuples()}
    for r in d[['Division','season','HomeTeam','AwayTeam']].itertuples():
        teams[(r.Division,r.season)].update((r.HomeTeam,r.AwayTeam))
    def promo(div,season,team):
        prev=teams.get((div,season-1)); return None if prev is None else int(team not in prev)
    d['h_prom']=[promo(a,b,c) for a,b,c in zip(d.Division,d.season,d.HomeTeam)]
    d['a_prom']=[promo(a,b,c) for a,b,c in zip(d.Division,d.season,d.AwayTeam)]
    # round index per team within season
    d['h_n']=d.groupby(['Division','season','HomeTeam']).cumcount()  # placeholder, replaced below
    cnt={}; hn=[];an=[]
    for r in d[['Division','season','HomeTeam','AwayTeam']].itertuples():
        k1=(r.Division,r.season,r.HomeTeam);k2=(r.Division,r.season,r.AwayTeam)
        hn.append(cnt.get(k1,0));an.append(cnt.get(k2,0)); cnt[k1]=cnt.get(k1,0)+1; cnt[k2]=cnt.get(k2,0)+1
    d['h_n'],d['a_n']=hn,an
    return d
if __name__=='__main__':
    d=load(); d.to_pickle('m.pkl'); print(len(d)); print(d.groupby('season').size().tail(12)); print(d.over_round.describe())
