import pandas as pd, numpy as np, warnings, io as _io, contextlib; warnings.filterwarnings('ignore')
with contextlib.redirect_stdout(_io.StringIO()): exec(open('bt6.py').read().split("test('dio', feats, label=")[0])
fs=['lh','lhz','lhup','d_ats','clv','d_short','short','intra','sf','d_dp']
test('dio', fs, ctrl=['ret','vol','ats'], label='[추적] 같은 분기 ΔIO — 수익률·변동성·ATS 수준 통제')
test('netbuy', fs, ctrl=['ret','vol','ats'], label='[추적] 순매수 기관 비율 — 수익률·변동성·ATS 수준 통제')
# ── 비중첩 20거래일 리밸런싱: 최종 신호 = 마감 30분 60일 누적 ⟂ (변동성, 60일 수익률)
with contextlib.redirect_stdout(_io.StringIO()): exec(open('bt5.py').read().split("print(\"== 변동성 통제")[0])
vol60 = r1.rolling(60).std(); s60 = roll(lh,60); r60 = px.pct_change(60)
sig = xs_resid(xs_resid(s60, vol60), xs_resid(r60, vol60))
def nonoverlap(sig, H=20, start=0, top=0.2):
    idx = sig.dropna(how='all').index; out=[]
    for i in range(start, len(idx)-H-1, H):
        d = idx[i]; pos = px.index.get_loc(d)
        if pos+1+H >= len(px): break
        f = (px.iloc[pos+1+H]/px.iloc[pos+1]-1); s = sig.loc[d]; m = s.notna()&f.notna()
        q = s[m].rank(pct=True); fx = f[m]-f[m].mean()
        out.append((d, fx[q>1-top].mean(), fx[q<=top].mean(), np.corrcoef(s[m].rank(), f[m].rank())[0,1]))
    return pd.DataFrame(out, columns=['d','top','bot','ic']).set_index('d')
print("\n== 비중첩 20거래일 리밸런싱 (시작일 0/5/10/15 네 가지 평균) ==")
for nm, sg in (("마감누적 ⟂ 변동성·수익률 (괴리 신호)", sig), ("마감누적 표준화(단독)", pd.read_pickle('lh.pkl')['s60z']), ("60일 모멘텀(참고)", r60)):
    res = [nonoverlap(sg, 20, st) for st in (0,5,10,15)]
    ls = [ (r.top-r.bot) for r in res]; n = np.mean([len(x) for x in ls])
    mu = np.mean([x.mean() for x in ls]); sd = np.mean([x.std() for x in ls]); hit = np.mean([(x>0).mean() for x in ls]); topx = np.mean([r.top.mean() for r in res]); botx = np.mean([r.bot.mean() for r in res]); ic = np.mean([r.ic.mean() for r in res])
    print(f"{nm:34s} 기간수≈{n:.0f} · 상위−하위 {mu*1e4:+.0f}bp/20일 (연 {mu*12.6*100:+.1f}%) · t≈{mu/sd*np.sqrt(n):+.1f} · 적중 {hit:.0%} · 상위 {topx*1e4:+.0f}bp 하위 {botx*1e4:+.0f}bp · IC {ic:+.3f}")
# ── 테마 단위: 테마별 평균 신호 → 테마 상대수익률
meta = pd.read_pickle('flow.pkl').query("grp=='theme'").drop_duplicates('symbol').set_index('symbol')
th = meta.theme_id.reindex(px.columns)
def bytheme(x): return x.T.groupby(th).mean().T
tsig = bytheme(sig.rank(axis=1,pct=True)); tsz = bytheme(pd.read_pickle('lh.pkl')['s60z'].rank(axis=1,pct=True)); tmom = bytheme(r60.rank(axis=1,pct=True))
print(f"\n== 테마 단위 ({tsig.shape[1]}개 테마, 종목 신호 순위의 평균) ==")
for nm, sg in (("괴리 신호", tsig), ("마감누적 표준화", tsz), ("60일 모멘텀", tmom)):
    o=[]
    for hh in (10,20,40,60):
        f = bytheme((px.shift(-(1+hh))/px.shift(-1)-1).clip(-0.6,1.5)); f = f.sub(f.mean(1),axis=0)
        ic = sg.rank(axis=1).corrwith(f.rank(axis=1),axis=1); q = sg.rank(axis=1,pct=True); sp = f[q>0.75].mean(1)-f[q<=0.25].mean(1)
        o.append(f"h{hh}: IC {ic.mean():+.3f}(t{nw_t(ic,hh):+.1f}) 상위−하위25% {sp.mean()*1e4:+.0f}bp(t{nw_t(sp,hh):+.1f})")
    print(f"{nm:14s}", " | ".join(o))
pd.to_pickle(sig,'final_sig.pkl')
