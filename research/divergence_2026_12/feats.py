import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
h = pd.read_pickle('hourly.pkl'); h['ts']=pd.to_datetime(h.ts, utc=True).dt.tz_convert('America/New_York')
h['d']=h.ts.dt.normalize().dt.tz_localize(None); h['hm']=h.ts.dt.strftime('%H:%M')
h['ret']=h.Close/h.Open-1; h['dv']=h.Close*h.Volume
g = h.groupby(['symbol','d'])
day = pd.DataFrame({'o':g.Open.first(),'c':g.Close.last(),'dv':g.dv.sum(),'nb':g.size(),
                    'sf': g.apply(lambda x: (np.sign(x.ret)*x.dv).sum()/max(x.dv.sum(),1)),
                    'sfm': g.apply(lambda x: (x.ret/ (x.ret.abs().mean()+1e-9)).clip(-3,3).mul(x.dv).sum()/max(x.dv.sum(),1))})
first = h[h.hm=='09:30'].set_index(['symbol','d']); last = h[h.hm=='15:30'].set_index(['symbol','d']); l2 = h[h.hm.isin(['14:30','15:30'])].groupby(['symbol','d'])
day['fh']=first.ret; day['lh']=last.ret; day['lh2']=l2.apply(lambda x: x.Close.iloc[-1]/x.Open.iloc[0]-1)
day['lastvol']=last.dv/day.dv; day['firstvol']=first.dv/day.dv
day = day[day.nb>=6].reset_index()
W = lambda c: day.pivot(index='d', columns='symbol', values=c).sort_index()
pan = {k:W(k) for k in ['o','c','sf','sfm','fh','lh','lh2','lastvol','firstvol','dv']}
pan['intra']=pan['c']/pan['o']-1; pan['on']=pan['o']/pan['c'].shift(1)-1
pd.to_pickle(pan,'hpan.pkl'); print({k:v.shape for k,v in list(pan.items())[:3]}, pan['c'].index.min(), pan['c'].index.max())
# ATS 주간 → 주별 패널
a = pd.read_pickle('ats.pkl'); a['week']=pd.to_datetime(a.week); a['pub']=pd.to_datetime(a['pub'])
ats = a[a.typ=='ATS_W_SMBL'].pivot_table(index='week',columns='symbol',values='shares',aggfunc='sum'); otc = a[a.typ=='OTC_W_SMBL'].pivot_table(index='week',columns='symbol',values='shares',aggfunc='sum')
atr = a[a.typ=='ATS_W_SMBL'].pivot_table(index='week',columns='symbol',values='trades',aggfunc='sum')
lagdays = (a['pub']-a['week']).dt.days; print('ATS 게시 지연(주 시작→게시, 일):', lagdays.describe()[['min','50%','max']].tolist())
pd.to_pickle(dict(ats=ats,otc=otc,atr=atr),'atspan.pkl'); print(ats.shape, (ats/(ats+otc)).stack().describe()[['mean','min','max']].round(3).tolist())
