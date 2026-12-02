import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
exec(open('bt1.py').read().split("sigs = {")[0].replace("print('days'","#print('days'").replace("print('abs","#print('abs"))
st0 = P('clv_flow_usd'); adv = P('adv20_usd')
# 형성 기간 N일: 누적 흐름(거래대금 대비) vs 누적 수익률 → 범주형 괴리
def cat_test(N, hs=(5,10,20,40,60)):
    cf = st0.rolling(N).sum()/adv; rN = px.pct_change(N)
    rx = rN.sub(rN.median(1),axis=0); fx = cf.sub(cf.median(1),axis=0)   # 횡단면 상대
    cats = {'매집 괴리(가격↓·흐름↑)': (rx<0)&(fx>0), '분산 괴리(가격↑·흐름↓)': (rx>0)&(fx<0), '동반 상승': (rx>0)&(fx>0), '동반 하락': (rx<0)&(fx<0)}
    # 강한 괴리: 하위 30% 수익률 & 상위 30% 흐름
    rq, fq = rN.rank(axis=1,pct=True), cf.rank(axis=1,pct=True)
    cats['강한 매집 괴리(수익률 하위30%·흐름 상위30%)'] = (rq<=0.3)&(fq>=0.7)
    cats['강한 분산 괴리(수익률 상위30%·흐름 하위30%)'] = (rq>=0.7)&(fq<=0.3)
    print(f"\n== 형성 {N}일 ==  (초과수익 bp, 괄호=t, n=일평균 종목수)")
    print(f"{'':38s}" + "".join(f"{'h='+str(h):>14s}" for h in hs))
    for k,m in cats.items():
        row=f"{k:38s}"
        for h in hs:
            f = fwd(h,1); s = f[m].mean(1)
            row += f"{s.mean()*1e4:+7.0f}({nw_t(s,h):+4.1f})"
        print(row + f"  n={m.sum(1).mean():.1f}")
for N in (5,20,60): cat_test(N)
# 연속형: 20일/60일 누적 흐름 잔차
for N in (20,60):
    cf = st0.rolling(N).sum()/adv; rN = px.pct_change(N)
    evaluate(cf, f'cumflow{N}', hs=(5,10,20,40,60)); evaluate(xs_resid(cf, rN), f'DIVERGENCE cumflow{N} resid on ret{N}', hs=(5,10,20,40,60))
# 하위 기간 안정성: score h=10
f = fwd(10,1); ic = score.rank(axis=1).corrwith(f.rank(axis=1),axis=1).dropna()
h1, h2 = ic.iloc[:len(ic)//2], ic.iloc[len(ic)//2:]
print(f"\nscore IC(h=10) 전반기 {h1.mean():+.4f} · 후반기 {h2.mean():+.4f}")
