import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
hp = pd.read_pickle('hpan.pkl'); px = hp['c']; B = pd.read_pickle('bars.pkl')['bars']; lh = B['15:30'].reindex(px.index)
r1 = px.pct_change()
def xs_resid(y, x):
    yc = y.sub(y.mean(1),axis=0); xc = x.sub(x.mean(1),axis=0); m = yc.notna()&xc.notna(); yc, xc = yc.where(m), xc.where(m)
    return yc.sub(xc.mul((yc*xc).sum(1)/(xc**2).sum(1),axis=0))
def sig(n):
    s = lh.rolling(n, min_periods=int(n*0.8)).sum(); v = r1.rolling(n).std(); r = px.pct_change(n)
    z = xs_resid(xs_resid(s, v), xs_resid(r, v)); return z.div(z.std(1),axis=0)
Z60, Z20 = sig(60), sig(20)
P60, P20 = Z60.rank(axis=1,pct=True), Z20.rank(axis=1,pct=True)
def nw(x,lag):
    x=np.asarray(pd.Series(x).dropna()); n=len(x)
    if n<8: return np.nan
    mu=x.mean(); e=x-mu; v=(e**2).sum()/n
    for k in range(1,min(lag,n-1)+1): v+=2*(1-k/(lag+1))*(e[k:]*e[:-k]).sum()/n
    return mu/np.sqrt(v/n) if v>0 else np.nan
# ── 1. 변곡점 정의: 종가 지그재그 (반전 폭 = max(15%, 3×20일 변동성×√20 의 절반)) → 확정된 저점·고점
def pivots(c, thr=0.15):
    c = c.dropna(); lows, highs = [], []
    if len(c) < 60: return lows, highs
    direction, ext_i, ext_v = 0, c.index[0], c.iloc[0]
    for d, v in c.items():
        if direction >= 0:
            if v > ext_v: ext_i, ext_v = d, v
            elif v < ext_v*(1-thr): highs.append(ext_i); direction, ext_i, ext_v = -1, d, v
        if direction <= 0:
            if v < ext_v: ext_i, ext_v = d, v
            elif v > ext_v*(1+thr): lows.append(ext_i); direction, ext_i, ext_v = 1, d, v
    return lows, highs
LOW = pd.DataFrame(False, index=px.index, columns=px.columns); HIGH = LOW.copy()
for s in px.columns:
    lo, hi = pivots(px[s]); LOW.loc[lo, s] = True; HIGH.loc[hi, s] = True
print(f"변곡점(15% 이상 반전으로 확정): 저점 {int(LOW.values.sum())}개 · 고점 {int(HIGH.values.sum())}개 · 종목당 평균 저점 {LOW.sum().mean():.1f}개 (720거래일)")
# ── 2. 이벤트 스터디: 저점·고점 전후 신호 순위(백분위) 평균
def event(M, P, offs=(-40,-20,-10,-5,0,5,10,20,40)):
    out = {}
    pos = np.argwhere(M.values)
    for o in offs:
        vals = [P.values[i+o, j] for i, j in pos if 0 <= i+o < len(P)]
        vals = np.array(vals, dtype=float); out[o] = np.nanmean(vals)
    return out
for nm, M in (("저점", LOW), ("고점", HIGH)):
    for sn, P in (("60일 신호", P60), ("20일 신호", P20)):
        e = event(M, P); print(f"{nm} 전후 {sn} 평균 순위(50 = 평균): " + "  ".join(f"{k:+d}일 {v*100:.0f}" for k, v in e.items()))
# ── 3. 실전 관점: '하락 중인 종목'에서 신호가 바닥을 가려내는가
dd = px/px.rolling(60, min_periods=30).max() - 1
fmin = pd.concat([px.shift(-k) for k in range(1, 41)]).groupby(level=0).min().reindex(px.index)/px - 1     # 이후 40일 최저 (종가 대비)
f40 = px.shift(-40)/px - 1; f20 = px.shift(-20)/px - 1
state = dd <= -0.20
bottom = (fmin >= -0.05) & (f40 >= 0.15)                # '바닥이었다': 이후 40일간 5% 넘게 더 안 빠지고 40일 뒤 15% 이상 위
print(f"\n[하락 중(60일 고점 대비 −20% 이하) 종목·일 {int(state.values.sum()):,}건] 바닥이었던 비율 = {bottom[state].stack().mean()*100:.1f}%")
def by_bucket(P, label, cond=state, target=bottom, extra=None):
    rows=[]
    for lo, hi, nm in ((0,.2,'하위 20%'),(.2,.4,'20~40%'),(.4,.6,'40~60%'),(.6,.8,'60~80%'),(.8,1.01,'상위 20%')):
        m = cond & (P >= lo) & (P < hi)
        rate = target[m].stack().mean()*100; n = int(m.values.sum())
        rows.append(f"{nm} {rate:.1f}%(n={n:,})")
    top = (target.where(cond & (P>=.8))).mean(1); bot = (target.where(cond & (P<.2))).mean(1); d = (top-bot).dropna()
    print(f"  {label}: " + " · ".join(rows) + f"  | 상위−하위 {d.mean()*100:+.1f}%p (t {nw(d,40):+.1f})")
by_bucket(P60, "60일 신호 순위별 '바닥이었던' 비율"); by_bucket(P20, "20일 신호 순위별 '바닥이었던' 비율")
dP = P20 - P20.shift(10); by_bucket(dP.rank(axis=1,pct=True), "20일 신호의 10일 변화 순위별")
# 이후 추가 하락 폭 / 20일·40일 수익
for nm, P in (("60일 신호", P60), ("20일 신호", P20)):
    o=[]
    for lab, m in (("상위 20%", state & (P>=.8)), ("하위 20%", state & (P<.2))):
        o.append(f"{lab}: 이후 40일 최대 추가 하락 {fmin[m].stack().mean()*100:+.1f}% · 20일 뒤 {f20[m].stack().mean()*100:+.1f}% · 40일 뒤 {f40[m].stack().mean()*100:+.1f}%")
    print(f"  [{nm}] " + " | ".join(o))
# ── 4. 상승 중 종목에서 고점 가려내기
up = (px.pct_change(60) >= 0.25) & (dd >= -0.05)
fmax = pd.concat([px.shift(-k) for k in range(1, 41)]).groupby(level=0).max().reindex(px.index)/px - 1
top_ = (fmax <= 0.05) & (f40 <= -0.15)
print(f"\n[급등 후 고점 부근(60일 +25% 이상, 고점 대비 −5% 이내) {int(up.values.sum()):,}건] 고점이었던 비율 = {top_[up].stack().mean()*100:.1f}%")
by_bucket(P60, "60일 신호 순위별 '고점이었던' 비율", cond=up, target=top_); by_bucket(P20, "20일 신호 순위별 '고점이었던' 비율", cond=up, target=top_)
