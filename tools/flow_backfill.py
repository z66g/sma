#!/usr/bin/env python3
"""체결 단위(Alpaca SIP) 과거 자료 백필 — 변곡점 연구용 (research/turning_points).

  python3 tools/flow_backfill.py --tickers ASTS,COIN --days 250 --out flow_hist [--end 2026-12-01] [--budget-min 320]

종목·거래일마다 전 체결을 받아 하루 한 줄(JSON)로 요약해 {out}/{TICKER}.jsonl 에 붙인다.
데일리 엔진의 집계(smartmoney.flow._Agg: 기관/프로/리테일 순체결, 다크풀, 블록)에 더해 연구용 값을 남긴다:
  hh   정규장 30분 구간 13개: 거래량 v · 기관 거래량 vi · 기관 순체결 si · 프로 sp · 리테일 sr · 장외 dv · 블록 수 nb · 시고저종 o/h/l/c
  top  명목 금액 상위 8개 체결: [금액, 구간(-1 장전, 0~12, 13 장후), 가격, 수량, 장외 여부, 방향]
  blk  블록(기관 규모) 매수·매도 거래량과 금액, 장외 블록 매수·매도

- 계정 전체 호출 한도(분당 200)를 넘지 않게 전역 제한(기본 분당 170)을 두고 여러 (종목, 날짜)를 동시에 받는다.
- 이미 받은 (종목, 날짜)는 건너뛴다. 시간 예산을 넘기면 새 작업을 시작하지 않고 끝낸다.
"""
from __future__ import annotations

import argparse
import heapq
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests  # noqa: E402

from smartmoney import calendar as cal  # noqa: E402
from smartmoney import flow as F  # noqa: E402

RATE_PER_MIN = int(os.environ.get("BACKFILL_RATE", "170"))
_lock = threading.Lock()
_next_at = 0.0


def _throttle() -> None:
    global _next_at
    with _lock:
        now = time.time()
        wait = _next_at - now
        _next_at = max(now, _next_at) + 60.0 / RATE_PER_MIN
    if wait > 0:
        time.sleep(wait)


def _get(sess: requests.Session, params: Dict[str, Any]) -> Dict[str, Any]:
    last = ""
    for attempt in range(7):
        _throttle()
        try:
            r = sess.get(F.BASE, params=params, timeout=40,
                         headers={"APCA-API-KEY-ID": F.KEY_ID, "APCA-API-SECRET-KEY": F.SECRET})
        except requests.RequestException as e:
            last = type(e).__name__
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            return r.json()
        last = f"HTTP {r.status_code}"
        if r.status_code == 429:
            time.sleep(8 + 6 * attempt)
            continue
        if r.status_code >= 500:
            time.sleep(3 * (attempt + 1))
            continue
        raise RuntimeError(f"{last}: {r.text[:120]}")
    raise RuntimeError(f"retries exhausted ({last})")


