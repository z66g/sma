#!/usr/bin/env python3
"""heatmap.zbbg.kr 캡처 화면(/capture?mode=A|C)을 PNG 로 저장하고 텔레그램 캡션을 만든다.

  python3 tools/heatmap_capture.py --out-dir out --expect 2026-11-27
  → out/heatmap_A.png, out/heatmap_C.png, out/heatmap.json

- A = 일간 변화(스냅샷 기준), C = 스마트머니 흐름(sma sector-flow 기준)
- 화면이 보여 주는 세션이 --expect 와 다르면 그 버전은 stale 로 표시한다 (발송 여부는 워크플로가 결정).
- 시스템 Chrome(channel="chrome")을 먼저 쓰고, 없으면 Playwright 기본 Chromium.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
import time
from datetime import date
from pathlib import Path

from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

TITLES = {"A": "일간 변화", "C": "스마트머니 흐름"}
WD = "월화수목금토일"


def _launch(p):
    try:
        return p.chromium.launch(channel="chrome", args=["--no-sandbox"])
    except PWError:
        return p.chromium.launch(args=["--no-sandbox"])


def capture(base: str, mode: str, out: Path, attempts: int = 3) -> dict:
    last = None
    for i in range(attempts):
        try:
            with sync_playwright() as p:
                b = _launch(p)
                try:
                    pg = b.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=2)
                    pg.goto(f"{base}/capture?mode={mode}&t={int(time.time())}", wait_until="networkidle", timeout=90_000)
                    pg.wait_for_selector('main[data-ready="1"] .tm-leaf', timeout=60_000)
                    pg.wait_for_timeout(1200)  # 폰트·배치 안정화
                    meta = pg.eval_on_selector(
                        "main",
                        "e => ({session: e.dataset.session, bucket: e.dataset.bucket, summary: e.dataset.summary,"
                        " leaves: document.querySelectorAll('.tm-leaf').length,"
                        " scored: [...document.querySelectorAll('.tm-leaf')].filter(x => !/—$/.test(x.getAttribute('aria-label') || '')).length})",
                    )
                    # full_page 캡처는 일부 Chrome 버전에서 절대 위치 타일을 빼먹는다 → 창 높이를 페이지 길이에 맞춰 찍는다
                    h = int(pg.evaluate("document.documentElement.scrollHeight"))
                    pg.set_viewport_size({"width": 1600, "height": max(900, h)})
                    pg.wait_for_timeout(800)
                    pg.screenshot(path=str(out))
                finally:
                    b.close()
            meta["summary"] = json.loads(meta["summary"] or "[]")
            return meta
        except Exception as e:  # noqa: BLE001 — 네트워크·렌더 오류 모두 재시도
            last = e
            print(f"::warning::capture {mode} attempt {i + 1} failed: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"capture {mode} failed: {last}")


MIN_COVERAGE = 0.95   # 값(등락률·점수)이 있는 타일 비율이 이보다 낮으면 보내지 않는다


def caption(mode: str, meta: dict, base: str, note: str = "") -> str:
    s = meta.get("session") or ""
    try:
        d = date.fromisoformat(s)
        day = f"{d:%Y.%m.%d}({WD[d.weekday()]}) 미국장"
    except ValueError:
        day = "세션 미상"
    parts = " · ".join(f"{html.escape(x['name'])} <b>{html.escape(x['value'])}</b>" for x in meta.get("summary", []))
    note = "\n<i>※ 최신 세션 데이터가 아직 반영되지 않았습니다</i>" if meta.get("stale") else ""
    unit = "종목 평균 점수(−1 매도 ~ +1 매수)" if mode == "C" else "시총 가중 등락률"
    head = f"<b>{html.escape(note)}</b>\n" if note else ""
    return (
        f"{head}<b>MONEYFLOW HEATMAP · {TITLES[mode]}</b>\n{day}\n{parts}\n"
        f"<i>{unit}</i>{note}\n<a href=\"{base}\">{html.escape(base.replace('https://', ''))}</a>"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://heatmap.zbbg.kr")
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--modes", default="A,C")
    ap.add_argument("--expect", default="", help="기대 세션 (YYYY-MM-DD) — 다르면 stale")
    ap.add_argument("--note", default="", help="캡션 맨 위에 붙일 한 줄 (예: 정정본)")
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = a.base.rstrip("/")

    result = {}
    for m in [x.strip().upper() for x in a.modes.split(",") if x.strip()]:
        png = out / f"heatmap_{m}.png"
        try:
            meta = capture(base, m, png)
        except RuntimeError as e:
            print(f"::warning::{e}", file=sys.stderr)
            result[m] = {"ok": False}
            continue
        meta["stale"] = bool(a.expect) and meta.get("session") != a.expect
        n = meta.get("leaves", 0)
        meta["coverage"] = round(meta.get("scored", 0) / n, 3) if n else 0.0
        meta["ok"] = n > 0 and meta["coverage"] >= MIN_COVERAGE
        meta["png"] = str(png)
        meta["caption"] = caption(m, meta, base, a.note)
        result[m] = meta
        print(f"{m}: session={meta.get('session')} leaves={n} coverage={meta['coverage']:.0%} stale={meta['stale']}")
        if n and not meta["ok"]:
            print(f"::warning::{m}: 값이 있는 종목 {meta.get('scored')}/{n} — 데이터가 덜 모여 보내지 않음", file=sys.stderr)
    (out / "heatmap.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if any(v.get("ok") for v in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
