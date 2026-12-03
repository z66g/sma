"""결론의 두 층 — 포지션 지도(서술)와 행동 분류(판정).

1층 포지션 지도: 다크풀(현물 흐름)·공매도·옵션이 각자 무엇을 보여 주는지 합치지 않고 나란히 적는다.
    방향 표시는 가족마다 '실제 포지션에 가장 가까운 측정값 하나'로만 정한다 (가중 합산 없음).
      현물 흐름  마감 30분 흐름 순위 (상위 30% 매수 쪽 / 하위 30% 매도 쪽)
      공매도    공매도 잔고 변화 (직전 보고 대비 −5% 이하 = 숏 감소, 매수 쪽 / +5% 이상 = 숏 증가, 매도 쪽)
      옵션      풋/콜 미결제약정 비율 (0.7 미만 콜 쏠림, 매수 쪽 / 1.3 초과 풋 쏠림, 매도 쪽)
2층 행동 분류: 매집 구간 / 덜어내기 구간 / 대기 — smartmoney/closeflow.py 가 가격과 마감 흐름의 조합으로 정한다.
    포지션 지도의 세 줄은 분류를 바꾸지 못한다. 분류와 같은 방향인 줄 수를 '확인 n/3'으로 표시만 한다
    (합쳐서 판정하는 방식은 research/positioning_2026_12 검증에서 구분력이 없었다).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

DIR_KO = {1: "매수 쪽", -1: "매도 쪽", 0: "중립", None: "자료 없음"}
BACKTEST = {"ACCUMULATE": "과거 2년 반 자료에서 이 구간의 종목은 20거래일 뒤 다른 종목보다 평균 2.0%p 높았습니다 (상승 마감 56%).",
            "REDUCE": "과거 2년 반 자료에서 이 구간의 종목은 20거래일 뒤 다른 종목보다 평균 1.9%p 낮았습니다 (상승 마감 49%).",
            "WAIT": "과거 자료에서 이 구간의 종목은 다른 종목과 차이가 없었습니다 (20거래일 뒤 −0.2%p)."}
ACTION = {"ACCUMULATE": "가격과 마감 흐름이 함께 강한 구간 — 모아 가는 쪽의 조건이 갖춰져 있습니다.",
          "REDUCE": "가격과 마감 흐름이 함께 약한 구간 — 덜어내거나 새로 들어가지 않는 쪽의 조건입니다.",
          "WAIT": "매집 구간도 덜어내기 구간도 아닙니다 — 조건이 갖춰질 때까지 기다리는 구간입니다."}


def _f(x, d=1, suffix=""):
    return "N/A" if x is None else f"{x:,.{d}f}{suffix}"


def _s(x, d=1, suffix=""):
    return "N/A" if x is None else f"{x:+,.{d}f}{suffix}"


def _sh(x) -> str:
    if x is None:
        return "N/A"
    a = abs(x)
    return f"{'+' if x >= 0 else '−'}{a / 1e6:.2f}M" if a >= 1e6 else f"{'+' if x >= 0 else '−'}{a / 1e3:.0f}K"


def build(l1: Dict[str, Any], l2: Dict[str, Any], l3: Dict[str, Any], acc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """리포트의 `stance` 키. 매집 추적 값(acc)이 없으면 분류를 낼 수 없으므로 None."""
    if not acc or not acc.get("stance"):
        return None
    rows: List[Dict[str, Any]] = []

    # 현물 흐름 (다크풀)
    pct = acc.get("pct")
    d1 = None if pct is None else 1 if pct >= 70 else -1 if pct <= 30 else 0
    facts = [f"마감 30분 흐름 순위 {'상위 ' + _f(100 - pct, 0, '%') if (pct or 0) >= 50 else '하위 ' + _f(pct, 0, '%')} (가격·변동성으로 설명되지 않는 부분)"]
    if acc.get("ats_share") is not None:
        facts.append(f"다크풀(ATS) 비중 {_f(acc['ats_share'], 1, '%')}, 직전 13주 대비 {_s(acc.get('ats_chg'), 2, '%p')} — 방향이 아니라 기관 거래가 늘었는지의 표시 (약 3주 지연)")
    if l1.get("dp_pct") is not None:
        facts.append(f"장외 체결 비중 {_f(l1['dp_pct'], 1, '%')} (평소의 {_f(l1.get('dp_ratio'), 2)}배)")
    if l1.get("delta_inst") is not None:
        facts.append(f"대량 체결 5일 순체결 {_sh(l1['delta_inst'])}주 (체결 크기 기준, 주체 아님)")
    rows.append({"family": "현물 흐름 (다크풀)", "dir": d1, "dir_ko": DIR_KO[d1], "basis": "마감 30분 흐름 순위", "facts": facts})

    # 공매도
    si = l2.get("short_interest") or {}
    ch = si.get("change_pct")
    d2 = None if ch is None else 1 if ch <= -5 else -1 if ch >= 5 else 0
    facts = []
    if ch is not None:
        facts.append(f"공매도 잔고 {_sh(si.get('shares')).lstrip('+')}주, 직전 보고 대비 {_s(ch, 1, '%')} ({si.get('settlement_date')} 결제 기준, 실제 포지션 · 약 2주 지연)")
    if si.get("pct_float") is not None:
        facts.append(f"유동주식 대비 {_f(si['pct_float'], 1, '%')} · 커버 일수 {_f(si.get('days_to_cover'), 1)}일")
    if l2.get("short_pct_latest") is not None:
        facts.append(f"일별 공매도 체결 비중 {_f(l2['short_pct_latest'], 1, '%')} (14일 평균 {_f(l2.get('short_avg_14d'), 1, '%')}) — 마켓메이커 거래가 섞여 방향 판단에는 쓰지 않음")
    if l2.get("ctb_fee") is not None:
        facts.append(f"대차 비용 전일 대비 {_s(l2.get('ctb_delta_pct'), 1, '%')}")
    rows.append({"family": "공매도", "dir": d2, "dir_ko": DIR_KO[d2], "basis": "공매도 잔고 변화", "facts": facts or ["자료 없음"]})

    # 옵션
    pc = l3.get("pc_oi")
    d3 = None if pc is None else 1 if pc < 0.7 else -1 if pc > 1.3 else 0
    facts = []
    if pc is not None:
        facts.append(f"풋/콜 미결제약정 {_f(pc, 2)} (0.7 미만 콜 쏠림 · 1.3 초과 풋 쏠림)")
    if l3.get("oi_trend_pct") is not None:
        facts.append(f"미결제약정 5일 변화 {_s(l3['oi_trend_pct'], 1, '%')}")
    if l3.get("skew_25d") is not None:
        facts.append(f"25델타 스큐 {_s(l3['skew_25d'], 1)} (클수록 하락 보호 수요가 큼)")
    if l3.get("gamma_regime"):
        facts.append("감마: " + ("플립 위 — 변동이 눌리기 쉬운 구간" if l3["gamma_regime"] == "POSITIVE" else "플립 아래 — 변동이 커지기 쉬운 구간") + " (방향이 아니라 변동 폭)")
    rows.append({"family": "옵션", "dir": d3, "dir_ko": DIR_KO[d3], "basis": "풋/콜 미결제약정 비율", "facts": facts or ["자료 없음"]})

    code = acc["stance"]
    want = {"ACCUMULATE": 1, "REDUCE": -1}.get(code)
    known = [r for r in rows if r["dir"] is not None]
    if want is None:
        buy, sell = sum(1 for r in known if r["dir"] == 1), sum(1 for r in known if r["dir"] == -1)
        agree_txt = f"포지션 지도: 매수 쪽 {buy} · 매도 쪽 {sell} · 중립 {len(known) - buy - sell}"
        agree = None
    else:
        agree = sum(1 for r in known if r["dir"] == want)
        against = sum(1 for r in known if r["dir"] == -want)
        agree_txt = f"확인 {agree}/{len(known)}" + (f" · 반대 {against}" if against else "")
    return {"code": code, "label": acc["stance_ko"], "days": acc.get("stance_days"), "why": acc.get("stance_why") or "",
            "action": ACTION[code], "backtest": BACKTEST[code],
            "ret_pct": acc.get("ret_pct"), "close_pct": acc.get("close_std_pct"),
            "turn": acc.get("flag") == "TURN", "agree": agree, "agree_n": len(known), "agree_text": agree_txt, "map": rows,
            "session": acc.get("session"), "universe_n": acc.get("universe_n")}


def short_label(st: Optional[Dict[str, Any]]) -> str:
    """카드·한줄평용: '매집 구간 9일째 · 확인 2/3'."""
    if not st:
        return ""
    d = f" {st['days']}일째" if st.get("days") and st["code"] != "WAIT" else ""
    return f"{st['label']}{d}" + (f" · {st['agree_text']}" if st.get("agree") is not None else "")
