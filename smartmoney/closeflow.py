"""매집 추적 — 마감 30분 흐름과 가격의 괴리 + 다크풀(ATS) 비중 변화.

배경: research/divergence_2026_12 검증에서 (1) 마감 30분(15:30~16:00) 수익률의 60일 누적에서 변동성과 60일 수익률로
설명되는 부분을 뺀 값이 이후 20~60일 수익과 양(+)의 관계를 보였고(후보 신호, 실전 검증 중), (2) 장외 거래 중 ATS(다크풀)
비중이 늘어난 종목은 같은 분기 13F 기관 보유가 늘었다(사후 확인용, 약 3주 지연).

이 모듈은 그 두 값을 매 세션 계산해 state/closeflow/{세션}.json 에 남긴다. 시나리오 확률에는 넣지 않는다
(CLAUDE.md 15장: 신뢰도 점검에서 확인된 뒤에만 승격).

  panel(session)        → 전 종목 계산 (데일리 워크플로가 분석 전에 한 번 실행: tools/closeflow.py)
  for_ticker(sym, date) → 리포트에 싣는 한 종목 요약
"""
from __future__ import annotations

import json
import math
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "closeflow"
WINDOW = 60            # 누적 기간(거래일)
MIN_OBS = 48           # 그중 최소 관측 일수
ATS_URL = "https://api.finra.org/data/group/otcMarket/name/weeklySummary"
METHOD = "v3"
TURN_HOLD = 20         # 반전 확인 후 매집 구간으로 유지하는 거래일 수
STANCE_KO = {"ACCUMULATE": "매집 구간", "REDUCE": "덜어내기 구간", "WAIT": "대기"}
STD_WINDOW = 120       # 마감 30분 수익률을 표준화하는 기간 (주의 종목 판정용)

FLAG_KO = {"CAUTION": "주의", "TURN": "반전 확인 후보"}

STAGE_KO = {"ACC_CONFIRMED": "매집 확인", "ACC_SUSPECT": "매집 의심", "DIST_CONFIRMED": "분산 확인",
            "DIST_SUSPECT": "분산 의심", "NEUTRAL": "중립"}


def _log(msg: str) -> None:
    print(f"[sma] closeflow: {msg}", flush=True)


# ─── 대상 종목 ───────────────────────────────────────────────────────────────
def universe() -> Dict[str, Dict[str, Any]]:
    """히트맵 유니버스(종목 + 섹터 ETF) + 관심종목(tickers.txt). 횡단면 회귀는 ETF 를 뺀 종목으로만 한다."""
    out: Dict[str, Dict[str, Any]] = {}
    try:
        u = json.loads((ROOT / "config" / "sector_universe.json").read_text(encoding="utf-8"))
        for t in u.get("themes") or []:
            for s in t.get("tickers") or []:
                out[s] = {"grp": "theme", "theme_id": t.get("id")}
        for e in u.get("sector_etfs") or []:
            out[e["symbol"]] = {"grp": "etf", "theme_id": None}
    except (OSError, ValueError, KeyError):
        pass
    try:
        for line in (ROOT / "tickers.txt").read_text(encoding="utf-8").splitlines():
            s = line.split("#")[0].strip().upper()
            if s and not s.startswith("^") and s not in out:
                out[s] = {"grp": "watch", "theme_id": None}
    except OSError:
        pass
    return out


# ─── 시간봉 → 종목별 일별 값 ─────────────────────────────────────────────────
def _hourly(symbols: List[str]):
    import pandas as pd
    import yfinance as yf
    parts = []
    for i in range(0, len(symbols), 20):
        ch = symbols[i:i + 20]
        df = None
        for attempt in range(3):
            try:
                df = yf.download(ch, period="1y", interval="60m", auto_adjust=False, group_by="ticker",
                                 progress=False, threads=False, prepost=False)
                break
            except Exception as e:  # noqa: BLE001
                _log(f"hourly chunk {i} attempt {attempt + 1}: {type(e).__name__}")
                time.sleep(3 * (attempt + 1))
        if df is None or df.empty:
            continue
        for s in ch:
            try:
                x = (df[s] if len(ch) > 1 else df).dropna(subset=["Close"]).copy()
            except KeyError:
                continue
            if x.empty:
                continue
            x["symbol"] = s
            parts.append(x.reset_index().rename(columns={"Datetime": "ts", "index": "ts"}))
    if not parts:
        return pd.DataFrame()
    h = pd.concat(parts, ignore_index=True)
    ts = pd.to_datetime(h["ts"], utc=True).dt.tz_convert("America/New_York")
    h["d"] = ts.dt.normalize().dt.tz_localize(None)
    h["hm"] = ts.dt.strftime("%H:%M")
    return h


