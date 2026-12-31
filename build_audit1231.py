#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
"""12/31 정기실사 탭 데이터 (D_AUDIT1231) — 빗썸 KRW ∪ 업비트 KRW 전수.

공지: 빗썸 1656395 = 12/31 17:00 ~ 1/1 03:00 (전체 가상자산) · 업비트 6926 = 12/31 21:00 ~ 1/1 07:00.
입력: audit1231_universe.json · upbit_report_1001.json (build_audit0930_ids.py --event=1231),
      pre_1231.json (measure_pre1231.py — 24h 김프·등락·빗썸 입출금 상태), 지난 실사 실측 audit_*_premium.json
라이브: 빗썸 gw 내부지표 5종 (9/30 탭과 같은 경로), 해외 USDT 무기한 목록 (BSC 탭과 같은 세 거래소)
이력: 점수·갭·과거 실사 = 9/30 탭 스냅샷 data_audit0930.json

후보 조건 (지난 실사 3회 빗썸 김프 5%p↑ 비율, 2026-12-31 분석): ① 해외 무기한 없음 14.5% vs 3.8%
② 24h 평균 김프 상위 10% 17.4 vs 3.6 ③ 과거 실사 5%p↑ 이력 6.6 vs 2.6 (6/30·9/30) ④ 24h +10%↑ 20.7 vs 4.6
→ 해당 개수 0개 2.6% · 1개 9.2% · 2개 이상 22.6% (세 실사 모두 같은 순서)
실행: uv run build_audit1231.py
      uv run build_audit1231.py --results-only  — 실사 뒤 결과 칸만 추가 (실사 전 값은 그대로 둬야 적중을 셀 수 있음)
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import base28_live_sources as live
import build_audit0930 as a0930
import build_base28 as base
from build_bnb28 import inline_json
from build_bsc1208 import fetch_perps, match_perps

DIR = Path(__file__).resolve().parent
PAST = ("0331", "0630", "0930")
PUMP = 5.0  # %p — 튀었다고 보는 기준 (평상시 하루 대조군에서는 빗썸 400여 종 중 2~3종)
RET = 10.0
LOTS = (("", 1), ("1000", 1_000), ("10000", 10_000), ("1000000", 1_000_000), ("1M", 1_000_000))
RESULTS = (("1231", "premium", "bithumb", "a1231_bt"), ("1231", "premium", "upbit", "a1231_up"),
           ("1231", "futures_premium", "bithumb", "rev1231_bt"), ("1231", "futures_premium", "upbit", "rev1231_up"))
PERP_NAME = {"PROS": "PHAROS", "MET2": "MET", "META2": "META", "UP2": "UP", "MEME2": "MEME"}  # 국내 심볼 ≠ 해외 무기한


def past_pumps() -> dict[str, tuple[float, str]]:
    """과거 실사 중 빗썸·업비트 어느 쪽이든 5%p↑ → (최대 Δ, "9/30 빗썸 +38.6")."""
    out: dict[str, tuple[float, str]] = {}
    for ev in PAST:
        for r in json.loads((DIR / f"audit_{ev}_premium.json").read_text()):
            if r.get("delta", 0) >= PUMP and r["delta"] > out.get(r["coin"], (0.0, ""))[0]:
                name = "빗썸" if r["exchange"] == "bithumb" else "업비트"
                out[r["coin"]] = (r["delta"], f"{int(ev[:2])}/{ev[2:]} {name} +{r['delta']:.0f}%p")
    return out


def add_conditions(rows: list[dict], pre: dict, pumps: dict) -> None:
    """24h 평균 김프 상위 10% 는 빗썸에서 측정된 코인끼리 비교 (업비트에만 있는 코인도 같은 기준값)."""
    vals = sorted(v["base"] for v in pre["bithumb"].values() if "base" in v and not v["guard"])
    cut = vals[int(len(vals) * 0.9)]
    for r in rows:
        ex, sym = ("bithumb", r["coin"]) if r["on_bithumb"] else ("upbit", r["upbit_symbol"])
        p = pre[ex].get(sym, {})
        hist = max(pumps.get(r["coin"], (0.0, "")), pumps.get(str(r["upbit_symbol"]), (0.0, "")))
        cond = []
        if r["perp_n"] == 0:
            cond.append("해외 선물 없음")
        if "base" in p and not p["guard"] and p["base"] >= cut:
            cond.append(f"24h 평균 김프 {p['base']:+.1f}% (상위 10%)")
        if hist[0]:
            cond.append(hist[1])
        if (p.get("ret24") or 0) >= RET:
            cond.append(f"24h {p['ret24']:+.0f}%")
        r.update({"cond_n": len(cond), "cond": " · ".join(cond), "base24": p.get("base"), "kimp_now": p.get("kimp"),
                  "ret24": p.get("ret24"), "vr24": p.get("vr24"), "guard": p.get("guard"),
                  "past_max": hist[0] or None, "past_lab": hist[1].rsplit(" ", 1)[0], "bt_dep": p.get("dep"), "bt_warn": p.get("warn")})
    print(f"평균 김프 상위 10% 기준: {cut:+.2f}% 이상 ({len(vals)}종 중)")


def build_rows() -> list[dict]:
    universe = json.loads((DIR / "audit1231_universe.json").read_text())
    upbit_qty = json.loads((DIR / "upbit_report_1001.json").read_text())
    pre = json.loads((DIR / "pre_1231.json").read_text())
    history = {r["coin"]: r for r in json.loads((DIR / "data_audit0930.json").read_text())}
    meas, perps = a0930.load_measurements(), fetch_perps()
    states = live.fetch_coin_states([u["coin"] for u in universe if u["on_bithumb"]])
    tickers, fx = live.fetch_observer_tickers(), live.fetch_fx_usd_krw()

    # 같은 코인이 거래소마다 심볼만 다른 경우 (빗썸 MET = 업비트 MET2 등) 한 행으로 합친다
    by_coin = {u["coin"]: u for u in universe}
    bithumb_by_gid = {u["gecko_id"]: u["coin"] for u in universe if u["on_bithumb"] and u["gecko_id"]}
    alias = {bithumb_by_gid[u["gecko_id"]]: u["coin"] for u in universe
             if u["on_upbit"] and not u["on_bithumb"] and u["gecko_id"] in bithumb_by_gid}

    def one(u: dict) -> dict:
        coin = u["coin"]
        up_sym = alias.get(coin, coin if u["on_upbit"] else None)
        row = a0930.empty_row(u) | {"on_upbit": up_sym is not None, "upbit_symbol": up_sym,
                                    "history_note": "9/30 탭 이력 없음 (그 뒤 상장)"}
        if coin in history:
            row |= {k: history[coin].get(k) for k in a0930.HISTORY} | {"history_note": "점수·갭·과거 실사는 9/30 탭 이력"}
        a0930.fill_results(row, meas, coin, up_sym)
        if u["on_bithumb"]:
            try:
                a0930.fill_bithumb(row, u, states[coin][0], tickers.get(states[coin][0]), fx)
            except (live.LiveSourceError, base.BuildError, KeyError, ValueError, OverflowError) as e:
                row["source_errors"] = str(e)
        if up_sym in upbit_qty:
            row["upbit_qty"] = qty = upbit_qty[up_sym]
            if u["circulating_supply"]:
                row["upbit_ratio"] = qty / u["circulating_supply"]
            if by_coin[up_sym]["price_krw_upbit"]:
                row["upbit_value"] = round(qty * by_coin[up_sym]["price_krw_upbit"])
        if not u["on_bithumb"] and u["mc_usd"]:  # 업비트 전용도 시총은 보여 줌
            row |= {"mc": u["mc_usd"], "mc_fmt": base.fmt_mc(u["mc_usd"]), "mc_as_of": u["cg_last_updated"]}
        # 같은 코인인지는 CoinGecko 달러가로 (국내가는 막힌 고김프면 어긋남), 없으면 국내가
        krw = u["price_krw_bithumb"] or u["price_krw_upbit"]
        usd = u["mc_usd"] / u["circulating_supply"] if u["mc_usd"] and u["circulating_supply"] else krw and krw / fx
        row |= {"perp_n": None, "perp_ex": "", "perp_note": "가격 없음 — 해외 선물 대조 못 함"}
        if usd:
            found, notes = match_perps(PERP_NAME.get(coin, coin), usd, perps, LOTS)
            row |= {"perp_n": len(found), "perp_ex": "·".join(found),
                    "perp_note": " · ".join(notes) or "바이낸스·바이비트·Gate 에 USDT 무기한 없음"}
            ratios = [float(m) for m in re.findall(r"빗썸가가 ([\d.]+)배", str(row["perp_note"]))]
            if not found and any(0.5 <= x <= 2 for x in ratios):  # 급락·막힌 코인은 같은 코인인데도 20%+ 어긋남 → 없음이라고 하지 않음
                row["perp_n"] = None
        return row

    targets = [u for u in universe if not u["stable"] and u["coin"] not in alias.values()]
    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(one, targets))
    add_conditions(rows, pre, past_pumps())
    a0930.validate(rows)
    return rows


def add_results(rows: list[dict]) -> list[dict]:
    meas = a0930.load_measurements(RESULTS)
    for r in rows:
        a0930.fill_results(r, meas, r["coin"], r["upbit_symbol"], RESULTS)
    a0930.validate(rows)
    ok = [r for r in rows if r["a1231_bt"] is not None]
    for name, hit in (("0개", lambda n: n == 0), ("1개", lambda n: n == 1), ("2개 이상", lambda n: n >= 2)):
        s = [r for r in ok if hit(r["cond_n"])]
        print(f"  조건 {name}: {sum(r['a1231_bt'] >= PUMP for r in s)}/{len(s)}")
    return rows


def main() -> None:
    if "--results-only" in sys.argv:
        rows = add_results(json.loads((DIR / "data_audit1231.json").read_text()))
    else:
        rows = build_rows()
    (DIR / "data_audit1231.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n")
    html = (DIR / "index.html").read_text(encoding="utf-8")
    head, tail = html.split("\nconst D_AUDIT1231=", 1) if "\nconst D_AUDIT1231=" in html else html.split("\nconst D_AUDIT0930=", 1)
    rest = tail.split("\n", 1)[1] if "\nconst D_AUDIT1231=" in html else "const D_AUDIT0930=" + tail
    (DIR / "index.html").write_text(f"{head}\nconst D_AUDIT1231={inline_json(rows)};\n{rest}", encoding="utf-8")
    st: dict[str, int] = {}
    for r in rows:
        st[str(r["live_status"])] = st.get(str(r["live_status"]), 0) + 1
    print(f"D_AUDIT1231 {len(rows)}종 · {st} · 조건 수 {[(n, sum(r['cond_n'] == n for r in rows)) for n in range(5)]}")
    print("대조 제외:", [(r["coin"], r["perp_note"]) for r in rows if "제외" in str(r["perp_note"]) and r["perp_n"] == 0])
    for r in sorted((r for r in rows if r["cond_n"] >= 2), key=lambda r: (-r["cond_n"], -(r["base24"] or -99))):
        print(f"  {r['cond_n']} {r['coin']:<8} {r['kor_name']} · MC {r['mc_fmt']} · 내부 {r['iv_fmt']} · 입금 {r['bt_dep']}{' · 유의' if r['bt_warn'] else ''} · {r['cond']}")
    for r in rows:
        if r["on_bithumb"] and r["live_status"] == "missing":
            print(f"  {r['coin']}: {r['source_errors']}")


if __name__ == "__main__":
    main()
