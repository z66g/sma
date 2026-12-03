#!/usr/bin/env python3
"""텔레그램용 '한 장 요약' 카드 이미지 생성.

  python3 tools/telegram_card.py 2026-11-16 --tickers "ASTS COIN ..." --out card.png

- reports/{DATE}/{T}_{DATE}.json 만 읽는다 (분석 재실행 없음).
- 행 순서: 티커 알파벳 순, 지수는 맨 아래.
- 렌더: Playwright(있으면) → 헤드리스 Chrome/Chromium CLI. 둘 다 없으면 이미지 없이 종료(exit 0).
- 고정 행 높이로 이미지 크기를 정확히 계산 (빈 여백 없음).
"""
from __future__ import annotations

import argparse
import glob
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W = 900
ROW_H, HEAD_H, COLH_H, SEC_H, FOOT_H = 46, 92, 30, 30, 34
FONT = ('-apple-system, BlinkMacSystemFont, "Segoe UI", "Apple SD Gothic Neo", "Noto Sans CJK KR", '
        '"Noto Sans KR", "NanumGothic", "Malgun Gothic", sans-serif')
BULL, BEAR, WARN, INFO, MUTED, TXT = "#2F7254", "#B23B34", "#94630F", "#2C4C9C", "#6E6A63", "#1C1B19"
SC = {"A": ("상승", BULL, "#EDF4EF"), "B": ("중립", WARN, "#F6F0E2"), "C": ("하락", BEAR, "#F8EDEB")}
ST_COL = {"ACCUMULATION": BULL, "MARKUP": BULL, "DISTRIBUTION": WARN, "MARKDOWN": BEAR, "NEUTRAL": MUTED}
# 국면 = 지금까지의 자금 흐름 어휘 (향후 전망의 상승/중립/하락과 겹치지 않게)
ST_KO = {"ACCUMULATION": "매집", "MARKUP": "매수 주도", "DISTRIBUTION": "분산", "MARKDOWN": "매도 주도", "NEUTRAL": "관망"}


def E(x) -> str:
    return html.escape("" if x is None else str(x))


def load(date: str, tickers: list[str], base: Path | None = None) -> tuple[list[dict], list[dict]]:
    stocks, idx = [], []
    base = base or (ROOT / "reports" / date)
    names = tickers or sorted({Path(p).name.split("_")[0] for p in glob.glob(str(base / f"*_{date}.json"))})
    seen = set()
    for t in names + ["SPX", "NDX"]:
        t = t.lstrip("^")
        p = base / f"{t}_{date}.json"
        if t in seen or not p.exists():
            continue
        seen.add(t)
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        (idx if d.get("is_index") else stocks).append(d)
    return stocks, idx


def top(d: dict) -> tuple[str, float]:
    s = d.get("scenarios") or {}
    return max((("A", s.get("A_bullish") or 0), ("B", s.get("B_neutral") or 0), ("C", s.get("C_bearish") or 0)),
               key=lambda x: x[1])


STANCE = {"ACCUMULATE": ("매집 구간", "#2F7254", "#EDF4EF"), "REDUCE": ("덜어내기 구간", "#B23B34", "#F8EDEB"), "WAIT": ("대기", "#6E6A63", "#F2F1EE")}
DIR_CH = {1: "▲", -1: "▼", 0: "–", None: "·"}


def stance(d: dict):
    st = d.get("stance")
    return st if isinstance(st, dict) and st.get("code") in STANCE else None


def stance_cell(d: dict, fallback: str) -> str:
    st = stance(d)
    if not st:
        return fallback
    lab, fg, bg = STANCE[st["code"]]
    days = f'<span class="mu"> {E(st.get("days"))}일</span>' if st["code"] != "WAIT" and st.get("days") else ""
    return f'<span class="pill" style="background:{bg};color:{fg};">{lab}</span>{days}'


DIR_COL = {1: "#2F7254", -1: "#B23B34", 0: "#6E6A63", None: "#CFCCC5"}
DIR_TXT = {1: "매수 쪽", -1: "매도 쪽", 0: "중립", None: "—"}


def map_cells(d: dict) -> str:
    """포지션 지도 3칸 (현물 · 공매도 · 옵션) — 참고 근거, 분류에는 반영하지 않는다."""
    rows = (stance(d) or {}).get("map") or []
    by = {r.get("family"): r.get("dir") for r in rows}
    return "".join(f'<td style="color:{DIR_COL.get(by.get(k))};font-weight:700;text-align:center;">{DIR_TXT.get(by.get(k), "—")}</td>'
                   for k in ("현물 흐름 (다크풀)", "공매도", "옵션"))


def core(d: dict) -> str:
    st = stance(d)
    if st:
        return st.get("why") or ""
    s_ = d.get("short_take") or ""
    parts = [x for x in s_.split(" · ") if x]
    if parts:                     # 마지막 조각(판정)은 별도 열에 있으므로 제외
        return " · ".join(parts[:-1]) or parts[0]
    return (d.get("one_liner") or d.get("headline") or "")[:60]


