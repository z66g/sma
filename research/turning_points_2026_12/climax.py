"""비교 기준: 투매 거래량(거래량 급증 + 60일 신저가) — 히트맵 98종목 3년 일봉. 정의는 실행 전에 고정."""
import numpy as np, pandas as pd, yfinance as yf, warnings; warnings.filterwarnings('ignore')
syms=sorted(pd.read_pickle('../research/flow.pkl').query("grp=='theme'").symbol.unique())
px=yf.download(syms,period='3y',interval='1d',auto_adjust=False,group_by='ticker',progress=False,threads=False)
have=set(px.columns.get_level_values(0)); F=lambda f: pd.DataFrame({s:px[s][f] for s in syms if s in have})
C,H,L,V=F('Close'),F('High'),F('Low'),F('Volume'); idx=C.index
def nw(x,lag):
    x=np.asarray(pd.Series(x).dropna(),dtype=float); n=len(x)
    if n<8: return np.nan
    mu=x.mean(); e=x-mu; v=(e**2).sum()/n
    for k in range(1,min(lag,n-1)+1): v+=2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(v/n) if v>0 else np.nan
def pivots(c,thr=0.15):
    c=c.dropna(); lows=[]; 
    if len(c)<60: return lows
    direction,ext_i,ext_v=0,c.index[0],c.iloc[0]
    for d,v in c.items():
        if direction>=0:
            if v>ext_v: ext_i,ext_v=d,v
            elif v<ext_v*(1-thr): direction,ext_i,ext_v=-1,d,v
        if direction<=0:
            if v<ext_v: ext_i,ext_v=d,v
            elif v>ext_v*(1+thr): lows.append(ext_i); direction,ext_i,ext_v=1,d,v
    return lows
pos={d:i for i,d in enumerate(idx)}; lowpos={s:[pos[d] for d in pivots(C[s])] for s in C.columns}
dd=C/C.rolling(60,min_periods=30).max()-1
vr=V/V.rolling(20).mean().shift(1); newlow=L<=L.rolling(60,min_periods=30).min(); rngpos=(C-L)/(H-L).replace(0,np.nan)
fmin=pd.concat([C.shift(-k) for k in range(1,41)]).groupby(level=0).min().reindex(idx)/C-1; f40=C.shift(-40)/C-1; xf40=f40.sub(f40.mean(1),axis=0)
state=dd<=-0.20; bottom=((fmin>=-0.05)&(f40>=0.15)).where(f40.notna())
def near(E):
    ev=[(s,i) for s in C.columns for i in np.where(E[s].fillna(False).values)[0]]
    return len(ev), (np.mean([any(abs(i-j)<=5 for j in lowpos[s]) for s,i in ev]) if ev else np.nan)
base_n,base=near(state)
print(f"저점 {sum(len(v) for v in lowpos.values())}개 · 하락 상태 {base_n:,}건 중 저점 ±5일 안 {base*100:.1f}% · '바닥이었던' 비율 {bottom[state].stack().mean()*100:.1f}%")
for nm,E in (("투매 거래량: 거래량 3배 이상 + 60일 신저가", state&(vr>=3)&newlow),
             ("  그중 종가가 당일 범위 위쪽 절반(반전 봉)", state&(vr>=3)&newlow&(rngpos>=0.5)),
             ("  그중 종가가 아래쪽 절반", state&(vr>=3)&newlow&(rngpos<0.5)),
             ("거래량 2배 이상 + 60일 신저가", state&(vr>=2)&newlow),
             ("60일 신저가만 (거래량 무관)", state&newlow)):
    n,nr=near(E); a=bottom.where(E).mean(1); b=bottom.where(state&~E).mean(1); d=(a-b).dropna()
    print(f"{nm:34s} n={n:5d} · 저점 ±5일 안 {nr*100:5.1f}% · 바닥률 {bottom[E].stack().mean()*100:5.1f}% (그 외 {bottom[state&~E].stack().mean()*100:.1f}%, 차이 t {nw(d,40):+.1f}) · 40일 뒤 {f40[E].stack().mean()*100:+5.1f}% (종목 평균 대비 {xf40[E].stack().mean()*100:+.1f}%p) · 추가 하락 {fmin[E].stack().mean()*100:+.1f}%")
