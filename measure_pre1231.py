#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
"""12/31 정기실사 직전 지표 — 지금부터 24시간 (빗썸 전 종목 + 업비트에만 있는 코인).

지난 실사 3회(3/31·6/30·9/30)에서 실사 중 김프 5%p↑ 코인을 골라낸 값만 잰다 (.oh-no/analysis 2026-12-31):
- base = 24h 평균 김프 (1시간봉 종가, 해외 현물 바이낸스 → Gate → 바이비트, 환율 = 같은 거래소 USDT/KRW)
- ret24 = 24h 국내 가격 변화, vr24 = 24h 거래대금 ÷ 그 전 6일 하루 평균
- kimp = 마지막 1시간봉 김프
- dep/wd = 빗썸 공개 입출금 상태 (망 하나라도 열려 있으면 열림), warn = 빗썸 거래유의 지정
±15% 넘는 base 는 동명이인·이미 막힌 고김프라 값은 두고 guard 로 표시.
출력: pre_1231.json {거래소: {코인: {...}}}, 실행: uv run measure_pre1231.py (약 1분)
"""
import datetime as dt
import json
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from build_audit0930_ids import get, krw_markets
from measure_audit0630 import MAX_TICK, tick_ratio

DIR = Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))
H = 3600
NOW = dt.datetime.now(KST)
END = int(NOW.timestamp()) // H * H + H  # 진행 중인 봉까지
START = END - 24 * H
MAX_BASE = 15.0


def domestic(ex: str, sym: str) -> dict[int, tuple[float, float]]:
    """시간봉 시작 → (종가, 거래대금). 200봉 ≈ 8일."""
    to = dt.datetime.fromtimestamp(END, KST)
    stamp = to.strftime("%Y-%m-%d %H:%M:%S") if ex == "bithumb" else to.isoformat()
    rows = get(f"https://api.{ex}.com/v1/candles/minutes/60?market=KRW-{sym}&to={quote(stamp)}&count=200")
    if not isinstance(rows, list):
        return {}
    return {int(dt.datetime.fromisoformat(r["candle_date_time_utc"]).replace(tzinfo=dt.UTC).timestamp()):
            (float(r["trade_price"]), float(r["candle_acc_trade_price"])) for r in rows}


