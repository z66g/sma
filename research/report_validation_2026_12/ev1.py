import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
Z=pd.read_pickle('rv.pkl'); D,O,C,H,L=Z['D'],Z['O'],Z['C'],Z['H'],Z['L']
D=D[~D.is_index & D.ticker.isin(C.columns)].copy()
cnt=D.groupby('ticker').size(); D=D[D.ticker.isin(cnt[cnt>=30].index)]
idx=C.index; pos={d:i for i,d in enumerate(idx)}
HS=(1,5,10,20)
def fw(t,d,h):
    i=pos.get(d); 
    if i is None or i+h>=len(idx) or i+1>=len(idx): return np.nan
    o=O[t].iloc[i+1]; c=C[t].iloc[i+h]; return c/o-1 if o>0 else np.nan
for h in HS:
    D[f'f{h}']=[fw(t,d,h) for t,d in zip(D.ticker,D.date)]
    D[f'm{h}']=[fw('SPY',d,h) for d in D.date]; D[f'x{h}']=D[f'f{h}']-D[f'm{h}']
r1=C.pct_change(); vol20=r1.rolling(20).std()
D['vol']=[vol20[t].get(d,np.nan) for t,d in zip(D.ticker,D.date)]
D.to_pickle('D.pkl')
def nw(x,lag):
    x=np.asarray(x.dropna()); n=len(x)
    if n<8: return np.nan
    mu=x.mean(); e=x-mu; v=(e**2).sum()/n
    for k in range(1,min(lag,n-1)+1): v+=2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(v/n) if v>0 else np.nan
def grp(mask, h, col='x'):
    """그룹 평균(일별 평균의 평균, 날짜 군집) · t, 그리고 같은 날 전체 평균 대비"""
    y=D[f'{col}{h}']; g=y[mask].groupby(D.date[mask]).mean(); a=y.groupby(D.date).mean()
    rel=(g-a.reindex(g.index)).dropna()
    return g.mean(), nw(g,h), rel.mean(), nw(rel,h), int(mask.sum())
def table(col, vals=None, title=''):
    vals = vals or [v for v in D[col].dropna().unique()]
    print(f"\n── {title or col} ── (초과수익 = SPY 대비, bp · 괄호 t · rel = 같은 날 다른 종목 평균 대비)")
    print(f"{'':26s}{'n':>5s} " + "".join(f"{'h='+str(h):>30s}" for h in (5,10,20)))
    for v in vals:
        m=(D[col]==v); 
        if m.sum()<25: continue
        s=f"{str(v):26s}{m.sum():5d} "
        for h in (5,10,20):
            a,ta,r,tr,n=grp(m,h); s+=f"  {a*1e4:+6.0f}({ta:+4.1f}) rel{r*1e4:+5.0f}({tr:+4.1f})"
        print(s)
print('표본', len(D), '종목', D.ticker.nunique(), D.date.min().date(), '~', D.date.max().date())
print('전체 평균 SPY 대비 초과(bp):', {h: round(D[f'x{h}'].groupby(D.date).mean().mean()*1e4) for h in HS}, '· 상승 비율(절대):', {h: round((D[f'f{h}']>0).mean(),3) for h in HS})
D['top']=D[['pA','pB','pC']].idxmax(axis=1).map({'pA':'A 강세','pB':'B 중립','pC':'C 약세'})
table('top', ['A 강세','B 중립','C 약세'], '최상위 시나리오')
D['pAb']=pd.cut(D.pA,[0,20,35,50,65,101],labels=['A<20','20-35','35-50','50-65','65+']).astype(str); table('pAb',['A<20','20-35','35-50','50-65','65+'],'강세 확률 구간')
for c,t in (('l1','L1 다크풀 신호'),('l2','L2 공매도 신호'),('l3','L3 옵션 신호'),('l4','L4 차트 신호')): table(c,['BULLISH','NEUTRAL','BEARISH'],t)
table('p3dir',['UPWARD','RANGE','DOWNWARD'],'Phase 3 방향'); table('l1div',None,'L1 괴리 라벨'); table('l2case',None,'공매도 케이스'); table('l3s',None,'옵션 시나리오'); table('l4s',None,'차트 시나리오'); table('macro',None,'거시 환경')
for p in ('GAMMA_SQUEEZE_SETUP','FINAL_ABSORPTION','LOW_CTB_PARADOX','BINARY_EVENT_PRICED'):
    D['_p']=np.where(D.patterns.str.contains(p),p,'없음'); table('_p',[p,'없음'],'패턴 '+p)
# 순위상관: raw_score, pA-pC
print("\n── 연속 점수의 순위상관 (종목 내 시계열 IC 평균 / 같은 날 횡단면 IC 평균) ──")
D['pAC']=D.pA-D.pC
for s in ('raw','pAC','l1score','l2score','l3score','l4score','dp','sz','pcoi','iar'):
    o=f"{s:8s}"
    for h in (5,10,20):
        ts=D.groupby('ticker').apply(lambda g: g[[s,f'x{h}']].dropna().pipe(lambda z: z[s].rank().corr(z[f'x{h}'].rank()) if len(z)>30 else np.nan)).dropna()
        cs=D.groupby('date').apply(lambda g: g[[s,f'x{h}']].dropna().pipe(lambda z: z[s].rank().corr(z[f'x{h}'].rank()) if len(z)>=8 else np.nan)).dropna()
        o+=f"   h{h}: 시계열 {ts.mean():+.3f}(+{(ts>0).sum()}/{len(ts)}) 횡단면 {cs.mean():+.3f}(t{nw(cs,h):+.1f})"
    print(o)
D.to_pickle('D.pkl')