class RAgg(F._Agg):
    """데일리 집계 + 연구용 30분 구간·대형 체결 기록."""

    def __init__(self, bounds):
        super().__init__(bounds)
        self.hh = [dict(v=0.0, vi=0.0, si=0.0, sp=0.0, sr=0.0, dv=0.0, nb=0, o=None, h=None, l=None, c=None) for _ in range(13)]
        self.top: List[tuple] = []
        self.blk = dict(buy_v=0.0, sell_v=0.0, buy_usd=0.0, sell_usd=0.0, dark_buy_v=0.0, dark_sell_v=0.0)
        self._reg0 = self.reg_start.timestamp()

    def add(self, tr: Dict[str, Any]) -> None:
        p, s = tr.get("p"), tr.get("s")
        if not p or not s:
            return
        excluded = bool(set(tr.get("c") or []) & F.EXCLUDE_COND)
        super().add(tr)
        if excluded:
            return
        t = F._ts(tr["t"])
        sign = self.last_sign
        notional = p * s
        dark = tr.get("x", "") == "D"
        cohort = ("inst" if (s >= F.INST_SHARES or notional >= F.INST_NOTIONAL) else
                  "ret" if (s < F.RETAIL_SHARES or notional < F.RETAIL_NOTIONAL) else "pro")
        if t < self.reg_start:
            b = -1
        elif t >= self.reg_end:
            b = 13
        else:
            b = min(12, int((t.timestamp() - self._reg0) // 1800))
            k = self.hh[b]
            k["v"] += s
            if dark:
                k["dv"] += s
            if cohort == "inst":
                k["vi"] += s
                k["si"] += sign * s
                k["nb"] += 1
            elif cohort == "pro":
                k["sp"] += sign * s
            else:
                k["sr"] += sign * s
            if k["o"] is None:
                k["o"] = p
            k["h"] = p if k["h"] is None or p > k["h"] else k["h"]
            k["l"] = p if k["l"] is None or p < k["l"] else k["l"]
            k["c"] = p
        if cohort == "inst":
            if sign > 0:
                self.blk["buy_v"] += s
                self.blk["buy_usd"] += notional
                if dark:
                    self.blk["dark_buy_v"] += s
            elif sign < 0:
                self.blk["sell_v"] += s
                self.blk["sell_usd"] += notional
                if dark:
                    self.blk["dark_sell_v"] += s
            item = (round(notional), b, p, s, int(dark), sign)
            if len(self.top) < 8:
                heapq.heappush(self.top, item)
            elif item > self.top[0]:
                heapq.heapreplace(self.top, item)

    def result(self, d: date, pages: int) -> Dict[str, Any]:
        r = super().result(d, pages)
        r["hh"] = self.hh
        r["top"] = sorted(self.top, reverse=True)
        r["blk"] = {k: round(v, 1) for k, v in self.blk.items()}
        return r


def fetch_day(symbol: str, d: date) -> Dict[str, Any]:
    bounds = F._et_bounds(d)
    agg = RAgg(bounds)
    params = {"symbols": symbol, "start": bounds[0].strftime("%Y-%m-%dT%H:%M:%SZ"),
              "end": bounds[3].strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": 10000, "feed": "sip", "sort": "asc"}
    sess = requests.Session()
    pages, token = 0, None
    while True:
        if token:
            params["page_token"] = token
        j = _get(sess, params)
        for tr in (j.get("trades") or {}).get(symbol, []) or []:
            agg.add(tr)
        pages += 1
        token = j.get("next_page_token")
        if not token or pages >= 1200:
            break
    if agg.trades == 0:
        return {"date": d.isoformat(), "trades": 0, "pages": pages}
    return agg.result(d, pages)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", required=True)
    ap.add_argument("--days", type=int, default=250)
    ap.add_argument("--end", default="")
    ap.add_argument("--out", default="flow_hist")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--budget-min", type=float, default=320)
    a = ap.parse_args()
    if not F.available():
        print("::error::ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY 미설정")
        return 1
    end = cal.parse_date(a.end) if a.end else cal.last_completed_session()
    days = [end]
    while len(days) < a.days:
        days.append(cal.prev_trading_day(days[-1]))
    tickers = [t.strip().upper() for t in a.tickers.split(",") if t.strip()]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    done = set()
    for t in tickers:
        f = out / f"{t}.jsonl"
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                try:
                    done.add((t, json.loads(line)["date"]))
                except (ValueError, KeyError):
                    pass
    # 최근 날짜부터 (예산이 모자라면 오래된 날짜가 빠진다), 종목은 번갈아
    tasks = [(t, d) for d in days for t in tickers if (t, d.isoformat()) not in done]
    print(f"backfill: {len(tickers)}종목 × {len(days)}일 ({days[-1]} ~ {days[0]}) · 남은 작업 {len(tasks)} · 분당 {RATE_PER_MIN}회", flush=True)
    t0 = time.time()
    wlock = threading.Lock()
    stats = {"ok": 0, "empty": 0, "fail": 0, "pages": 0, "trades": 0}
    stop = threading.Event()

    def work(t: str, d: date):
        if stop.is_set():
            return
        try:
            r = fetch_day(t, d)
        except Exception as e:  # noqa: BLE001
            with wlock:
                stats["fail"] += 1
            print(f"::warning::{t} {d}: {str(e)[:120]}", flush=True)
            return
        with wlock:
            with open(out / f"{t}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(r, separators=(",", ":")) + "\n")
            stats["ok" if r.get("trades") else "empty"] += 1
            stats["pages"] += r.get("pages") or 0
            stats["trades"] += r.get("trades") or 0
            n = stats["ok"] + stats["empty"] + stats["fail"]
            if n % 100 == 0:
                el = (time.time() - t0) / 60
                print(f"  {n}/{len(tasks)} · {stats['pages']:,} pages · {stats['trades'] / 1e6:.1f}M trades · {el:.0f}분 · 분당 {stats['pages'] / max(el, 0.1):.0f}회", flush=True)
        if (time.time() - t0) / 60 > a.budget_min:
            stop.set()

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(work, t, d) for t, d in tasks]
        for _ in as_completed(futs):
            pass
    el = (time.time() - t0) / 60
    print(f"backfill: 완료 {stats['ok']} · 체결 없음 {stats['empty']} · 실패 {stats['fail']} · {stats['pages']:,} pages · "
          f"{stats['trades'] / 1e6:.1f}M trades · {el:.0f}분" + (" · 시간 예산 초과로 중단" if stop.is_set() else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