def overseas(sym: str) -> tuple[str, dict[int, float]] | None:
    urls = (("binance", f"https://api.binance.com/api/v3/klines?symbol={sym}USDT&interval=1h&startTime={START * 1000}&limit=30"),
            ("gate", f"https://api.gateio.ws/api/v4/spot/candlesticks?currency_pair={sym}_USDT&interval=1h&from={START}&to={END}"),
            ("bybit", f"https://api.bybit.com/v5/market/kline?category=spot&symbol={sym}USDT&interval=60&start={START * 1000}&limit=30"))
    for src, url in urls:
        try:
            j = get(url)
        except urllib.error.HTTPError as e:
            if e.code == 400:  # 없는 페어
                continue
            raise
        if src == "bybit":
            j = j["result"]["list"] if j.get("retCode") == 0 else []
        close = 2 if src == "gate" else 4
        px = {int(k[0]) // (1 if src == "gate" else 1000): float(k[close]) for k in j}
        if len(px) >= 12:  # 바이낸스 거래중지(BREAK) 페어는 옛 봉만 와서 0~몇 개
            return src, px
    return None


def main() -> None:
    markets = {ex: sorted(set(krw_markets(f"https://api.{ex}.com")) - {"USDT"}) for ex in ("bithumb", "upbit")}
    markets["upbit"] = [s for s in markets["upbit"] if s not in markets["bithumb"]]  # 후보 조건은 빗썸 실측으로만 검증됨
    status: dict[str, list[tuple[int, int]]] = {}
    for x in get("https://api.bithumb.com/public/assetsstatus/multichain/ALL")["data"]:
        status.setdefault(x["currency"], []).append((x["deposit_status"], x["withdrawal_status"]))
    syms = sorted(set(markets["bithumb"]) | set(markets["upbit"]))
    warn = {m["market"][4:] for m in get("https://api.bithumb.com/v1/market/all?isDetails=true")
            if m["market"].startswith("KRW-") and m.get("market_warning") == "CAUTION"}

    def home(ex: str, s: str) -> tuple[str, dict]:  # 줄마다 쉬어 초당 약 15회, 업비트는 몇 종뿐 — 같은 IP 의 운영 봇 한도 보호
        try:
            return s, domestic(ex, s)
        except (urllib.error.URLError, TimeoutError, KeyError) as e:
            print(f"  {ex} {s}: {e}")
            return s, {}
        finally:
            time.sleep(0.12)

    def world(s: str):
        try:
            return s, overseas(s)
        except (urllib.error.URLError, TimeoutError, KeyError) as e:
            print(f"  해외 {s}: {e}")
            return s, None

    with ThreadPoolExecutor(4) as bt, ThreadPoolExecutor(1) as up, ThreadPoolExecutor(8) as world_pool:
        jobs = {ex: pool.map(home, [ex] * (len(markets[ex]) + 1), ["USDT", *markets[ex]])
                for ex, pool in (("bithumb", bt), ("upbit", up))}
        glob = dict(world_pool.map(world, syms))
        dom = {ex: dict(j) for ex, j in jobs.items()}

    result = {"at": NOW.strftime("%Y-%m-%d %H:%M"), "bithumb": {}, "upbit": {}}
    for ex, coins in markets.items():
        fx = {h: v[0] for h, v in dom[ex]["USDT"].items()}
        for s in coins:
            d = dom[ex].get(s) or {}
            day = sorted(h for h in d if START <= h < END)
            if not day:
                continue
            if (tick := tick_ratio({h: v[0] for h, v in d.items()})) > MAX_TICK:  # BTT: 호가 한 칸 = 20% → 김프·등락이 허수
                result[ex][s] = {"tick": round(tick * 100, 1)} | ({"warn": s in warn} if ex == "bithumb" else {})
                if ex == "bithumb" and s in status:
                    result[ex][s]["dep"] = int(any(a for a, _ in status[s]))
                continue
            before = [h for h in d if h < START]
            row = {"ret24": round((d[day[-1]][0] / d[max(before)][0] - 1) * 100, 2) if before else None}
            v24, v6 = sum(d[h][1] for h in day), sum(d[h][1] for h in d if START - 6 * 24 * H <= h < START) / 6
            row |= {"v24": round(v24), "vr24": round(v24 / v6, 2) if v6 > 0 and min(d) <= START - 6 * 24 * H + 3 * H else None}
            if glob.get(s):
                src, px = glob[s]
                prem = {h: d[h][0] / (px[h] * fx[h]) * 100 - 100 for h in day if h in px and h in fx}
                if len(prem) >= max(6, 0.7 * len(day)):
                    base = sum(prem.values()) / len(prem)
                    row |= {"src": src, "base": round(base, 2), "kimp": round(prem[max(prem)], 2), "max24": round(max(prem.values()), 2),
                            "guard": abs(base) > MAX_BASE}
            if ex == "bithumb":
                row["warn"] = s in warn
            if ex == "bithumb" and s in status:
                row |= {"dep": int(any(a for a, _ in status[s])), "wd": int(any(b for _, b in status[s]))}
            result[ex][s] = row
    (DIR / "pre_1231.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    for ex in markets:
        r = result[ex]
        ok = {s: v for s, v in r.items() if "base" in v and not v["guard"]}
        print(f"{ex}: {len(r)}종 · 김프 측정 {len(ok)} · 가드 {[s + format(v['base'], '+.0f') for s, v in r.items() if v.get('guard')]}")
        print("  평균김프 상위", [(s, v["base"], v["src"]) for s, v in sorted(ok.items(), key=lambda x: -x[1]["base"])[:15]])
        print("  24h 상승 상위", [(s, v["ret24"]) for s, v in sorted(r.items(), key=lambda x: -(x[1].get("ret24") or -99))[:15]])
        print("  호가단위 왜곡 제외", {s: v["tick"] for s, v in r.items() if "tick" in v})


if __name__ == "__main__":
    main()