def _xs_resid(y, x):
    """횡단면 단순회귀 잔차 (절편 포함). 반환: (잔차, 기울기, y평균, x평균)."""
    ym, xm = y.mean(), x.mean()
    yc, xc = y - ym, x - xm
    den = float((xc ** 2).sum())
    beta = float((yc * xc).sum() / den) if den > 0 else 0.0
    return yc - beta * xc, beta, float(ym), float(xm)


def compute(session: date, uni: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    """세션 기준 종목별 {lh60, ret60, vol60, z, pct, quad}. 자료가 모자란 종목은 빠진다."""
    import numpy as np
    import pandas as pd
    uni = uni or universe()
    h = _hourly(sorted(uni))
    if h.empty:
        return {}
    h = h[h["d"] <= pd.Timestamp(session)]
    last = h[h["hm"] == "15:30"].assign(lh=lambda x: x["Close"] / x["Open"] - 1)      # 단축 거래일은 15:30 봉이 없어 빠진다
    lh = last.pivot_table(index="d", columns="symbol", values="lh", aggfunc="last").sort_index()
    close = h.sort_values("ts").groupby(["d", "symbol"])["Close"].last().unstack().sort_index()
    if pd.Timestamp(session) not in close.index:
        _log(f"세션 {session} 시간봉 없음 (최신 {close.index.max().date() if len(close) else '—'})")
        return {}
    r1 = close.pct_change()
    lh60 = lh.rolling(WINDOW, min_periods=MIN_OBS).sum().reindex(close.index).ffill(limit=1)
    ret60 = close / close.shift(WINDOW) - 1
    vol60 = r1.rolling(WINDOW, min_periods=MIN_OBS).std()
    d = pd.Timestamp(session)
    # 주의 종목 판정용: 마감 30분 수익률을 그 종목의 120일 표준편차로 나눈 뒤 60일 누적 (research/divergence_2026_12/bt5.py 의 s60z)
    lhz = (lh / lh.rolling(STD_WINDOW, min_periods=60).std()).rolling(WINDOW, min_periods=MIN_OBS).sum().reindex(close.index).ffill(limit=1)
    # 반전 확인 트리거: 최근 20일 안에 60일 고점 대비 −20% 이하였고, 오늘 종가가 직전 20일 최고 종가를 넘음 (최근 10일 내 첫 돌파)
    dd = close / close.rolling(60, min_periods=30).max() - 1
    was_down = (dd <= -0.20).rolling(20, min_periods=1).max().fillna(0).astype(bool)
    brk = close > close.shift(1).rolling(20, min_periods=20).max()
    first = brk & ~(brk.shift(1).rolling(10, min_periods=1).max().fillna(0).astype(bool))
    trig = (was_down & first).loc[d]
    row = pd.DataFrame({"lh60": lh60.loc[d], "ret60": ret60.loc[d], "vol60": vol60.loc[d]}).dropna()
    stocks = row[[uni.get(s, {}).get("grp") != "etf" for s in row.index]]
    if len(stocks) < 30:
        _log(f"횡단면 종목 수 부족 ({len(stocks)})")
        return {}
    # 2단계 잔차: 마감 누적에서 변동성 효과를 빼고, 60일 수익률(역시 변동성 효과를 뺀 것)로 설명되는 부분을 다시 뺀다
    a, b_lv, m_l, m_v = _xs_resid(stocks["lh60"], stocks["vol60"])
    b, b_rv, m_r, _ = _xs_resid(stocks["ret60"], stocks["vol60"])
    sig, b_ab, m_a, m_b = _xs_resid(a, b)
    sd = float(sig.std()) or 1.0

    def signal(r) -> float:
        a_i = (r["lh60"] - m_l) - b_lv * (r["vol60"] - m_v)
        b_i = (r["ret60"] - m_r) - b_rv * (r["vol60"] - m_v)
        return ((a_i - m_a) - b_ab * (b_i - m_b)) / sd

    z_all = row.apply(signal, axis=1)
    z_st = z_all[stocks.index]
    ret_rank = stocks["ret60"].rank(pct=True)
    lhz_d = lhz.loc[d].reindex(stocks.index).dropna()
    lhz_rank = lhz_d.rank(pct=True)
    out: Dict[str, Dict[str, Any]] = {}
    for s in row.index:
        z = float(z_all[s])
        pct = float((z_st < z).mean() * 100)
        strong_px = bool(ret_rank[s] >= 0.5) if s in ret_rank else bool(row.loc[s, "ret60"] >= float(stocks["ret60"].median()))
        quad = ("가격 강세" if strong_px else "가격 약세") + " · " + ("마감 강세" if pct >= 50 else "마감 약세")
        out[s] = {"lh60": round(float(row.loc[s, "lh60"]) * 100, 2), "ret60": round(float(row.loc[s, "ret60"]) * 100, 2),
                  "vol60": round(float(row.loc[s, "vol60"]) * 100, 2), "z": round(z, 3), "pct": round(pct, 1), "quad": quad}
        # 추적 지표 2종 (정의는 과거 검증에 쓴 것 그대로 — CLAUDE.md 15.1)
        #   주의: 60일 수익률이 하위 절반이고 표준화한 마감 흐름이 하위 20%
        #   반전 확인 후보: 낙폭 −20% 이후 20일 신고가 첫 돌파 + 마감 흐름(잔차) 상위 20%
        flag = None
        if s in lhz_rank.index and s in ret_rank.index:
            out[s]["close_std_pct"] = round(float(lhz_rank[s]) * 100, 1)
            if ret_rank[s] < 0.5 and lhz_rank[s] <= 0.2:
                flag = "CAUTION"
        if bool(trig.get(s, False)):
            out[s]["breakout"] = True
            if pct >= 80 and uni.get(s, {}).get("grp") != "etf":
                flag = "TURN"
        if s in dd.columns and dd[s].loc[d] == dd[s].loc[d]:
            out[s]["dd60"] = round(float(dd[s].loc[d]) * 100, 1)
        if flag:
            out[s]["flag"] = flag
            out[s]["flag_ko"] = FLAG_KO[flag]
    try:
        for sym, sv in _stance_panel(close, lh, [x for x in stocks.index if x in close.columns], session).items():
            if sym in out:
                out[sym].update(sv)
    except Exception as e:  # noqa: BLE001 — 분류 실패가 나머지 지표를 막지 않게
        _log(f"stance 계산 실패 ({type(e).__name__}: {str(e)[:100]})")
    return {k: v for k, v in out.items() if all(isinstance(x, (str, bool)) or math.isfinite(x) for x in v.values())}


def _stance_panel(close, lh, stocks: List[str], session):
    """행동 분류(매집 구간 / 덜어내기 구간 / 대기) — 가격과 마감 흐름의 조합. 정의는 research/divergence_2026_12/stance.py 와 같다.

      진입  매집 구간: 60일 수익률이 종목 중 상위 절반 AND 표준화 마감 흐름 상위 20% · 또는 반전 확인(TURN) 후 20거래일
            덜어내기 구간: 60일 수익률 하위 절반 AND 표준화 마감 흐름 하위 20%
      유지  매집: 마감 흐름 상위 40% 이상이고 수익률 순위 40% 초과 · 덜어내기: 마감 흐름 하위 40% 이하이고 수익률 순위 60% 미만
      그 외 대기.
    과거 자료(98종목, 2024-06 ~ 2026-12)에서 20거래일 뒤 다른 종목 대비 매집 구간 +2.0%p (t 2.4), 덜어내기 구간 −1.9%p (t −2.3),
    지속 기간 중앙값 20일 / 13일. 날마다 그날까지의 자료만으로 처음부터 다시 계산하므로 이전 파일에 의존하지 않는다.
    """
    import numpy as np
    import pandas as pd
    c, l = close[stocks], lh.reindex(close.index)[stocks]
    r1 = c.pct_change()
    rr = (c / c.shift(WINDOW) - 1).rank(axis=1, pct=True)
    ps = (l / l.rolling(STD_WINDOW, min_periods=60).std()).rolling(WINDOW, min_periods=MIN_OBS).sum().ffill(limit=1).rank(axis=1, pct=True)
    # 반전 확인: 낙폭 −20% 이후 20일 신고가 첫 돌파 + 마감 흐름 잔차 상위 20%
    s, v, r = l.rolling(WINDOW, min_periods=MIN_OBS).sum().ffill(limit=1), r1.rolling(WINDOW, min_periods=MIN_OBS).std(), c / c.shift(WINDOW) - 1

    def xs(y, x):
        yc, xc = y.sub(y.mean(1), axis=0), x.sub(x.mean(1), axis=0)
        m = yc.notna() & xc.notna()
        yc, xc = yc.where(m), xc.where(m)
        return yc.sub(xc.mul((yc * xc).sum(1) / (xc ** 2).sum(1), axis=0))
    p60 = xs(xs(s, v), xs(r, v)).rank(axis=1, pct=True)
    dd = c / c.rolling(60, min_periods=30).max() - 1
    was_down = (dd <= -0.20).rolling(20, min_periods=1).max().fillna(0).astype(bool)
    brk = c > c.shift(1).rolling(20, min_periods=20).max()
    first = brk & ~(brk.shift(1).rolling(10, min_periods=1).max().fillna(0).astype(bool))
    turn = (was_down & first & (p60 >= 0.8)).fillna(False)
    out: Dict[str, Dict[str, Any]] = {}
    d = pd.Timestamp(session)
    idx = list(c.index[c.index <= d])
    for sym in stocks:
        cur, days, age, why = 0, 0, None, ""
        a_, b_, t_ = rr[sym], ps[sym], turn[sym]
        for day in idx:
            a, b = a_.loc[day], b_.loc[day]
            if bool(t_.loc[day]):
                age = 0
            elif age is not None:
                age = age + 1 if age + 1 < TURN_HOLD else None
            if a != a or b != b:
                nxt, w = 0, ""
            elif age is not None:
                nxt, w = 1, (f"반전 확인 당일" if age == 0 else f"반전 확인 후 {age}거래일째")
            elif a > 0.5 and b >= 0.8:
                nxt, w = 1, "가격 강세 + 마감 흐름 상위 20%"
            elif a < 0.5 and b <= 0.2:
                nxt, w = -1, "가격 약세 + 마감 흐름 하위 20%"
            elif cur == 1 and b >= 0.6 and a > 0.4:
                nxt, w = 1, "유지 중 (가격 강세 · 마감 흐름 상위 40%)"
            elif cur == -1 and b <= 0.4 and a < 0.6:
                nxt, w = -1, "유지 중 (가격 약세 · 마감 흐름 하위 40%)"
            else:
                nxt, w = 0, ""
            days = days + 1 if nxt == cur else 1
            cur, why = nxt, w
        a, b = a_.loc[d] if d in a_.index else float("nan"), b_.loc[d] if d in b_.index else float("nan")
        if a != a or b != b:
            continue
        code = {1: "ACCUMULATE", -1: "REDUCE", 0: "WAIT"}[cur]
        if cur == 0:
            why = ("가격 강세 · 마감 흐름 약함" if a > 0.5 and b < 0.5 else
                   "가격 강세 · 마감 흐름 중간" if a > 0.5 else
                   "가격 약세 · 마감 흐름은 약하지 않음" if b > 0.5 else
                   "가격 약세 · 마감 흐름 중간")
            days = min(days, 250)
        out[sym] = {"stance": code, "stance_ko": STANCE_KO[code], "stance_days": int(days), "stance_why": why,
                    "ret_pct": round(float(a) * 100, 1), "close_std_pct": round(float(b) * 100, 1)}
    return out


# ─── FINRA ATS 주간 ──────────────────────────────────────────────────────────
def _ats_fetch(symbol: str, start: str) -> Dict[str, Dict[str, float]]:
    import requests
    weeks: Dict[str, Dict[str, float]] = {}
    for typ in ("ATS_W_SMBL", "OTC_W_SMBL"):
        body = {"limit": 200, "compareFilters": [
            {"compareType": "EQUAL", "fieldName": "issueSymbolIdentifier", "fieldValue": symbol},
            {"compareType": "EQUAL", "fieldName": "summaryTypeCode", "fieldValue": typ}],
            "dateRangeFilters": [{"fieldName": "weekStartDate", "startDate": start, "endDate": date.today().isoformat()}]}
        rows = None
        for attempt in range(3):
            try:
                r = requests.post(ATS_URL, json=body, headers={"Accept": "application/json"}, timeout=30)
                if r.status_code == 200:
                    rows = r.json()
                    break
                if r.status_code == 204:
                    rows = []
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2 * (attempt + 1))
        if rows is None:
            raise RuntimeError(f"ATS {symbol} {typ}")
        for x in rows:
            w = weeks.setdefault(x["weekStartDate"], {})
            w[typ] = w.get(typ, 0.0) + float(x.get("totalWeeklyShareQuantity") or 0)
    return weeks


