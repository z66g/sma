#!/usr/bin/env python3
"""리포트 신뢰도 점검 (scorecard) — 과거 리포트가 내놓은 전망을 이후 실제 주가와 대조한다.

  python3 tools/scorecard.py            # state/scorecard.json + reports/scorecard.html 갱신
  python3 tools/scorecard.py --print    # 표만 출력 (파일 쓰지 않음)

무엇을 검증하나 (리포트의 '전망' 요소만 — 다크풀 비중·공매도 비중 같은 측정값 자체는 대상이 아니다)
  scenario     시나리오 확률: 강세 판정 종목이 약세 판정 종목보다 이후 수익이 좋았나
  phase        Phase 3 방향: UPWARD 판정이 DOWNWARD 판정보다 Phase 3 종료일까지 수익이 좋았나
  l1..l4       레이어 신호: BULLISH 가 BEARISH 보다 좋았나
  max_pain     만기 종가가 (같은 거리의 반대편 가상 레벨보다) Max Pain 에 가까웠나
  gamma        감마 플립 위(양감마)에서 이후 변동성이 더 낮았나
  levels       지지·저항이 (같은 거리의 반대편 가상 레벨보다) 덜 깨졌나
  final_absorption / gamma_squeeze   패턴이 뜬 종목이 같은 날 다른 종목보다 좋았나

방법
  - 세션 날짜: v3 리포트는 date 그대로, 구버전(v2)은 실행일(KST) 직전 거래일.
  - 진입 = 세션 다음 거래일 시가, 평가 = h 거래일 뒤 종가. 초과수익 = 같은 구간 SPY 대비.
  - 통계: 날짜별로 묶어 평균한 뒤(같은 날 종목들은 독립이 아니므로) Newey-West t.
  - 판정: 날짜 수 < 40 → 표본 부족 · t ≥ +2 → 확인됨 · t ≤ −2 → 반대로 나타남 · 그 외 → 미확인.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from smartmoney import calendar as cal  # noqa: E402

REPORTS = ROOT / "reports"
OUT_JSON = ROOT / "state" / "scorecard.json"
OUT_HTML = REPORTS / "scorecard.html"
MIN_DAYS = 40
H = 10                       # 기본 평가 기간(거래일)
INDEX_MAP = {"^SPX": "^GSPC", "SPX": "^GSPC", "NDX": "^NDX"}

STATUS_KO = {"SUPPORTED": "확인됨", "UNPROVEN": "미확인", "CONTRADICTED": "반대로 나타남", "INSUFFICIENT": "표본 부족"}


# ─── 수집 ────────────────────────────────────────────────────────────────────
def _get(d: Any, *keys: str) -> Any:
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def load_reports() -> pd.DataFrame:
    rows = []
    for f in sorted(REPORTS.glob("20*/*_20*.json")):
        m = re.match(r"^([A-Z.\-\^]+)_(\d{4}-\d{2}-\d{2})\.json$", f.name)
        if not m:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        schema = int(d.get("schema") or 2)
        run = date.fromisoformat(d.get("date") or m.group(2))
        sess = run if schema >= 3 else cal.prev_trading_day(run)
        sc = d.get("scenarios") or {}
        rows.append(dict(
            ticker=d.get("ticker") or m.group(1), session=pd.Timestamp(sess), schema=schema, is_index=bool(d.get("is_index")),
            price=d.get("price"), pA=sc.get("A_bullish"), pB=sc.get("B_neutral"), pC=sc.get("C_bearish"),
            patterns="|".join(map(str, d.get("patterns") or [])),
            l1=_get(d, "l1", "signal"), l2=_get(d, "l2", "signal"), l3=_get(d, "l3", "signal"), l4=_get(d, "l4", "signal"),
            mp=_get(d, "l3", "max_pain"), expiry=_get(d, "l3", "expiry"), dte=_get(d, "l3", "dte"), flip=_get(d, "l3", "flip_zone"),
            res=_get(d, "l4", "immediate_resistance"), sup=_get(d, "l4", "immediate_support"),
            p3dir=_get(d, "phase", "p3_direction"), p3end=(_get(d, "phase", "p3_end") or (re.findall(r"\d{4}-\d{2}-\d{2}", str(_get(d, "phase", "p3_date") or "")) or [None])[-1]),
        ))
    D = pd.DataFrame(rows)
    if D.empty:
        return D
    D = D.sort_values(["ticker", "session", "schema"]).drop_duplicates(["ticker", "session"], keep="last")
    return D[~D.is_index].reset_index(drop=True)


CLOSEFLOW = ROOT / "state" / "closeflow"
CAL_EDGES = [-100, -25, -5, 5, 25, 100]      # 강세 확률 − 약세 확률(%p) 구간
CAL_PRIOR = 100                               # 기준 빈도 쪽으로 당기는 가상 표본 수


def load_closeflow() -> pd.DataFrame:
    """매집 추적 지표의 실전 기록 (state/closeflow/{세션}.json — 그날 계산해 커밋한 값만, 소급 계산 없음)."""
    rows = []
    for f in sorted(CLOSEFLOW.glob("20*.json")):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for sym, v in (p.get("symbols") or {}).items():
            if v.get("grp") != "etf" and v.get("pct") is not None:
                rows.append({"ticker": sym, "session": pd.Timestamp(p["session"]), "pct": float(v["pct"]), "flag": v.get("flag") or "",
                             "stance": v.get("stance") or ""})
    return pd.DataFrame(rows)


def load_prices(tickers: List[str], start: pd.Timestamp) -> Dict[str, pd.DataFrame]:
    import yfinance as yf
    syms = sorted({INDEX_MAP.get(t, t) for t in tickers} | {"SPY"})
    px = yf.download(syms, start=(start - pd.Timedelta(days=45)).date().isoformat(), interval="1d", auto_adjust=False,
                     group_by="ticker", progress=False, threads=False)
    out = {}
    have = set(px.columns.get_level_values(0))
    for f in ("Open", "High", "Low", "Close"):
        out[f] = pd.DataFrame({s: px[s][f] for s in syms if s in have})
    return out


# ─── 통계 ────────────────────────────────────────────────────────────────────
def nw_t(x: pd.Series, lag: int) -> Optional[float]:
    v = np.asarray(pd.Series(x).dropna(), dtype=float)
    n = len(v)
    if n < 8:
        return None
    mu = v.mean()
    e = v - mu
    var = (e ** 2).sum() / n
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * (e[k:] * e[:-k]).sum() / n
    return float(mu / math.sqrt(var / n)) if var > 0 else None


def verdict(days: int, t: Optional[float], good_sign: int = 1) -> str:
    if days < MIN_DAYS or t is None:
        return "INSUFFICIENT"
    s = t * good_sign
    return "SUPPORTED" if s >= 2 else "CONTRADICTED" if s <= -2 else "UNPROVEN"


def stat(series: pd.Series, lag: int, n: int, good_sign: int = 1, scale: float = 100.0) -> Dict[str, Any]:
    s = pd.Series(series).dropna()
    t = nw_t(s, lag)
    return {"n": int(n), "days": int(len(s)), "effect": (round(float(s.mean()) * scale, 2) if len(s) else None),
            "t": (round(t, 1) if t is not None else None), "status": verdict(len(s), t, good_sign)}


# ─── 평가 ────────────────────────────────────────────────────────────────────
def calibration(D: pd.DataFrame, P: Dict[str, pd.DataFrame]) -> Optional[Dict[str, Any]]:
    """모델 판정 구간별 실제 결과 빈도 (보정 확률).

    결과 정의: 세션 다음 거래일 시가 → 10거래일 뒤 종가 수익률이 그 종목의 평소 10일 변동폭(20일 일간 변동성 × √10)의
    절반을 넘어 오르면 '상승', 그만큼 내리면 '하락', 그 사이는 '횡보'. 구간별 빈도는 표본이 적을수록 전체 빈도 쪽으로 당긴다.
    """
    O, C = P["Open"], P["Close"]
    idx = C.index
    pos = {d: i for i, d in enumerate(idx)}
    vol = C.pct_change().rolling(20).std()
    rows = []
    for t, d, a, c_, sch in zip(D.ticker, D.session, D.pA, D.pC, D.schema):
        i = pos.get(d)
        if i is None or t not in C or a is None or c_ is None or i + H >= len(idx):
            continue
        o, c, v = O[t].iloc[i + 1], C[t].iloc[i + H], vol[t].iloc[i]
        if not (o and o > 0 and c == c and v == v and v > 0):
            continue
        r, band = c / o - 1, 0.5 * v * math.sqrt(H)
        rows.append((float(a) - float(c_), "A" if r > band else "C" if r < -band else "B", int(sch)))
    if len(rows) < 200:
        return None
    df = pd.DataFrame(rows, columns=["spread", "out", "schema"])
    v3 = df[df.schema >= 3]
    use, basis = (v3, "v3") if len(v3) >= 600 else (df, "all")
    base = {k: float((use.out == k).mean()) for k in "ABC"}
    buckets = []
    for lo, hi in zip(CAL_EDGES[:-1], CAL_EDGES[1:]):
        b = use[(use.spread > lo) & (use.spread <= hi)] if lo > -100 else use[use.spread <= hi]
        n = len(b)
        pr = {k: ((b.out == k).sum() + CAL_PRIOR * base[k]) / (n + CAL_PRIOR) for k in "ABC"}
        buckets.append({"lo": lo, "hi": hi, "n": int(n), **{k: round(pr[k] * 100, 1) for k in "ABC"},
                        "raw": {k: (round(float((b.out == k).mean()) * 100, 1) if n else None) for k in "ABC"}})
    return {"horizon_days": H, "basis": basis, "n": int(len(use)), "prior": CAL_PRIOR,
            "base": {k: round(v * 100, 1) for k, v in base.items()}, "buckets": buckets}


def evaluate(D: pd.DataFrame, P: Dict[str, pd.DataFrame], CFD: Optional[pd.DataFrame] = None) -> List[Dict[str, Any]]:
    O, Hi, Lo, C = P["Open"], P["High"], P["Low"], P["Close"]
    idx = C.index
    pos = {d: i for i, d in enumerate(idx)}
    D = D[D.ticker.isin(C.columns)].copy()
    D["i"] = D.session.map(pos)
    D = D.dropna(subset=["i"])
    D["i"] = D.i.astype(int)

    def fwd(t: str, i: int, h: int) -> float:
        if i + h >= len(idx):
            return np.nan
        o, c = O[t].iloc[i + 1], C[t].iloc[i + h]
        return c / o - 1 if o and o > 0 else np.nan

    D["x"] = [fwd(t, i, H) - fwd("SPY", i, H) for t, i in zip(D.ticker, D.i)]
    absr = C.pct_change().abs()

    def spread(mask_a, mask_b, col="x", lag=H):
        a = D.loc[mask_a].groupby("session")[col].mean()
        b = D.loc[mask_b].groupby("session")[col].mean()
        return (a - b).dropna(), a, b

    def rel(mask, col="x"):
        g = D.loc[mask].groupby("session")[col].mean()
        allm = D.groupby("session")[col].mean()
        return (g - allm.reindex(g.index)).dropna()

    def both(fn):
        """전체 / 새 엔진(v3) 두 구간에 같은 계산."""
        return {"all": fn(D.schema >= 0), "v3": fn(D.schema >= 3)}

    claims: List[Dict[str, Any]] = []
    top = D[["pA", "pB", "pC"]].astype(float).idxmax(axis=1)

    # 1. 시나리오
    def _sc(sel):
        a, c = sel & (top == "pA"), sel & (top == "pC")
        s, ma, mc = spread(a, c)
        r = stat(s, H, int(a.sum() + c.sum()))
        r["detail"] = f"강세 판정 {ma.mean() * 100:+.1f}% · 약세 판정 {mc.mean() * 100:+.1f}% (SPY 대비, {H}일)" if len(ma) and len(mc) else ""
        return r
    claims.append({"id": "scenario", "label": "시나리오 확률", "what": f"강세 판정 종목이 약세 판정 종목보다 이후 {H}거래일 수익이 좋았는가",
                   "unit": "%p", **both(_sc)})

    # 2. Phase 3 방향 (Phase 3 종료일까지)
    def p3ret(t, i, end):
        if not end:
            return np.nan
        j = idx.searchsorted(pd.Timestamp(end), side="right") - 1
        if j <= i or pd.Timestamp(end) > idx[-1]:
            return np.nan
        return (C[t].iloc[j] / O[t].iloc[i + 1] - 1) - (C["SPY"].iloc[j] / O["SPY"].iloc[i + 1] - 1)
    D["p3x"] = [p3ret(t, i, e) for t, i, e in zip(D.ticker, D.i, D.p3end)]

    def _ph(sel):
        a, c = sel & (D.p3dir == "UPWARD"), sel & (D.p3dir == "DOWNWARD")
        s, ma, mc = spread(a, c, "p3x")
        r = stat(s, H, int((a & D.p3x.notna()).sum() + (c & D.p3x.notna()).sum()))
        r["detail"] = f"상방 판정 {ma.mean() * 100:+.1f}% · 하방 판정 {mc.mean() * 100:+.1f}% (SPY 대비, Phase 3 종료일까지)" if len(ma) and len(mc) else ""
        return r
    claims.append({"id": "phase", "label": "Phase 3 방향", "what": "상방 판정이 하방 판정보다 Phase 3 종료일까지 수익이 좋았는가", "unit": "%p", **both(_ph)})

    # 3. 레이어 신호
    for k, nm in (("l1", "L1 다크풀 신호"), ("l2", "L2 공매도 신호"), ("l3", "L3 옵션 신호"), ("l4", "L4 차트 신호")):
        def _ly(sel, k=k):
            a, c = sel & (D[k] == "BULLISH"), sel & (D[k] == "BEARISH")
            s, ma, mc = spread(a, c)
            r = stat(s, H, int(a.sum() + c.sum()))
            r["detail"] = f"강세 신호 {ma.mean() * 100:+.1f}% · 약세 신호 {mc.mean() * 100:+.1f}% (SPY 대비, {H}일)" if len(ma) and len(mc) else ""
            return r
        claims.append({"id": k, "label": nm, "what": f"강세 신호 종목이 약세 신호 종목보다 이후 {H}거래일 수익이 좋았는가", "unit": "%p", **both(_ly)})

    # 4. Max Pain (DTE 1~5, 시작 거리 1% 초과): 만기 종가가 거울 레벨보다 Max Pain 에 가까운 비율 − 50%
    M = D[(D.dte >= 1) & (D.dte <= 5) & D.mp.notna() & D.expiry.notna() & D.price.notna()].copy()
    M["ei"] = pd.to_datetime(M.expiry, errors="coerce").map(pos)
    M = M.dropna(subset=["ei"])
    M = M[M.ei > M.i]
    M["cexp"] = [C[t].iloc[int(e)] for t, e in zip(M.ticker, M.ei)]
    M["d0"] = (M.price - M.mp).abs() / M.price
    M = M[M.d0 > 0.01]
    M["win"] = ((M.cexp - M.mp).abs() < (M.cexp - (2 * M.price - M.mp)).abs()).astype(float) - 0.5

    def _mp(sel):
        m = M[sel.reindex(M.index).fillna(False)]
        r = stat(m.groupby("session").win.mean(), 3, len(m))
        r["detail"] = f"Max Pain 쪽에 더 가까웠던 비율 {(m.win.mean() + 0.5) * 100:.0f}% (우연이면 50%)" if len(m) else ""
        return r
    claims.append({"id": "max_pain", "label": "Max Pain 수렴", "what": "만기 종가가 같은 거리의 반대편 가상 레벨보다 Max Pain 에 가까웠는가 (만기 1~5일 전, 거리 1% 초과)",
                   "unit": "%p", **both(_mp)})

    # 5. 감마 레짐: 이후 5일 변동성 ÷ 직전 20일 변동성, 플립 위 − 아래 (음수 = 양감마에서 더 잔잔)
    G = D[D.flip.notna() & (D.flip > 0) & D.price.notna()].copy()

    def fv(t, i):
        if i + 5 >= len(idx):
            return np.nan
        base = absr[t].iloc[max(0, i - 19):i + 1].mean()
        return absr[t].iloc[i + 1:i + 6].mean() / base if base and base > 0 else np.nan
    G["fv"] = [fv(t, i) for t, i in zip(G.ticker, G.i)]
    G["above"] = G.price > G.flip

    def _gm(sel):
        g = G[sel.reindex(G.index).fillna(False)]
        a = g[g.above].groupby("session").fv.mean()
        b = g[~g.above].groupby("session").fv.mean()
        r = stat((a - b).dropna(), 5, int(g.fv.notna().sum()), good_sign=-1, scale=1.0)
        r["detail"] = f"이후 5일 변동성 배수: 플립 위 {g.fv[g.above].mean():.2f} · 플립 아래 {g.fv[~g.above].mean():.2f} (1 = 직전 20일과 같음)" if len(g) else ""
        return r
    claims.append({"id": "gamma", "label": "감마 레짐", "what": "현물이 감마 플립 위(양감마)일 때 이후 5일 변동성이 더 낮았는가", "unit": "배", **both(_gm)})

    # 6. 지지·저항: 이후 10일 안 돌파율 − 거울 레벨 돌파율 (음수 = 레벨이 버팀)
    S = D[D.sup.notna() & D.res.notna() & D.price.notna()].copy()
    S = S[(S.sup > 0) & (S.sup < S.price) & (S.res > S.price)]

    def brk(t, i, lvl, down):
        if i + 10 >= len(idx):
            return np.nan
        return float(Lo[t].iloc[i + 1:i + 11].min() < lvl) if down else float(Hi[t].iloc[i + 1:i + 11].max() > lvl)
    S["real"] = [(brk(t, i, s, True) + brk(t, i, r, False)) / 2 for t, i, s, r in zip(S.ticker, S.i, S.sup, S.res)]
    S["mirror"] = [(brk(t, i, 2 * p - s, False) + brk(t, i, 2 * p - r, True)) / 2 for t, i, s, r, p in zip(S.ticker, S.i, S.sup, S.res, S.price)]

    def _lv(sel):
        s = S[sel.reindex(S.index).fillna(False)].dropna(subset=["real", "mirror"])
        g = s.groupby("session")
        r = stat(g.real.mean() - g.mirror.mean(), 10, len(s), good_sign=-1)
        r["detail"] = f"10일 안 돌파율: 실제 레벨 {s.real.mean() * 100:.0f}% · 같은 거리의 가상 레벨 {s.mirror.mean() * 100:.0f}%" if len(s) else ""
        return r
    claims.append({"id": "levels", "label": "지지·저항", "what": "지지·저항이 같은 거리의 반대편 가상 레벨보다 덜 깨졌는가 (이후 10거래일)", "unit": "%p", **both(_lv)})

    # 7. 패턴
    for pid, pat, nm in (("final_absorption", "FINAL_ABSORPTION", "최종 흡수 패턴"), ("gamma_squeeze", "GAMMA_SQUEEZE_SETUP", "감마 스퀴즈 셋업")):
        def _pt(sel, pat=pat):
            m = sel & D.patterns.str.contains(pat, na=False)
            r = stat(rel(m), H, int(m.sum()))
            r["detail"] = f"패턴이 뜬 종목의 같은 날 다른 종목 대비 {H}일 수익" if m.sum() else ""
            return r
        claims.append({"id": pid, "label": nm, "what": f"패턴이 뜬 종목이 같은 날 다른 종목보다 이후 {H}거래일 수익이 좋았는가", "unit": "%p", **both(_pt)})

    # 8. 매집 추적(마감 수급 괴리) — 실전 기록만: 상위 20% − 하위 20%, 20거래일
    if CFD is not None and len(CFD):
        F = CFD[CFD.ticker.isin(C.columns)].copy()
        F["i"] = F.session.map(pos)
        F = F.dropna(subset=["i"])
        F["i"] = F.i.astype(int)

        def f20(t, i):
            if i + 20 >= len(idx):
                return np.nan
            o = O[t].iloc[i + 1]
            return (C[t].iloc[i + 20] / o - 1) - (C["SPY"].iloc[i + 20] / O["SPY"].iloc[i + 1] - 1) if o and o > 0 else np.nan
        F["x20"] = [f20(t, i) for t, i in zip(F.ticker, F.i)]
        top = F[F.pct >= 80].groupby("session").x20.mean()
        bot = F[F.pct <= 20].groupby("session").x20.mean()
        r = stat((top - bot).dropna(), 20, int(F.x20.notna().sum()))
        r["detail"] = (f"상위 20% {top.mean() * 100:+.1f}% · 하위 20% {bot.mean() * 100:+.1f}% (SPY 대비, 20일)" if r["days"] else
                       f"기록 {F.session.nunique()}일째 — 20거래일 뒤 결과가 쌓이면 판정")
        claims.append({"id": "close_acc", "label": "마감 수급 괴리 (매집 추적)", "what": "마감 30분 흐름 상위 20% 종목이 하위 20%보다 이후 20거래일 수익이 좋았는가 (실전 기록만)",
                       "unit": "%p", "all": r, "v3": r})

        # 8-1. 행동 분류: 매집 구간 − 덜어내기 구간, 20거래일 (실전 기록만)
        hs = F[F.stance != ""]
        sa = hs[hs.stance == "ACCUMULATE"].groupby("session").x20.mean()
        sr = hs[hs.stance == "REDUCE"].groupby("session").x20.mean()
        rs = stat((sa - sr).dropna(), 20, int(hs[hs.stance.isin(["ACCUMULATE", "REDUCE"])].x20.notna().sum()))
        rs["detail"] = (f"매집 구간 {sa.mean() * 100:+.1f}% · 덜어내기 구간 {sr.mean() * 100:+.1f}% (SPY 대비, 20일)" if rs["days"] else
                        f"기록 {hs.session.nunique()}일째 — 20거래일 뒤 결과가 쌓이면 판정 (과거 자료 검증: +3.9%p, t 2.4)")
        claims.append({"id": "stance", "label": "행동 분류 (매집 구간 − 덜어내기 구간)", "what": "매집 구간 종목이 덜어내기 구간 종목보다 이후 20거래일 수익이 좋았는가 (실전 기록만)",
                       "unit": "%p", "all": rs, "v3": rs})

        # 9. 주의 종목: 같은 날 다른 종목 평균 대비 20거래일 (음수가 전망과 같은 방향)
        allm = F.groupby("session").x20.mean()
        hasflag = F[F.session >= F[F.flag != ""].session.min()] if (F.flag != "").any() else F.iloc[0:0]
        cg = hasflag[hasflag.flag == "CAUTION"].groupby("session").x20.mean()
        rc = stat((cg - allm.reindex(cg.index)).dropna(), 20, int(hasflag[hasflag.flag == "CAUTION"].x20.notna().sum()), good_sign=-1)
        rc["detail"] = (f"주의 종목의 같은 날 다른 종목 평균 대비 20일 수익" if rc["days"] else
                        f"기록 {hasflag.session.nunique()}일째 — 20거래일 뒤 결과가 쌓이면 판정")
        claims.append({"id": "caution", "label": "주의 종목 (가격·마감 흐름 동반 약세)", "what": "주의로 표시된 종목이 같은 날 다른 종목보다 이후 20거래일 부진했는가 (실전 기록만, 음수가 전망 방향)",
                       "unit": "%p", "all": rc, "v3": rc})

        # 10. 반전 확인 후보: 같은 날 다른 종목 평균 대비 40거래일
        def f40(t, i):
            if i + 40 >= len(idx):
                return np.nan
            o = O[t].iloc[i + 1]
            return C[t].iloc[i + 40] / o - 1 if o and o > 0 else np.nan
        F["r40"] = [f40(t, i) for t, i in zip(F.ticker, F.i)]
        all40 = F.groupby("session").r40.mean()
        tg = F[F.flag == "TURN"].groupby("session").r40.mean()
        rt = stat((tg - all40.reindex(tg.index)).dropna(), 40, int(F[F.flag == "TURN"].r40.notna().sum()))
        rt["detail"] = (f"반전 확인 후보의 같은 날 다른 종목 평균 대비 40일 수익" if rt["days"] else
                        f"발생 {int((F.flag == 'TURN').sum())}건 — 40거래일 뒤 결과가 쌓이면 판정 (드물게 발생)")
        claims.append({"id": "turn", "label": "반전 확인 후보", "what": "낙폭 뒤 20일 신고가 돌파 + 마감 흐름 상위 20% 종목이 같은 날 다른 종목보다 이후 40거래일 수익이 좋았는가 (실전 기록만)",
                       "unit": "%p", "all": rt, "v3": rt})

    for c in claims:
        use = "v3" if c["v3"]["status"] != "INSUFFICIENT" else "all"
        c["basis"] = use
        c["status"] = c[use]["status"]
        c["status_ko"] = STATUS_KO[c["status"]]
        b = c[use]
        eff = "—" if b["effect"] is None else f"{b['effect']:+.2f}{c['unit']}"
        c["text"] = f"{c['status_ko']} · 효과 {eff}" + (f" (t {b['t']:+.1f})" if b["t"] is not None else "") + f" · 표본 {b['n']}건/{b['days']}일"
    return claims


# ─── 출력 ────────────────────────────────────────────────────────────────────
C_ = {"bg": "#FFFFFF", "card": "#FAFAF8", "panel": "#F2F1EE", "border": "#E2E0DB", "txt": "#1C1B19", "muted": "#6E6A63",
      "bull": "#2F7254", "bear": "#B23B34", "warn": "#94630F", "info": "#2C4C9C", "line": "#CFCCC5"}
BADGE = {"SUPPORTED": ("#EDF4EF", C_["bull"]), "UNPROVEN": ("#F6F0E2", C_["warn"]), "CONTRADICTED": ("#F8EDEB", C_["bear"]),
         "INSUFFICIENT": ("#F2F1EE", C_["muted"])}
FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'


def _badge(status: str) -> str:
    bg, fg = BADGE[status]
    return (f'<span style="background:{bg};color:{fg};padding:2px 8px;border-radius:3px;font-size:11px;font-weight:600;'
            f'white-space:nowrap;">{STATUS_KO[status]}</span>')


def _cell(b: Dict[str, Any], unit: str) -> str:
    if b["effect"] is None:
        return f'<span style="color:{C_["muted"]};">표본 없음</span>'
    t = f" · t {b['t']:+.1f}" if b["t"] is not None else ""
    return (f'{_badge(b["status"])} <span style="font-variant-numeric:tabular-nums;">{b["effect"]:+.2f}{html.escape(unit)}{t}</span>'
            f'<div style="color:{C_["muted"]};font-size:11px;margin-top:2px;">{b["n"]:,}건 · {b["days"]}일'
            + (f' · {html.escape(b.get("detail") or "")}' if b.get("detail") else "") + "</div>")


def _cal_html(cal: Optional[Dict[str, Any]]) -> str:
    if not cal:
        return ""
    def rng(b):
        return (f"{b['lo']:+d} 이하" if b["lo"] <= -100 else f"{b['lo']:+d} 초과" if b["hi"] >= 100 else f"{b['lo']:+d} ~ {b['hi']:+d}")
    rows = "".join(f'<tr><td>{rng(b)}%p</td><td>{b["n"]:,}</td><td>{b["A"]:.0f}%</td><td>{b["B"]:.0f}%</td><td>{b["C"]:.0f}%</td>'
                   f'<td class="muted">{"—" if b["raw"]["A"] is None else f"{b['raw']['A']:.0f} / {b['raw']['B']:.0f} / {b['raw']['C']:.0f}"}</td></tr>' for b in cal["buckets"])
    return (f'<h2>보정 확률 — 같은 판정을 받았던 과거 리포트의 실제 결과</h2>'
            f'<div class="muted" style="margin-bottom:8px;">모델의 (강세 확률 − 약세 확률) 구간별로, 이후 {cal["horizon_days"]}거래일 동안 실제로 '
            f'올랐는지·횡보했는지·내렸는지의 빈도입니다. 오름/내림 기준은 그 종목의 평소 {cal["horizon_days"]}일 변동폭의 절반입니다. '
            f'표본이 적은 구간은 전체 빈도(상승 {cal["base"]["A"]:.0f}% · 횡보 {cal["base"]["B"]:.0f}% · 하락 {cal["base"]["C"]:.0f}%) 쪽으로 당겨 표시합니다. '
            f'구간 사이에 차이가 거의 없다면 모델 확률이 결과를 가르지 못했다는 뜻입니다. 표본 {cal["n"]:,}건.</div>'
            '<div class="tw"><table><tr><th>강세 − 약세 확률</th><th>표본</th><th>상승</th><th>횡보</th><th>하락</th><th>보정 전 실제 빈도 (상승/횡보/하락 %)</th></tr>'
            + rows + "</table></div>")


def render_page(card: Dict[str, Any]) -> str:
    rows = "".join(
        f'<tr><td><b>{html.escape(c["label"])}</b><div style="color:{C_["muted"]};font-size:11px;margin-top:2px;">{html.escape(c["what"])}</div></td>'
        f'<td>{_cell(c["all"], c["unit"])}</td><td>{_cell(c["v3"], c["unit"])}</td></tr>' for c in card["claims"])
    n_ok = sum(1 for c in card["claims"] if c["status"] == "SUPPORTED")
    n_bad = sum(1 for c in card["claims"] if c["status"] == "CONTRADICTED")
    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>리포트 신뢰도 점검</title>
<style>
body{{margin:0;background:{C_['bg']};color:{C_['txt']};font-family:{FONT};font-size:13px;line-height:1.55;}}
.wrap{{max-width:1100px;margin:0 auto;padding:20px 16px 48px;}}
h1{{font-size:20px;margin:0 0 4px;}} h2{{font-size:15px;margin:26px 0 8px;padding-bottom:5px;border-bottom:1px solid {C_['line']};}}
.muted{{color:{C_['muted']};}} a{{color:{C_['info']};}}
.box{{background:{C_['card']};border:0.5px solid {C_['border']};border-radius:4px;padding:12px 14px;margin-top:12px;}}
.tw{{overflow-x:auto;}} table{{border-collapse:collapse;width:100%;min-width:720px;}}
th{{background:{C_['panel']};color:{C_['muted']};padding:5px 8px;border:0.5px solid {C_['border']};text-align:left;font-weight:600;}}
td{{padding:7px 8px;border:0.5px solid {C_['border']};vertical-align:top;}} tr:nth-child(even) td{{background:{C_['card']};}}
ul{{margin:6px 0 0;padding-left:18px;}} li{{margin:3px 0;}}
</style></head><body><div class="wrap">
<div class="muted" style="font-size:12px;"><a href="./">← 전체 대시보드</a></div>
<h1>리포트 신뢰도 점검</h1>
<div class="muted">과거 리포트가 내놓은 전망을 이후 실제 주가와 대조한 결과 · {html.escape(card['window']['from'])} ~ {html.escape(card['window']['to'])} 세션 ·
리포트 {card['n_reports']:,}건 · {card['n_tickers']}종목 · 갱신 {html.escape(card['generated_at'][:16].replace('T', ' '))} UTC</div>
<div class="box"><b>요약</b> — 전망 요소 {len(card['claims'])}개 중 확인됨 {n_ok}개, 반대로 나타남 {n_bad}개, 나머지는 미확인 또는 표본 부족.
'미확인'은 틀렸다는 뜻이 아니라, 지금까지의 표본으로는 우연과 구분되지 않는다는 뜻입니다.
다크풀 비중·공매도 비중·옵션 미결제약정 같은 <b>측정값 자체</b>는 이 점검의 대상이 아닙니다 — 측정값을 근거로 한 <b>방향·수준 전망</b>만 대조합니다.</div>
<h2>전망 요소별 성적</h2>
<div class="tw"><table><tr><th style="width:34%;">전망 요소</th><th style="width:33%;">전체 기간</th><th style="width:33%;">새 엔진만 (v3, {html.escape(card['v3_from'] or '—')} 이후)</th></tr>{rows}</table></div>
{_cal_html(card.get('calibration'))}
<h2>읽는 법</h2>
<ul>
<li><b>효과</b>: 강세 쪽과 약세 쪽의 이후 수익 차이(%p) 등, 전망이 맞았다면 나와야 할 방향의 크기. 감마 레짐과 지지·저항은 음수가 전망과 같은 방향입니다.</li>
<li><b>t</b>: 효과가 우연히 나올 가능성을 재는 값. 대략 ±2를 넘어야 우연이 아니라고 볼 수 있습니다. 같은 날 여러 종목은 서로 독립이 아니어서 날짜 단위로 묶어 계산합니다.</li>
<li><b>판정</b>: 날짜 수 {MIN_DAYS}일 미만은 표본 부족 · t가 전망 방향으로 2 이상이면 확인됨 · 반대 방향으로 2 이상이면 반대로 나타남 · 그 외 미확인.</li>
<li>진입은 세션 다음 거래일 시가, 평가는 {H}거래일 뒤 종가(별도 표기 제외), 초과수익은 같은 구간 SPY 대비입니다. 거래 비용은 반영하지 않았습니다.</li>
<li>리포트 본문의 '검증 현황'은 새 엔진 표본이 {MIN_DAYS}일을 넘으면 새 엔진 기준, 그 전에는 전체 기간 기준으로 표시합니다.</li>
</ul>
</div></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true")
    a = ap.parse_args()
    D = load_reports()
    if D.empty:
        print("scorecard: 리포트 없음")
        return 0
    cnt = D.groupby("ticker").size()
    D = D[D.ticker.isin(cnt[cnt >= 20].index)]
    CFD = load_closeflow()
    P = load_prices(sorted(set(D.ticker.unique()) | set(CFD.ticker.unique() if len(CFD) else [])), D.session.min())
    D = D[D.ticker.isin(P["Close"].columns)]
    claims = evaluate(D, P, CFD)
    cal_tbl = calibration(D, P)
    v3 = D[D.schema >= 3]
    card = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "window": {"from": D.session.min().date().isoformat(), "to": D.session.max().date().isoformat()},
            "v3_from": (v3.session.min().date().isoformat() if len(v3) else None),
            "n_reports": int(len(D)), "n_tickers": int(D.ticker.nunique()), "horizon_days": H, "min_days": MIN_DAYS, "claims": claims,
            "calibration": cal_tbl}
    for c in claims:
        print(f"{c['label']:14s} [{c['basis']}] {c['text']}  | all: {c['all']['status']} {c['all']['effect']} t={c['all']['t']} · v3: {c['v3']['status']} n={c['v3']['n']}")
    if a.print:
        return 0
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(card, ensure_ascii=False, indent=1), encoding="utf-8")
    OUT_HTML.write_text(render_page(card), encoding="utf-8")
    print(f"scorecard: {OUT_JSON.relative_to(ROOT)} · {OUT_HTML.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
