#!/usr/bin/env python3
"""매집 추적 지표 계산 → state/closeflow/{세션}.json (데일리 워크플로가 분석 전에 실행).

  python3 tools/closeflow.py                 # 최근 완료 세션
  python3 tools/closeflow.py --date 2026-12-01 --no-ats --print
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from smartmoney import calendar as cal  # noqa: E402
from smartmoney import closeflow as CF  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--no-ats", action="store_true")
    ap.add_argument("--print", action="store_true")
    a = ap.parse_args()
    session = cal.parse_date(a.date) if a.date else cal.last_completed_session()
    p = CF.panel(session, with_ats=not a.no_ats)
    if not p:
        print(f"::warning::closeflow: 세션 {session} 계산 실패 — 리포트는 이 지표 없이 생성")
        return 1
    syms = p["symbols"]
    stocks = {s: v for s, v in syms.items() if v.get("grp") != "etf"}
    by = {}
    for v in stocks.values():
        by[v["stage_ko"]] = by.get(v["stage_ko"], 0) + 1
    print(f"closeflow: 세션 {session} · {len(syms)}종목 · ATS {sum(1 for v in syms.values() if 'ats_chg' in v)}종목 · 단계 {by}")
    sc = {}
    for v in stocks.values():
        sc[v.get("stance_ko") or "없음"] = sc.get(v.get("stance_ko") or "없음", 0) + 1
    print(f"closeflow: 행동 분류 {sc}")
    print(f"closeflow: 주의 {sorted(s for s, v in stocks.items() if v.get('flag') == 'CAUTION')} · "
          f"반전 확인 후보 {sorted(s for s, v in stocks.items() if v.get('flag') == 'TURN')}")
    if a.print:
        top = sorted(stocks.items(), key=lambda kv: -kv[1]["z"])
        for s, v in top[:8] + top[-8:]:
            print(f"  {s:6s} z {v['z']:+.2f} pct {v['pct']:5.1f} lh60 {v['lh60']:+6.2f}% ret60 {v['ret60']:+7.2f}% ats {v.get('ats_share')} Δ{v.get('ats_chg')} · {v['stage_ko']} · {v['quad']}")
        return 0
    f = CF.write(session, p)
    print(f"closeflow: {f.relative_to(Path(__file__).resolve().parent.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
