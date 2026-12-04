#!/usr/bin/env python3
"""히스토리 종목(리포트는 있지만 관심종목이 아닌 종목)의 직전 세션 종가 → state/history_quotes.json.

  python3 tools/history_quotes.py [--date YYYY-MM-DD] [--print]

대시보드의 히스토리 표는 수급 지표 대신 현재가(직전 세션 종가)·적정가·마지막 분석일만 보여 준다.
히스토리 종목은 매일 분석하지 않으므로 종가만 따로 받아 둔다. 데일리 워크플로가 build_index.py 앞에서 실행한다.

- 종가를 못 받은 종목은 직전 값을 그대로 둔다 (빈 값으로 덮어쓰지 않는다).
- 히스토리에서 빠진 종목(관심종목 편입·리포트 삭제)은 파일에서도 뺀다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from smartmoney import calendar as cal  # noqa: E402
from smartmoney import sources as S  # noqa: E402

OUT = ROOT / "state" / "history_quotes.json"
NAME = re.compile(r"^([A-Z][A-Z0-9.\-]{0,9})_\d{4}-\d{2}-\d{2}\.json$")
INDEX = {"SPX", "NDX"}


def history_tickers() -> List[str]:
    watch = set()
    try:
        for line in (ROOT / "tickers.txt").read_text(encoding="utf-8").splitlines():
            s = line.split("#")[0].strip().upper()
            if s:
                watch.add(s)
    except OSError:
        pass
    seen = set()
    for p in (ROOT / "reports").glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]/*.json"):
        m = NAME.match(p.name)
        if m:
            seen.add(m.group(1))
    return sorted(seen - watch - INDEX)


def _yahoo_close(symbol: str, session):
    """Polygon·Alpaca 로 못 받았을 때: Yahoo 일봉에서 세션 이하의 가장 최근 종가."""
    try:
        h = S.yf_ticker(symbol).history(period="10d", interval="1d", auto_adjust=False)
        h = h.dropna(subset=["Close"])
        for ts, row in reversed(list(h.iterrows())):
            d = ts.date()
            if d <= session:
                return float(row["Close"]), d.isoformat()
    except Exception as e:  # noqa: BLE001
        print(f"history_quotes: {symbol} yahoo failed ({str(e)[:80]})")
    return None, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--print", action="store_true")
    a = ap.parse_args()
    session = cal.parse_date(a.date) if a.date else cal.last_completed_session()
    tickers = history_tickers()
    try:
        prev: Dict[str, dict] = (json.loads(OUT.read_text(encoding="utf-8")).get("quotes") or {})
    except (OSError, ValueError):
        prev = {}
    quotes: Dict[str, dict] = {}
    got = 0
    for t in tickers:
        close, d, src = None, None, ""
        try:
            bar, src = S.fetch_session_bar(t, session)
            if bar and bar.get("close"):
                close, d = float(bar["close"]), bar["date"]
        except Exception as e:  # noqa: BLE001
            print(f"history_quotes: {t} session bar failed ({str(e)[:80]})")
        if close is None:
            close, d = _yahoo_close(t, session)
            src = "Yahoo 일봉" if close is not None else ""
        if close is not None and close > 0:
            quotes[t] = {"close": round(close, 4), "date": d, "source": src}
            got += 1
        elif t in prev:
            quotes[t] = prev[t]                      # 실패 → 직전 값 유지
    out = {"session": session.isoformat(), "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "quotes": quotes}
    if a.print:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"history_quotes: 세션 {session} · 히스토리 {len(tickers)}종목 · 종가 {got}개 갱신 · {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