def ats_panel(symbols: List[str], max_age_days: float = 3.0) -> Dict[str, Dict[str, Any]]:
    """종목별 {share, chg, week}. share = 최근 4주 ATS/(ATS+비ATS 장외), chg = 그 전 13주 평균 대비 변화(%p).
    주간 자료라 state/closeflow/ats.json 에 두고 3일에 한 번만 다시 받는다."""
    f = STATE / "ats.json"
    try:
        cache = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    fresh = cache.get("fetched_at") and (time.time() - float(cache.get("fetched_ts") or 0)) < max_age_days * 86400
    data: Dict[str, Dict[str, Any]] = cache.get("symbols") or {}
    todo = [s for s in symbols if s not in data] if fresh else list(symbols)
    if todo:
        start = (date.today().toordinal() - 7 * 26)
        start_s = date.fromordinal(start).isoformat()
        fails = 0
        for s in todo:
            try:
                weeks = _ats_fetch(s, start_s)
            except RuntimeError:
                fails += 1
                if fails > 15:
                    _log("ATS 조회 실패가 많아 중단 — 직전 값 유지")
                    break
                continue
            ws = sorted(w for w, v in weeks.items() if (v.get("ATS_W_SMBL", 0) + v.get("OTC_W_SMBL", 0)) > 0)
            share = [weeks[w].get("ATS_W_SMBL", 0) / (weeks[w].get("ATS_W_SMBL", 0) + weeks[w].get("OTC_W_SMBL", 0)) for w in ws]
            if len(ws) >= 10:
                recent, prior = share[-4:], share[-17:-4]
                data[s] = {"share": round(sum(recent) / len(recent) * 100, 2),
                           "chg": round((sum(recent) / len(recent) - sum(prior) / len(prior)) * 100, 2), "week": ws[-1]}
            time.sleep(0.12)
        STATE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "fetched_ts": time.time(),
                                 "symbols": data}, ensure_ascii=False, indent=0), encoding="utf-8")
        _log(f"ATS 갱신 {len(todo) - fails}/{len(todo)} 종목")
    return {s: data[s] for s in symbols if s in data}


