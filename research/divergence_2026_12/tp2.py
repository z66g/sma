import pandas as pd, numpy as np, warnings, io, contextlib; warnings.filterwarnings('ignore')
with contextlib.redirect_stdout(io.StringIO()): exec(open('tp.py').read().split("# ── 2. 이벤트 스터디")[0])
dd = px/px.rolling(60, min_periods=30).max() - 1
fwd = lambda h: px.shift(-h)/px - 1
fmin = pd.concat([px.shift(-k) for k in range(1, 41)]).groupby(level=0).min().reindex(px.index)/px - 1
fmax = pd.concat([px.shift(-k) for k in range(1, 41)]).groupby(level=0).max().reindex(px.index)/px - 1
mkt = px.pct_change().mean(1)                      # 동일가중 유니버스
def xfwd(h):
    f = fwd(h); return f.sub(f.mean(1), axis=0)
# 바닥 확인 트리거: 최근 20일 안에 −20% 이하 낙폭 상태였고, 오늘 종가가 직전 20일 최고 종가를 넘음 (10일 내 첫 발생)
was_down = (dd <= -0.20).rolling(20).max().fillna(0).astype(bool)
brk = px > px.shift(1).rolling(20).max()
trig = was_down & brk & ~(brk.shift(1).rolling(10).max().fillna(0).astype(bool))
# 천장 확인 트리거: 최근 20일 안에 급등 후 고점 부근이었고, 오늘 종가가 직전 20일 최저 종가 아래 (10일 내 첫 발생)
was_up = ((px.pct_change(60) >= 0.25) & (dd >= -0.05)).rolling(20).max().fillna(0).astype(bool)
bdn = px < px.shift(1).rolling(20).min()
trig_dn = was_up & bdn & ~(bdn.shift(1).rolling(10).max().fillna(0).astype(bool))
def report(T, P, title, up=True):
    print(f"\n{title} — 발생 {int(T.values.sum()):,}건")
    for lab, m in (("신호 상위 20%", T & (P>=.8)), ("신호 중간 60%", T & (P>=.2) & (P<.8)), ("신호 하위 20%", T & (P<.2)), ("전체", T)):
        n = int(m.values.sum())
        if n < 20: print(f"  {lab}: n={n} (표본 부족)"); continue
        r20, r40, x40 = fwd(20)[m].stack(), fwd(40)[m].stack(), xfwd(40)[m].stack()
        if up: ok = ((fmin >= -0.08) & (fwd(40) >= 0.10))[m].stack().mean()
        else:  ok = ((fmax <= 0.08) & (fwd(40) <= -0.10))[m].stack().mean()
        print(f"  {lab}: n={n:4d} · 20일 뒤 {r20.mean()*100:+5.1f}% · 40일 뒤 {r40.mean()*100:+5.1f}% (종목 평균 대비 {x40.mean()*100:+5.1f}%p) · {'반등 지속' if up else '하락 지속'} 비율 {ok*100:.0f}% · 40일 내 {'최대 낙폭' if up else '최대 반등'} {((fmin if up else fmax)[m].stack().mean())*100:+.1f}%")
    a = xfwd(40).where(T & (P>=.8)).mean(1); b = xfwd(40).where(T & (P<.2)).mean(1)
    d = (a-b).dropna(); print(f"  상위−하위 40일 초과수익 차이 {d.mean()*100:+.1f}%p (같은 날 둘 다 있던 {len(d)}일, t {nw(d,40):+.1f}) · 상위 평균 t {nw(a,40):+.1f} · 하위 평균 t {nw(b,40):+.1f}")
report(trig, P60, "[바닥 확인] 낙폭 −20% 이후 20일 신고가 돌파 × 매집 추적(60일) 순위")
report(trig_dn, P60, "[천장 확인] 급등 후 20일 신저가 이탈 × 매집 추적(60일) 순위", up=False)
