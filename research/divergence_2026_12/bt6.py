import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
io = pd.read_pickle('io.pkl'); io = io[(io.holders>=50) & (io.dn.abs()<0.5) & (io.dio.abs()<1.5)]
hp = pd.read_pickle('hpan.pkl'); px = hp['c']; L = pd.read_pickle('lh.pkl'); P = pd.read_pickle('panels.pkl'); A = pd.read_pickle('atspan.pkl')
fl = pd.read_pickle('flow.pkl').query("grp=='theme'"); fl['trade_date']=pd.to_datetime(fl.trade_date)
for c in ('clv_flow_usd','adv20_usd','dp_pct','short_pct'): fl[c]=pd.to_numeric(fl[c],errors='coerce')
clv = fl.pivot(index='trade_date',columns='symbol',values='clv_flow_usd'); adv = fl.pivot(index='trade_date',columns='symbol',values='adv20_usd')
dpp = fl.pivot(index='trade_date',columns='symbol',values='dp_pct'); shp = fl.pivot(index='trade_date',columns='symbol',values='short_pct')
atsf = (A['ats']/(A['ats']+A['otc'])); atsz = A['ats']/A['atr']   # ATS 비중(장외 거래 중), ATS 평균 체결 크기
r1 = px.pct_change()
def qfeat(sym, q0, q1):
    w = lambda p: p[sym].loc[(p.index>q0)&(p.index<=q1)] if sym in p else pd.Series(dtype=float)
    pw = lambda p: p[sym].loc[(p.index>q0-pd.Timedelta(days=92))&(p.index<=q0)] if sym in p else pd.Series(dtype=float)
    pr = px[sym].loc[:q1].dropna(); p0 = px[sym].loc[:q0].dropna()
    if len(pr)==0 or len(p0)==0: return None
    return dict(ret=pr.iloc[-1]/p0.iloc[-1]-1, vol=w(r1).std(),
                lh=w(L['lh']).sum(), lhz=w(L['z']).sum(), lhup=(w(L['lh'])>0).mean(),
                fh=w(hp['fh']).sum(), intra=w(hp['intra']).sum(), on=w(hp['on']).sum(), sf=w(hp['sf']).mean(),
                clv=w(clv).sum()/max(w(adv).mean(),1) if len(w(clv)) else np.nan,
                d_dp=w(dpp).mean()-pw(dpp).mean(), d_short=w(shp).mean()-pw(shp).mean(), short=w(shp).mean(),
                d_ats=w(atsf).mean()-pw(atsf).mean(), ats=w(atsf).mean(), d_atssz=np.log(w(atsz).mean()/pw(atsz).mean()) if len(pw(atsz)) and len(w(atsz)) else np.nan)
rows=[]
for _,r in io.iterrows():
    f = qfeat(r.symbol, r.q0, r.q)
    if f: rows.append({**r.to_dict(), **f})
D = pd.DataFrame(rows); D.to_pickle('ioD.pkl'); print('관측', len(D), '분기', D.q.nunique(), '종목', D.symbol.nunique())
feats=['ret','lh','lhz','lhup','fh','intra','on','sf','clv','d_dp','d_short','short','d_ats','ats','d_atssz','vol']
def rk(g): return g.rank(pct=True)
def test(target, feats, ctrl=None, shift=0, label=''):
    out=[]
    for f in feats:
        ics=[]; 
        d = D.copy()
        if shift: 
            nxt = D[['symbol','q',target]].copy(); qs = sorted(D.q.unique()); mp = {qs[i]:qs[i+1] for i in range(len(qs)-1)}
            d['qn']=d.q.map(mp); d = d.drop(columns=[target]).merge(nxt.rename(columns={'q':'qn'}), on=['symbol','qn'])
        for q,g in d.groupby('q'):
            g = g[[f,target]+(ctrl or [])].dropna()
            if len(g)<25: continue
            y, x = rk(g[target]), rk(g[f])
            if ctrl:
                C = np.column_stack([np.ones(len(g))]+[rk(g[c]) for c in ctrl])
                y = y - C@np.linalg.lstsq(C,y,rcond=None)[0]; x = x - C@np.linalg.lstsq(C,x,rcond=None)[0]
            ics.append(np.corrcoef(x,y)[0,1])
        ics=np.array(ics); t = ics.mean()/(ics.std(ddof=1)/np.sqrt(len(ics))) if len(ics)>1 else np.nan
        out.append((f, ics.mean(), t, (ics>0).sum(), len(ics)))
    print(f"\n{label}\n{'feature':10s} meanIC   t    +분기/전체")
    for o in sorted(out, key=lambda x:-abs(x[1])): print(f"{o[0]:10s} {o[1]:+.3f} {o[2]:+5.1f}   {o[3]}/{o[4]}")
test('dio', feats, label='[추적] 같은 분기: 지표 vs 13F 기관 보유 증감(ΔIO)')
test('dio', [f for f in feats if f!='ret'], ctrl=['ret'], label='[추적·가격 통제] 같은 분기, 분기 수익률 통제 후')
test('netbuy', [f for f in feats if f!='ret'], ctrl=['ret'], label='[추적·가격 통제] 순매수 기관 비율(늘린 기관−줄인 기관)')
test('dio', feats, shift=1, label='[선행] 이번 분기 지표 → 다음 분기 ΔIO')
test('ret', feats+['dio','netbuy'], shift=1, label='[선행] 이번 분기 지표 → 다음 분기 수익률')