# ─── 합치기 ──────────────────────────────────────────────────────────────────
def _stage(pct: float, ats_pct: Optional[float]) -> str:
    if pct >= 80:
        return "ACC_CONFIRMED" if (ats_pct is not None and ats_pct >= 67) else "ACC_SUSPECT"
    if pct <= 20:
        return "DIST_CONFIRMED" if (ats_pct is not None and ats_pct <= 33) else "DIST_SUSPECT"
    return "NEUTRAL"


def panel(session: date, with_ats: bool = True) -> Dict[str, Any]:
    uni = universe()
    sig = compute(session, uni)
    if not sig:
        return {}
    ats = {}
    if with_ats:
        try:
            ats = ats_panel(sorted(sig))
        except Exception as e:  # noqa: BLE001
            _log(f"ATS 실패 ({type(e).__name__}) — 마감 흐름만 기록")
    stock_chg = sorted(v["chg"] for s, v in ats.items() if uni.get(s, {}).get("grp") != "etf")
    for s, v in sig.items():
        a = ats.get(s)
        ats_pct = None
        if a and stock_chg:
            ats_pct = round(sum(1 for x in stock_chg if x < a["chg"]) / len(stock_chg) * 100, 1)
            v.update(ats_share=a["share"], ats_chg=a["chg"], ats_pct=ats_pct, ats_week=a["week"])
        v["stage"] = _stage(v["pct"], ats_pct)
        v["stage_ko"] = STAGE_KO[v["stage"]]
        v["grp"] = uni.get(s, {}).get("grp")
    return {"session": session.isoformat(), "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "method": METHOD, "window": WINDOW, "n": len(sig), "symbols": sig}


def write(session: date, p: Dict[str, Any]) -> Path:
    STATE.mkdir(parents=True, exist_ok=True)
    f = STATE / f"{session.isoformat()}.json"
    f.write_text(json.dumps(p, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return f


def load(session: str) -> Optional[Dict[str, Any]]:
    try:
        return json.loads((STATE / f"{session}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def for_ticker(symbol: str, session: str) -> Optional[Dict[str, Any]]:
    """리포트에 싣는 요약. 그 세션 파일이 없거나 종목이 없으면 None."""
    p = load(session)
    v = ((p or {}).get("symbols") or {}).get(symbol.upper())
    if not v:
        return None
    return {**v, "session": p.get("session"), "window": p.get("window"), "universe_n": p.get("n")}
