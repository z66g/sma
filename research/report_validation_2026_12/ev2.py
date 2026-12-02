import pandas as pd, numpy as np, warnings, re, glob, html, os; warnings.filterwarnings('ignore')
Z=pd.read_pickle('rv.pkl'); O,C,H,L=Z['O'],Z['C'],Z['H'],Z['L']; D=pd.read_pickle('D.pkl')
idx=C.index; pos={d:i for i,d in enumerate(idx)}
def nw(x,lag):
    x=np.asarray(pd.Series(x).dropna()); n=len(x)
    if n<8: return np.nan
    mu=x.mean(); e=x-mu; v=(e**2).sum()/n
    for k in range(1,min(lag,n-1)+1): v+=2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(v/n) if v>0 else np.nan
# 표본 점검: 종목별 기간 수익률
print("기간 수익률(4/14→12/1):", {t: round(C[t].dropna().iloc[-1]/C[t].loc['2026-04-14':].dropna().iloc[0]-1,2) for t in ['SPY']+sorted(D.ticker.unique())})
# ── 1. Max Pain: 만기일 종가가 리포트 시점보다 Max Pain 에 가까워졌나 / 거울 레벨과 비교
M=D[(D.dte>=1)&(D.dte<=5)&D.mp.notna()&D.expiry.notna()].copy(); M['exp']=pd.to_datetime(M.expiry)
def cl(t,d): 
    i=pos.get(d); return C[t].iloc[i] if i is not None else np.nan
M['cexp']=[cl(t,d) for t,d in zip(M.ticker,M.exp)]; M=M.dropna(subset=['cexp']); M=M[M.exp>M.date]
M['d0']=(M.price-M.mp).abs()/M.price; M['d1']=(M.cexp-M.mp).abs()/M.price; M['mirror']=2*M.price-M.mp; M['dm']=(M.cexp-M.mirror).abs()/M.price
M['toward']=np.sign(M.mp-M.price)*(M.cexp/M.price-1)   # Max Pain 방향으로 움직인 수익률
far=M[M.d0>0.01]
g=far.groupby('date').agg(closer=('d1',lambda x: (x<far.loc[x.index,'d0']).mean()), vsmir=('d1',lambda x:(x<far.loc[x.index,'dm']).mean()), toward=('toward','mean'))
print(f"\n── Max Pain (DTE 1~5, 시작 거리 1% 초과, n={len(far)}) ──")
print(f"만기 종가가 Max Pain 에 더 가까워진 비율 {g.closer.mean():.1%} · 거울 레벨보다 Max Pain 에 가까운 비율 {g.vsmir.mean():.1%} (50%면 무의미, t {nw(g.vsmir-0.5,3):+.1f}) · Max Pain 방향 수익률 {g.toward.mean()*1e4:+.0f}bp (t {nw(g.toward,3):+.1f})")
print(f"핀(±0.5%) 달성 {(M.d1<=0.005).mean():.1%} · ±1% {(M.d1<=0.01).mean():.1%} / 비교: 리포트 시점에 이미 ±0.5% 이내 {(M.d0<=0.005).mean():.1%}, ±1% 이내 {(M.d0<=0.01).mean():.1%}")
for lo,hi in ((0.01,0.03),(0.03,0.06),(0.06,1)):
    s=M[(M.d0>lo)&(M.d0<=hi)]; print(f"  시작 거리 {lo:.0%}~{hi:.0%} n={len(s)}: Max Pain 방향 수익률 {s.toward.mean()*1e4:+.0f}bp · 거울보다 가까움 {(s.d1<s.dm).mean():.1%}")
# ── 2. 감마 레짐: 현물이 플립 위(양감마)일 때 이후 변동성이 낮은가
r1=C.pct_change().abs()
def fut_vol(t,d,h=5):
    i=pos.get(d); 
    if i is None or i+h>=len(idx): return np.nan
    return r1[t].iloc[i+1:i+1+h].mean()/r1[t].iloc[max(0,i-19):i+1].mean()
G=D[D.flip.notna()&(D.flip>0)].copy(); G['above']=G.price>G.flip; G['fv']=[fut_vol(t,d) for t,d in zip(G.ticker,G.date)]
G['gexpos']=G.gex>0
print(f"\n── 감마 레짐 (n={len(G)}) ── 이후 5일 변동성 ÷ 직전 20일 변동성")
for nm,m in (("플립 위(양감마)",G.above),("플립 아래(음감마)",~G.above),("Net GEX > 0",G.gexpos),("Net GEX < 0",~G.gexpos)): print(f"  {nm:16s} n={m.sum():5d} 비율 {G.fv[m].mean():.3f} (중앙값 {G.fv[m].median():.3f})")
dd=G.groupby('date').apply(lambda g: g.fv[g.above].mean()-g.fv[~g.above].mean()).dropna(); print(f"  위−아래 차이 {dd.mean():+.3f} (t {nw(dd,5):+.1f})")
# ── 3. 지지·저항: 이후 10일 안에 깨졌나 vs 같은 거리의 거울 레벨
def brk(t,d,lvl,side,h=10):
    i=pos.get(d)
    if i is None or i+h>=len(idx) or not lvl or lvl<=0: return np.nan
    return float(L[t].iloc[i+1:i+1+h].min()<lvl) if side=='down' else float(H[t].iloc[i+1:i+1+h].max()>lvl)