def row(d: dict, i: int, wide: bool = False) -> str:
    code, prob = top(d)
    lab, fg, bg = SC[code]
    chg = d.get("change_pct")
    cc = BULL if (chg or 0) > 0 else BEAR if (chg or 0) < 0 else MUTED
    rg = ((d.get("phase") or {}).get("regime") or {}).get("current") or {}
    reg = (f'<span style="color:{ST_COL.get(rg.get("state"), MUTED)};font-weight:700;">{E(ST_KO.get(rg.get("state"), rg.get("state_ko")))}</span>'
           f'<span class="mu"> {E(rg.get("days"))}일</span>' + (' <span style="color:#B23B34;">⚠</span>' if rg.get("contradicted") else "")
           ) if rg else '<span class="mu">—</span>'
    price = d.get("price")
    ps = "" if price is None else (f"${price:,.0f}" if price >= 1000 else f"${price:,.2f}")
    bgc = "#FFFFFF" if i % 2 == 0 else "#FAFAF8"
    return (f'<tr style="background:{bgc};"><td class="tk"><b>{E(d.get("ticker"))}</b><span class="mu">{E(ps)}</span></td>'
            f'<td style="color:{cc};font-weight:700;text-align:right;">{"" if chg is None else f"{chg:+.1f}%"}</td>'
            f'<td>{stance_cell(d, f"""<span class="pill" style="background:{bg};color:{fg};">{lab} {prob:.0f}%</span>""")}</td>'
            + (map_cells(d) if stance(d) else f'<td class="rg"{" colspan=3" if wide else ""}>{reg}</td>') + f'<td class="cr">{E(core(d))}</td></tr>')


def build_html(date: str, stocks: list[dict], idx: list[dict]) -> tuple[str, int]:
    stocks = sorted_stocks(stocks)
    cnt = {k: sum(1 for d in stocks if top(d)[0] == k) for k in "ABC"}
    macro = {"FAVORABLE": "우호", "NEUTRAL": "중립", "RESTRICTED": "제한"}.get((stocks or idx or [{}])[0].get("macro_env"), "—")
    has_st = any(stance(d) for d in stocks)
    sc_cnt = {k: sum(1 for d in stocks if (stance(d) or {}).get("code") == k) for k in STANCE}
    sub_cnt = (f'<b style="color:{BULL}">매집 구간 {sc_cnt["ACCUMULATE"]}</b> · <b style="color:{MUTED}">대기 {sc_cnt["WAIT"]}</b> · '
               f'<b style="color:{BEAR}">덜어내기 구간 {sc_cnt["REDUCE"]}</b>' if has_st else
               f'향후 전망 <b style="color:{BULL}">상승 {cnt["A"]}</b> · <b style="color:{WARN}">중립 {cnt["B"]}</b> · <b style="color:{BEAR}">하락 {cnt["C"]}</b>')
    foot = ("행동 분류 = 가격 × 마감 30분 흐름 (숫자는 지속 거래일) · 현물·공매도·옵션 = 각 데이터의 방향 (참고 근거, 분류에 미반영)" if has_st else
            "향후 전망 = 다음 구간 시나리오 확률 · 수급 국면 = 지금까지의 자금 흐름 · ⚠ = 국면과 누적 근거가 엇갈림")
    head = ("<tr><th>종목</th><th style='text-align:right;'>등락</th><th>행동 분류</th><th style='text-align:center;'>현물</th>"
            "<th style='text-align:center;'>공매도</th><th style='text-align:center;'>옵션</th><th>분류 근거</th></tr>" if has_st else
            "<tr><th>종목</th><th style='text-align:right;'>등락</th><th>향후 전망</th><th>현재 수급 국면</th><th>핵심 (주체 · 구조)</th></tr>")
    cols = ('<col class="c1"><col class="c2"><col class="c3"><col style="width:74px"><col style="width:74px"><col style="width:74px"><col>' if has_st else
            '<col class="c1"><col class="c2"><col class="c3"><col class="c4"><col>')
    body = "".join(row(d, i, has_st) for i, d in enumerate(stocks))
    ib = ""
    if idx:
        ib = (f'<tr><td colspan="{7 if has_st else 5}" class="sec">지수 (모델 시나리오 · 수급 국면)</td></tr>'
              + "".join(row(d, i, has_st) for i, d in enumerate(sorted(idx, key=lambda d: d.get("ticker") or ""))))
    h = HEAD_H + COLH_H + ROW_H * (len(stocks) + len(idx)) + (SEC_H if idx else 0) + FOOT_H + 24
    doc = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
