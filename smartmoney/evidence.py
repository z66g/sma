"""검증 현황 — tools/scorecard.py 가 만든 state/scorecard.json 을 읽어 리포트·주간 내러티브에 붙인다.

리포트의 전망 요소(시나리오 확률, Phase 3 방향, 레이어 신호, Max Pain, 감마 레짐, 지지·저항, 패턴)가
과거에 실제 주가와 얼마나 맞았는지 보여 주는 용도다. 수치는 scorecard 가 계산한 것을 그대로 옮기고 여기서는 계산하지 않는다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

PATH = Path(__file__).resolve().parent.parent / "state" / "scorecard.json"
SHOW = ["stance", "scenario", "phase", "l1", "l2", "l3", "l4", "max_pain", "gamma", "levels", "final_absorption", "gamma_squeeze", "close_acc", "caution", "turn"]
URL = "../scorecard.html"          # reports/{날짜}/리포트.html 기준


def load() -> Optional[Dict[str, Any]]:
    """리포트에 싣는 요약. 파일이 없거나 깨졌으면 None (리포트는 그대로 생성된다)."""
    try:
        card = json.loads(PATH.read_text(encoding="utf-8"))
        by = {c["id"]: c for c in card.get("claims") or []}
        items: List[Dict[str, Any]] = []
        for k in SHOW:
            c = by.get(k)
            if not c:
                continue
            b = c.get(c.get("basis") or "all") or {}
            items.append({"id": k, "label": c["label"], "status": c["status"], "status_ko": c["status_ko"],
                          "effect": b.get("effect"), "unit": c.get("unit"), "t": b.get("t"), "n": b.get("n"), "days": b.get("days"),
                          "basis": c.get("basis"), "detail": b.get("detail") or "", "what": c.get("what") or ""})
        if not items:
            return None
        return {"as_of": card.get("generated_at"), "window": card.get("window"), "v3_from": card.get("v3_from"),
                "n_reports": card.get("n_reports"), "min_days": card.get("min_days"), "items": items}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def calibrated(scen: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """보정 확률: 같은 (강세 − 약세 확률) 구간이던 과거 리포트의 실제 상승·횡보·하락 빈도."""
    try:
        cal = json.loads(PATH.read_text(encoding="utf-8")).get("calibration")
        spread = float(scen["A_bullish"]) - float(scen["C_bearish"])
        for b in cal["buckets"]:
            if spread <= b["hi"] or b["hi"] >= 100:
                return {"A": b["A"], "B": b["B"], "C": b["C"], "n": b["n"], "base": cal["base"], "horizon_days": cal["horizon_days"],
                        "basis": cal["basis"], "bucket": [b["lo"], b["hi"]]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def summary_line(ev: Optional[Dict[str, Any]]) -> str:
    if not ev:
        return ""
    n = len(ev["items"])
    ok = sum(1 for i in ev["items"] if i["status"] == "SUPPORTED")
    bad = sum(1 for i in ev["items"] if i["status"] == "CONTRADICTED")
    w = ev.get("window") or {}
    return (f"전망 요소 {n}개 중 과거 검증에서 확인된 것 {ok}개, 반대로 나타난 것 {bad}개 "
            f"({w.get('from')} ~ {w.get('to')} 리포트 {ev.get('n_reports'):,}건 기준)")


def status_of(ev: Optional[Dict[str, Any]], claim_id: str) -> Optional[str]:
    for i in (ev or {}).get("items") or []:
        if i["id"] == claim_id:
            return i["status"]
    return None