S=D[D.sup.notna()&D.res.notna()&(D.sup>0)&(D.res>0)].copy(); S=S[(S.sup<S.price)&(S.res>S.price)]
S['bs']=[brk(t,d,s,'down') for t,d,s in zip(S.ticker,S.date,S.sup)]; S['bsm']=[brk(t,d,2*p-s,'up') for t,d,s,p in zip(S.ticker,S.date,S.sup,S.price)]
S['br']=[brk(t,d,r,'up') for t,d,r in zip(S.ticker,S.date,S.res)]; S['brm']=[brk(t,d,2*p-r,'down') for t,d,r,p in zip(S.ticker,S.date,S.res,S.price)]
S['ds']=(S.price-S.sup)/S.price; S['dr']=(S.res-S.price)/S.price
print(f"\n── 지지·저항 (n={len(S)}) ── 이후 10일 안에 돌파된 비율 (거울 = 같은 거리 반대편 가상 레벨)")
print(f"  지지 이탈 {S.bs.mean():.1%} vs 거울(위쪽) {S.bsm.mean():.1%} · 저항 돌파 {S.br.mean():.1%} vs 거울(아래쪽) {S.brm.mean():.1%} · 평균 거리 지지 {S.ds.mean():.1%} 저항 {S.dr.mean():.1%}")
gg=S.groupby('date').apply(lambda g: (g.bs.mean()+g.br.mean())/2-(g.bsm.mean()+g.brm.mean())/2).dropna(); print(f"  실제 레벨 돌파율 − 거울 돌파율 = {gg.mean():+.1%} (음수여야 레벨이 의미 있음, t {nw(gg,10):+.1f})")
# ── 4. Phase 3 목표가: 기간 안에 상단/하단 중 무엇에 먼저 닿았나
P=D[D.p3hi.notna()&D.p3lo.notna()&D.p3date.notna()].copy()
def p3(t,d,hi,lo,ds):
    m=re.findall(r'\d{4}-\d{2}-\d{2}',str(ds)); i=pos.get(d)
    if not m or i is None: return (np.nan,)*3
    e=pd.to_datetime(m[-1]); j=idx.searchsorted(e,side='right')-1
    if j<=i or j>=len(idx) or e>idx[-1]: return (np.nan,)*3
    hh=H[t].iloc[i+1:j+1]; ll=L[t].iloc[i+1:j+1]; th=hh[hh>=hi].index.min() if (hh>=hi).any() else None; tl=ll[ll<=lo].index.min() if (ll<=lo).any() else None
    first = 'none' if th is None and tl is None else ('hi' if tl is None or (th is not None and th<=tl) else 'lo')
    return first, C[t].iloc[j]/O[t].iloc[i+1]-1, (C['SPY'].iloc[j]/O['SPY'].iloc[i+1]-1)
P[['first','ret','mret']]=[p3(t,d,h,l,s) for t,d,h,l,s in zip(P.ticker,P.date,P.p3hi,P.p3lo,P.p3date)]; P=P.dropna(subset=['ret']); P=P[(P.p3hi>P.price)&(P.p3lo<P.price)]
print(f"\n── Phase 3 방향·목표가 (n={len(P)}, Phase 3 종료일까지) ──")
for dd_ in ('UPWARD','RANGE','DOWNWARD'):
    s=P[P.p3dir==dd_]; 
    if len(s): print(f"  {dd_:9s} n={len(s):4d} 기간 수익률 {s.ret.mean()*100:+.1f}% (SPY 대비 {(s.ret-s.mret).mean()*100:+.1f}%p) · 상승 마감 {(s.ret>0).mean():.0%} · 상단 먼저 {(s['first']=='hi').mean():.0%} / 하단 먼저 {(s['first']=='lo').mean():.0%} / 둘 다 미도달 {(s['first']=='none').mean():.0%} · 상단 거리 {((s.p3hi-s.price)/s.price).mean():.1%} 하단 거리 {((s.price-s.p3lo)/s.price).mean():.1%}")
# ── 5. v3 (11월 중순 이후 새 엔진)만
V=D[D.schema==3]; print(f"\n── v3 엔진만 (n={len(V)}, {V.date.min().date()}~{V.date.max().date()}) ──")
V=V.assign(top=V[['pA','pB','pC']].idxmax(axis=1))
for h in (1,5,10):
    o=f"  h={h}: "
    for k,nm in (('pA','A'),('pB','B'),('pC','C')):
        s=V[V.top==k][f'x{h}'].dropna(); o+=f"{nm} n={len(s)} {s.mean()*1e4:+.0f}bp  "
    z=V[['raw',f'x{h}','date']].dropna(); cs=z.groupby('date').apply(lambda g: g.raw.rank().corr(g[f'x{h}'].rank()) if len(g)>=8 else np.nan).dropna()
    print(o+f"| raw 점수 횡단면 IC {cs.mean():+.3f} (일수 {len(cs)}, t {nw(cs,h):+.1f})")
for c in ('l1','l2','l3','l4'):
    z=V[[c+'score','x5','date']].dropna(); cs=z.groupby('date').apply(lambda g: g[c+'score'].rank().corr(g.x5.rank()) if len(g)>=8 else np.nan).dropna(); print(f"  {c} 점수 5일 횡단면 IC {cs.mean():+.3f} (t {nw(cs,5):+.1f}, 일수 {len(cs)})")