*{{box-sizing:border-box}} html,body{{margin:0;background:#FFFFFF}}
body{{width:{W}px;font-family:{FONT};color:{TXT};padding:12px 16px}}
.hd{{height:{HEAD_H - 12}px;border-bottom:2px solid {WARN};margin-bottom:0;padding-top:2px}}
.t1{{font-size:21px;font-weight:800}} .t1 span{{color:{WARN}}}
.t2{{font-size:13px;color:{MUTED};margin-top:6px}} .t2 b{{font-weight:700}}
table{{border-collapse:collapse;width:100%;table-layout:fixed}}
th{{height:{COLH_H}px;font-size:11.5px;color:{MUTED};text-align:left;padding:0 8px;background:#F2F1EE;font-weight:700}}
td{{height:{ROW_H}px;padding:0 8px;font-size:13.5px;border-bottom:0.5px solid #E2E0DB;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
td.tk b{{font-size:15px;margin-right:6px}} .mu{{color:{MUTED};font-size:12px}}
.pill{{display:inline-block;padding:3px 10px;border-radius:12px;font-weight:700;font-size:12.5px}}
td.sec{{height:{SEC_H}px;font-size:11.5px;font-weight:700;color:{MUTED};background:#FAFAF8}}
.ft{{height:{FOOT_H}px;display:flex;align-items:flex-end;justify-content:space-between;font-size:11px;color:{MUTED}}}
col.c1{{width:128px}} col.c2{{width:72px}} col.c3{{width:150px}} col.c4{{width:150px}}
</style></head><body>
<div class="hd"><div class="t1">스마트머니 데일리 <span>· {E(date)} 세션</span></div>
<div class="t2">미국 정규장 마감 기준 · {len(stocks)}종목 · {sub_cnt} · 거시 유동성 {E(macro)}</div></div>
<table><colgroup>{cols}</colgroup>
<thead>{head}</thead><tbody>{body}{ib}</tbody></table>
<div class="ft"><span>{foot}</span><span>analyzer.zbbg.kr</span></div>
</body></html>"""
    return doc, h


def text_line(d: dict) -> str:
    """텔레그램 텍스트용 한 줄: 이모지 판정 · 주체 · 구조 (HTML 이스케이프)."""
    code, prob = top(d)
    emo = {"A": "🟢", "B": "🟡", "C": "🔴"}[code]
    c = core(d)
    return html.escape(f"{emo} {SC[code][0]} {prob:.0f}%" + (f" · {c}" if c else ""), quote=False)


def sorted_stocks(stocks: list[dict]) -> list[dict]:
    return sorted(stocks, key=lambda d: d.get("ticker") or "")      # 알파벳 순


def _chrome() -> str | None:
    for c in (os.environ.get("CHROME_BIN"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if c and shutil.which(c):
            return shutil.which(c)
    for p in sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome")):
        return p
    return None


def render(doc: str, h: int, out: str) -> bool:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page(viewport={"width": W, "height": h}, device_scale_factor=2)
            pg.set_content(doc, wait_until="load")
            pg.screenshot(path=out, full_page=True)
            b.close()
        return True
    except Exception as e:  # noqa: BLE001
        print(f"card: playwright unavailable ({type(e).__name__}) → chrome CLI")
    exe = _chrome()
    if not exe:
        print("::warning::card: no Chrome/Chromium — 이미지 생략")
        return False
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "card.html"
        src.write_text(doc, encoding="utf-8")
        cmd = [exe, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
               f"--window-size={W},{h}", f"--screenshot={os.path.abspath(out)}", "--virtual-time-budget=3000", src.as_uri()]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        if r.returncode != 0 or not Path(out).exists():
            print(f"::warning::card: chrome failed ({r.returncode}) {r.stderr[-300:]}")
            return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("date")
    ap.add_argument("--tickers", default="")
    ap.add_argument("--out", default="card.png")
    ap.add_argument("--html", default="", help="디버그용 HTML 저장 경로")
    ap.add_argument("--dir", default="", help="JSON 디렉터리 (기본 reports/DATE)")
    ap.add_argument("--lines", action="store_true", help="이미지 대신 'TICKER<TAB>텍스트 한 줄' 목록 출력 (카드와 같은 순서)")
    a = ap.parse_args()
    stocks, idx = load(a.date, a.tickers.split(), Path(a.dir) if a.dir else None)
    if a.lines:
        idx = []
    if not stocks and not idx:
        print("card: no reports — skip")
        return 0
    if a.lines:
        for d in sorted_stocks(stocks):
            print(f"{d.get('ticker')}\t{text_line(d)}")
        return 0
    doc, h = build_html(a.date, stocks, idx)
    if a.html:
        Path(a.html).write_text(doc, encoding="utf-8")
    ok = render(doc, h, a.out)
    print(f"card: {'ok ' + a.out if ok else 'skipped'} ({len(stocks)} stocks, {len(idx)} indexes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
