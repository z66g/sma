#!/usr/bin/env python3
"""섹터/테마 자금 흐름 파이프라인 — heatmap(moneyflow_party Supabase) 의 flow_daily 를 채운다.

  python3 tools/sector_flow.py                    # 최근 세션 (계산 45거래일 · 업로드 최근 5일)
  python3 tools/sector_flow.py --backfill 500     # 2년 백필 (최초 1회)
  python3 tools/sector_flow.py --dry-run          # 업로드 없이 요약만

유니버스: heatmap 의 tickers.ts (24 테마 · 98 종목) + 11개 섹터 ETF.
  - SECTOR_UNIVERSE_URL(heatmap /api/universe) → 실패 시 config/sector_universe.json
  - ETF 행은 grp='etf' 로만 저장 — 테마/팀 합계에는 절대 들어가지 않는다 (시총이 커서 전체 색을 지배하는 것을 방지).

종목·일별 지표 (v3 방법론, 원천 데이터만):
  가격·거래량        Yahoo 일봉 (yfinance 일괄)
  clv_flow_usd       CLV × 거래량 × 종가  (부호 있는 달러 흐름 추정)
  off_vol / dp_pct   FINRA RegSHO CNMS (상장) · ORF (OTC ADR) — dp_pct = 장외 ÷ 통합 거래량 (OTC 전용 종목은 null)
  short_pct          장외 공매도 ÷ 장외 거래량
  ctb_fee/avail      IBKR 대차 (당일 스냅숏만 — 과거 이력 없음)
  파생: adv20_usd · dp_ratio20 · short_z20 · flow5_adv · smart_score(-1..1)

smart_score = 0.6·tanh(flow5_adv) + 0.2·(다크풀 평소 초과분 × 흐름 부호) − 0.2·clip(short_z20/2)
  (Phase 2 에서 체결 단위 기관 흐름·옵션 자금이 들어오면 가중치를 재조정한다)

업로드: Supabase REST upsert (on_conflict=trade_date,symbol). 키는 env SUPABASE_SECRET_KEY (새 sb_secret_ 키).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import requests  # noqa: E402

from smartmoney import calendar as cal  # noqa: E402
from smartmoney import sources as S  # noqa: E402
from smartmoney.net import cached_text, log  # noqa: E402

SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://kvanenrmzupllpnrlknx.supabase.co").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_SECRET_KEY", "").strip()
UNIVERSE_URL = os.environ.get("SECTOR_UNIVERSE_URL", "https://heatmap.zbbg.kr/api/universe")
CALC_DAYS = 45          # 일일 모드: 파생 지표(20일 기준선)를 위해 계산하는 거래일 수
UPLOAD_DAYS = 5         # 일일 모드: 업로드하는 최근 거래일 수 (FINRA 늦게 게시분 보정)


# ─── 유니버스 ────────────────────────────────────────────────────────────────
def load_universe() -> Dict[str, Any]:
    local = json.loads((ROOT / "config" / "sector_universe.json").read_text(encoding="utf-8"))
    try:
        r = requests.get(UNIVERSE_URL, timeout=15)
        if r.status_code == 200:
            u = r.json()
            if u.get("themes"):
                u.setdefault("sector_etfs", local["sector_etfs"])
                log(f"universe: {UNIVERSE_URL} ({sum(len(t['tickers']) for t in u['themes'])} tickers)")
                return u
    except Exception as e:  # noqa: BLE001
        log(f"universe: remote failed ({type(e).__name__}) → local copy")
    return local


# ─── 원천 데이터 ─────────────────────────────────────────────────────────────
def finra_day(d: date, kind: str) -> Dict[str, tuple]:
    """kind: CNMS(상장 종목) | FORF(OTC). {SYM: (short, exempt, total)}"""
    if kind == "CNMS":
        return S.finra_regsho(d) or {}
    url = f"https://cdn.finra.org/equity/regsho/daily/FORFshvol{d.strftime('%Y%m%d')}.txt"
    try:
        txt = cached_text(url, max_age_s=72 * 3600)
    except Exception:  # noqa: BLE001
        txt = None
    out: Dict[str, tuple] = {}
    for line in (txt or "").splitlines()[1:]:
        p = line.split("|")
        if len(p) >= 5:
            try:
                out[p[1].strip().upper()] = (float(p[2] or 0), float(p[3] or 0), float(p[4] or 0))
            except ValueError:
                pass
    return out


def ohlcv_all(symbols: List[str], period: str) -> Dict[str, Dict[str, Dict[str, float]]]:
    import yfinance as yf
    out: Dict[str, Dict[str, Dict[str, float]]] = {}
    for i in range(0, len(symbols), 40):
        chunk = symbols[i:i + 40]
        # threads=True 는 yfinance 시간대 캐시(sqlite)가 'database is locked' 로 종목을 통째로 빠뜨린다
        df = yf.download(chunk, period=period, interval="1d", auto_adjust=False, group_by="ticker",
                         progress=False, threads=False)
        for s in chunk:
            try:
                sub = df[s] if len(chunk) > 1 else df
            except KeyError:
                continue
            rows = {}
            for ts, r in sub.iterrows():
                c, v = r.get("Close"), r.get("Volume")
                if c is None or (isinstance(c, float) and math.isnan(c)):
                    continue
                rows[ts.date().isoformat()] = {"open": float(r["Open"]), "high": float(r["High"]), "low": float(r["Low"]),
                                               "close": float(c), "volume": float(v or 0)}
            out[s] = rows
    return out


def fill_missing(bars: Dict[str, Dict[str, Dict[str, float]]], symbols: List[str], days: List[date]) -> int:
    """Yahoo 일봉이 아직 없거나 종가 NaN 으로만 게시된 거래일을 Alpaca SIP → Polygon 일봉으로 채운다.

    장 마감 몇 시간 뒤에도 Yahoo 가 상장 종목의 당일 봉을 비워 두는 경우가 있다 (2026-11-30·12-01 세션: 109종목 중
    68·4종목만 계산됨). 데일리 분석의 세션 봉 폴백과 같은 소스·순서를 쓴다.
    """
    from smartmoney import flow as F
    filled, tried = 0, 0
    for s in symbols:
        have = bars.setdefault(s, {})
        for d in days:
            ds = d.isoformat()
            if ds in have:
                continue
            tried += 1
            b = None
            try:
                b = F.daily_bar(s, d)
            except Exception as e:  # noqa: BLE001
                log(f"{s} {ds}: alpaca daily bar failed ({type(e).__name__})")
            if not b:
                b, _src = S.fetch_session_bar(s, d)
            if b and b.get("close"):
                have[ds] = {k: float(b[k]) for k in ("open", "high", "low", "close", "volume")}
                filled += 1
    if tried:
        log(f"fill-missing: {filled}/{tried} 빈 일봉을 Alpaca/Polygon 으로 채움")
    return filled


def wait_ready(symbols: List[str], session: date, rounds: int, wait_min: float) -> bool:
    """세션 데이터가 다 들어올 때까지 기다린다 (일일 자동 실행 전용).

    준비 = FINRA 상장 종목 파일(CNMS)이 게시됨 + 세션 일봉이 98% 이상 종목에 있음 (Yahoo 빈 칸은 Alpaca/Polygon 으로 채운 뒤).
    준비가 안 됐으면 wait_min 분 쉬고 다시 확인, rounds 번까지. 끝내 안 되면 있는 데이터로 진행한다
    (텔레그램 쪽이 점수 커버리지가 낮은 이미지를 보내지 않는다).
    """
    from smartmoney import net as N
    ds = session.isoformat()
    url = f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{session.strftime('%Y%m%d')}.txt"
    for i in range(rounds + 1):
        S._REGSHO_MEMO.pop(ds, None)
        try:
            N._cache_path(url, ".txt").with_suffix(".404").unlink(missing_ok=True)   # 미게시 캐시(30분) 무시
        except Exception:  # noqa: BLE001
            pass
        cn = S.finra_regsho(session) or {}
        bars = ohlcv_all(symbols, "5d")
        fill_missing(bars, symbols, [session])
        have = sum(1 for s in symbols if ds in (bars.get(s) or {}))
        ready = len(cn) > 0 and have >= 0.98 * len(symbols)
        log(f"ready-check {i + 1}/{rounds + 1}: finra cnms {len(cn)} · 일봉 {have}/{len(symbols)} → {'준비됨' if ready else '대기'}")
        if ready:
            return True
        if i < rounds:
            time.sleep(wait_min * 60)
    print(f"::warning::세션 {ds} 데이터가 {rounds}회 대기 후에도 다 들어오지 않음 — 있는 데이터로 진행")
    return False


def meta_for(symbols: List[str], have: set) -> List[Dict[str, Any]]:
    import yfinance as yf
    rows = []
    for s in symbols:
        if s in have:
            continue
        try:
            inf = yf.Ticker(s).info or {}
            rows.append({"symbol": s, "name": inf.get("shortName") or inf.get("longName"),
                         "sector": inf.get("sector"), "industry": inf.get("industry")})
        except Exception as e:  # noqa: BLE001
            log(f"meta {s}: {type(e).__name__}")
            rows.append({"symbol": s, "name": None, "sector": None, "industry": None})
        time.sleep(0.2)
    return rows


# ─── 지표 ────────────────────────────────────────────────────────────────────
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return float(np.mean(xs)) if xs else None


def compute(symbol: str, bars: Dict[str, Dict[str, float]], days: List[date], finra: Dict[str, Dict[str, tuple]],
            otc: bool) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    hist: List[Dict[str, Any]] = []
    for d in days:
        ds = d.isoformat()
        b = bars.get(ds)
        if not b:
            continue
        fr = finra.get(ds, {}).get(symbol)
        rng = b["high"] - b["low"]
        clv = ((b["close"] - b["low"]) - (b["high"] - b["close"])) / rng if rng > 0 else 0.0
        dv = b["close"] * b["volume"]
        off = fr[2] if fr else None
        row = {"trade_date": ds, "symbol": symbol, "close": b["close"], "volume": b["volume"], "dollar_volume": dv,
               "clv_flow_usd": clv * dv, "off_vol": off,
               "dp_pct": (off / b["volume"] * 100 if (off and b["volume"] and not otc) else None),
               "short_vol": fr[0] if fr else None,
               "short_pct": (fr[0] / off * 100 if (fr and off) else None)}
        prev = hist[-20:]
        row["adv20_usd"] = _mean([h["dollar_volume"] for h in prev]) if len(prev) >= 10 else None
        dpm = _mean([h["dp_pct"] for h in prev])
        row["dp_ratio20"] = (row["dp_pct"] / dpm) if (row["dp_pct"] is not None and dpm) else None
        sps = [h["short_pct"] for h in prev if h["short_pct"] is not None]
        if row["short_pct"] is not None and len(sps) >= 10 and np.std(sps) > 0:
            row["short_z20"] = (row["short_pct"] - float(np.mean(sps))) / float(np.std(sps))
        else:
            row["short_z20"] = None
        last5 = (hist[-4:] + [row])
        if row["adv20_usd"]:
            row["flow5_adv"] = sum(h["clv_flow_usd"] for h in last5) / row["adv20_usd"]
        else:
            row["flow5_adv"] = None
        row["smart_score"] = score(row)
        hist.append(row)
        out.append(row)
    return out


def score(r: Dict[str, Any]) -> Optional[float]:
    if r.get("flow5_adv") is None:
        return None
    f = math.tanh(r["flow5_adv"])
    d = 0.0
    if r.get("dp_ratio20") is not None:
        d = min(1.0, max(0.0, (r["dp_ratio20"] - 1) / 0.3)) * (1 if f > 0 else -1 if f < 0 else 0)
    s = -max(-1.0, min(1.0, (r.get("short_z20") or 0) / 2))
    return round(max(-1.0, min(1.0, 0.6 * f + 0.2 * d + 0.2 * s)), 4)


# ─── Supabase ────────────────────────────────────────────────────────────────
def _headers(bearer: bool) -> Dict[str, str]:
    h = {"apikey": SUPABASE_KEY, "Content-Type": "application/json",
         "Prefer": "resolution=merge-duplicates,return=minimal"}
    if bearer:
        h["Authorization"] = f"Bearer {SUPABASE_KEY}"
    return h


_BEARER: Optional[bool] = None


def upsert(table: str, rows: List[Dict[str, Any]], conflict: str) -> None:
    global _BEARER
    url = f"{SUPABASE_URL}/rest/v1/{table}?on_conflict={conflict}"
    for i in range(0, len(rows), 1000):
        chunk = rows[i:i + 1000]
        body = json.dumps(chunk, default=lambda o: None, allow_nan=False)
        for attempt in range(4):
            modes = [_BEARER] if _BEARER is not None else [False, True]
            ok = False
            for mode in modes:
                r = requests.post(url, data=body, headers=_headers(mode), timeout=60)
                if r.status_code in (200, 201, 204):
                    _BEARER, ok = mode, True
                    break
                if r.status_code in (401, 403) and len(modes) > 1:
                    continue
                last = f"HTTP {r.status_code}: {r.text[:200]}"
            if ok:
                break
            if attempt == 3:
                raise RuntimeError(f"supabase upsert {table} failed: {last}")
            time.sleep(2 * (attempt + 1))
        log(f"supabase: {table} +{len(chunk)} rows")


def existing_meta() -> Dict[str, Optional[str]]:
    """ticker_meta 의 symbol → sector (sector 가 채워진 종목만)."""
    try:
        r = requests.get(f"{SUPABASE_URL}/rest/v1/ticker_meta?select=symbol,sector",
                         headers=_headers(bool(_BEARER)), timeout=30)
        if r.status_code == 401:
            r = requests.get(f"{SUPABASE_URL}/rest/v1/ticker_meta?select=symbol,sector",
                             headers=_headers(True), timeout=30)
        if r.status_code == 200:
            return {x["symbol"]: x["sector"] for x in r.json() if x.get("sector")}
    except Exception:  # noqa: BLE001
        pass
    return {}


def _clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


# ─── main ────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--backfill", type=int, default=0, help="업로드할 과거 거래일 수 (0 = 일일 모드)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wait-rounds", type=int, default=0, help="세션 데이터가 다 들어올 때까지 다시 확인할 횟수 (일일 자동 실행)")
    ap.add_argument("--wait-min", type=float, default=20, help="재확인 간격(분)")
    a = ap.parse_args()
    session = cal.parse_date(a.date) if a.date else cal.last_completed_session()
    upload_n = a.backfill or UPLOAD_DAYS
    calc_n = upload_n + 30
    days = [session]
    while len(days) < calc_n:
        days.insert(0, cal.prev_trading_day(days[0]))
    up_from = days[-upload_n].isoformat()

    u = load_universe()
    theme_of: Dict[str, Dict[str, Any]] = {}
    for t in u["themes"]:
        for s in t["tickers"]:
            theme_of[s] = {"grp": "theme", "theme_id": t["id"], "team": t["team"]}
    for e in u["sector_etfs"]:
        theme_of[e["symbol"]] = {"grp": "etf", "theme_id": None, "team": None, "sector": e["sector"]}
    symbols = sorted(theme_of)
    log(f"sector-flow: session {session} · {len(symbols)} symbols · calc {calc_n}d · upload from {up_from}")

    if a.wait_rounds > 0 and not a.backfill:
        wait_ready(symbols, session, a.wait_rounds, a.wait_min)

    period = "3y" if calc_n > 400 else "1y" if calc_n > 150 else "6mo"
    bars = ohlcv_all(symbols, period)
    fill_missing(bars, symbols, days[-min(upload_n, UPLOAD_DAYS):])
    finra: Dict[str, Dict[str, tuple]] = {}
    listed: set = set()
    for i, d in enumerate(days):
        cn = finra_day(d, "CNMS")
        orf = finra_day(d, "FORF")
        finra[d.isoformat()] = {**orf, **cn}
        if i >= len(days) - 10:
            listed |= set(cn)
        if i % 50 == 0:
            log(f"finra {d}: cnms {len(cn)} · orf {len(orf)}")
    otc = {s for s in symbols if s not in listed}          # 상장(CNMS) 파일에 없는 OTC 전용 종목 → 다크풀 비중 없음

    borrow = {}
    try:
        borrow = S._ibkr_usa_table()
    except Exception as e:  # noqa: BLE001
        log(f"ibkr borrow failed ({e}) — ctb 없이 진행")

    etf_sector = {e["symbol"]: e["sector"] for e in u["sector_etfs"]}
    sector_of = existing_meta() if SUPABASE_KEY else {}
    metas = meta_for(symbols, set(sector_of)) if not a.dry_run else []
    sector_of.update({m["symbol"]: m.get("sector") for m in metas if m.get("sector")})
    sector_of.update(etf_sector)

    rows: List[Dict[str, Any]] = []
    for s in symbols:
        rs = compute(s, bars.get(s) or {}, days, finra, s in otc)
        info = theme_of[s]
        for r in rs:
            if r["trade_date"] < up_from:
                continue
            r.update(grp=info["grp"], theme_id=info["theme_id"], team=info["team"],
                     sector=sector_of.get(s), method="v3")
            if r["trade_date"] == session.isoformat() and s in borrow:
                r["ctb_fee"] = borrow[s].get("fee")
                r["borrow_avail"] = borrow[s].get("available")
            rows.append({k: _clean(v) for k, v in r.items()})
    # 매집 추적(마감 30분 흐름 · ATS 비중) — 데일리 워크플로가 남긴 state/closeflow/{세션}.json 을 그대로 옮긴다 (여기서 계산하지 않음)
    from smartmoney import closeflow as CF
    acc_cache: Dict[str, Dict[str, Any]] = {}
    n_acc = 0
    for r in rows:
        ds = r["trade_date"]
        if ds not in acc_cache:
            acc_cache[ds] = ((CF.load(ds) or {}).get("symbols") or {})
        v = acc_cache[ds].get(r["symbol"])
        r.update(close_acc_z=(v or {}).get("z"), close_acc_pct=(v or {}).get("pct"), close_lh60=(v or {}).get("lh60"),
                 close_ret60=(v or {}).get("ret60"), ats_share=(v or {}).get("ats_share"), ats_chg=(v or {}).get("ats_chg"),
                 acc_stage=(v or {}).get("stage"), acc_flag=(v or {}).get("flag"),
                 acc_stance=(v or {}).get("stance"), acc_stance_days=(v or {}).get("stance_days"))
        n_acc += 1 if (v and ds == session.isoformat()) else 0
    log(f"sector-flow: 매집 추적 값이 있는 세션 종목 {n_acc}")

    keys = sorted({k for r in rows for k in r})      # PostgREST 일괄 upsert 는 모든 행의 키가 같아야 한다
    for r in rows:
        for k in keys:
            r.setdefault(k, None)

    n_days = len({r["trade_date"] for r in rows})
    cov = sum(1 for r in rows if r["trade_date"] == session.isoformat())
    log(f"sector-flow: {len(rows)} rows · {n_days} days · session coverage {cov}/{len(symbols)} · OTC {sorted(otc)}")
    if cov < 0.9 * len(symbols):
        print(f"::warning::세션 {session} 계산 종목 {cov}/{len(symbols)} — 일봉 원천이 아직 비어 있음 (heatmap 텔레그램은 점수 커버리지가 낮으면 스마트머니 이미지를 보내지 않는다)")
    if a.dry_run or not SUPABASE_KEY:
        if not SUPABASE_KEY and not a.dry_run:
            print("::warning::SUPABASE_SECRET_KEY 미설정 — 업로드 생략")
        sample = [r for r in rows if r["trade_date"] == session.isoformat()][:3]
        print(json.dumps(sample, ensure_ascii=False, indent=1, default=str))
        return 0
    if metas:
        upsert("ticker_meta", [{"symbol": m["symbol"], "name": m.get("name"),
                                "sector": etf_sector.get(m["symbol"]) or m.get("sector"), "industry": m.get("industry"),
                                "grp": theme_of[m["symbol"]]["grp"]} for m in metas], "symbol")
    upsert("flow_daily", rows, "trade_date,symbol")
    print(f"sector-flow: ok · {len(rows)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
