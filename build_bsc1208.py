#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
"""12/8 빗썸 BNB Smart Chain 33종 입출금 중지 대비 탭 데이터 (D_BSC1208).

공지 1656031: 2026-12-08(화) 09:00 KST 중지 · 11:30 노드 업그레이드 · 재개 시점 미정.
지난 두 번과 같은 형식 — 4/28 (공지 1652724, 09:00~17:10) · 8/25 (공지 1654569, 09:00~16:00).

현재 지표: 빗썸 내부지표 (내부 유통량·전일 대비 변화율·24h 순입금·보유자·상위 10명 보유/거래비중)
          + CoinGecko 시총 — build_bnb28.fetch_current 재사용
이력: 점수·갭·과거 실사 = 9/30 탭 스냅샷 data_audit0930.json (없으면 8/25 탭 data_bnb28.json)
지난 BSC 중지 실측: audit_{0428,0825}_{premium,futures_premium}.json (measure_audit0630.py --event=0428 …),
          그 이벤트 공지 대상이었던 코인만 채움 (data_D_{0428,0825}.json)
해외 선물: 바이낸스·바이비트·Gate 에서 지금 거래 중인 USDT 무기한 (9/30 분석과 같은 세 곳),
          빗썸가와 PARITY 안인 것만 같은 코인으로 인정
How to run: uv run build_bsc1208.py
"""
import json
import math
import re
from pathlib import Path
from typing import Any

import base28_live_sources as live
import build_base28 as base
import build_bnb28 as bnb

DIR = Path(__file__).resolve().parent
# 공지 순서 그대로 (심볼, 공지 한글명, CoinGecko ID). ID 는 2026-12-04 빗썸 KRW가 ÷ (CoinGecko USD × 빗썸 환율)
# 0.99~1.02 + CoinGecko BSC 컨트랙트로 확인. 예외: PUMPBTC 1.77 — CoinGecko 시세에 Pump.fun PUMP 티커
# (Hotcoin·Phemex 등 $0.0026)가 섞여서. 같은 BSC 컨트랙트(0xb7c0…) PancakeSwap $0.0043 ≈ 빗썸이라 김프 아님.
# MONKY·PURSE 는 거래지원종료라 빗썸 시세 없음 (8/25 검증 ID).
PARITY = (0.8, 1.25)
ASSETS = (
    ("AEON", "이온", "aeon-3"), ("ASTER", "아스터", "aster-2"), ("AT", "아프로", "apro"),
    ("BANK", "로렌조프로토콜", "lorenzo-protocol"), ("BB", "바운스빗", "bouncebit"),
    ("BNB", "비앤비", "binancecoin"), ("BR", "베드록", "bedrock-token"), ("BSB", "블록스트리트", "block-street"),
    ("BTW", "비트웨이", "bitway"), ("C98", "코인98", "coin98"), ("CAKE", "팬케이크스왑", "pancakeswap-token"),
    ("COOKIE", "쿠키다오", "cookie"), ("CYS", "싸이식", "cysic"), ("DEBIT", "텔러파이낸스", "teller"),
    ("DNA", "네오소울", "neosoul"), ("EDU", "오픈캠퍼스", "edu-coin"), ("FLOKI", "플로키", "floki"),
    ("GMT", "스테픈", "stepn"), ("IOST", "이오스트", "iostoken"), ("LISTA", "리스타다오", "lista"),
    ("MONKY", "와이즈멍키", "wise-monkey"), ("PARTI", "파티클네트워크", "particle-network"),
    ("PUMPBTC", "펌프", "pumpbtc-2"), ("PURSE", "펄스토큰", "pundi-x-purse"), ("Q", "쿼크에이아이", "quack-ai"),
    ("SFP", "세이프팔", "safepal"), ("SOLV", "솔브프로토콜", "solv-protocol"), ("THE", "테나", "thena"),
    ("UB", "유니베이스", "unibase"), ("USD1", "월드리버티파이낸셜유에스디", "usd1-wlfi"),
    ("XTER", "엑스테리오", "xterio"), ("XVS", "비너스", "venus"), ("ZEST", "제스트프로토콜", "zest-protocol"),
)
SYMBOLS = [s for s, _, _ in ASSETS]
KOR = {s: k for s, k, _ in ASSETS}
GECKO = {s: g for s, _, g in ASSETS}
# 3/31 실사 최대김프(audit_0331)·5/28 열은 BSC 탭에서 숨김 (.nonaud) → 가져오지 않음
HISTORY = ("score", "has_gap", "gap_days", "avg_gap", "max_gap", "prev_0930", "prev_max")
PAST = ("0428", "0825")
# 김프 Δ 열(bsc0428…) · 역현선 열(revbsc0428…, rev 로 시작해야 표에서 첫 클릭 = 벌어진 순) 접미사 → measure 결과 키
KIMP = {"": "delta", "_max": "max_prem", "_time": "max_time", "_src": "source", "_pre": "pre_delta",
        "_pre_time": "pre_time"}
REV = {"": "rev_delta", "_min": "min_prem", "_time": "min_time", "_src": "source"}
# 해외 USDT 무기한 — 거래소 키 → 표 약칭. 1000FLOKI 처럼 묶음 티커는 가격 ÷ 배수
PERP_EX = {"binance": "바낸", "bybit": "바빗", "gate": "게이트"}
LOTS = (("", 1), ("1000", 1_000))  # measure_audit0630 과 같음 — 33종 중 묶음 티커는 1000FLOKI 뿐 (2026-12-04)

type Row = dict[str, str | int | float | bool | None]


def empty_row(sym: str) -> Row:
    return {
        "coin": sym, "kor_name": KOR[sym], "gecko_id": GECKO[sym], "score": None, "mc": None, "mc_fmt": "—",
        "has_gap": None, "gap_days": None, "avg_gap": None, "max_gap": None,
        "internal_value": None, "iv_fmt": "—", "cum_deposit": None, "net_deposit": None, "dep_change": None,
        "perp_n": None, "perp_ex": "", "perp_note": "빗썸가·환율 없음 — 해외 선물 대조 못 함",
        "holders": None, "hold_pct": None, "trade_pct": None, "iv_mc_ratio": None, "bithumb_ratio": None,
        "prev_0930": None, "prev_max": None,
        **{f"bsc{ev}{suf}": None for ev in PAST for suf in KIMP},
        **{f"revbsc{ev}{suf}": None for ev in PAST for suf in REV},
        "bithumb_code": None, "price_krw": None, "as_of": None, "mc_as_of": None, "bithumb_as_of": None,
        "live_status": "missing", "source_provenance": None, "source_errors": "", "data_note": None,
        "history_note": "점수·갭·과거 실사 이력 없음",
    }


def load_history() -> dict[str, Row]:
    hist: dict[str, Row] = {}
    # 9/30 탭이 우선 (뒤에서 덮음) — 8/25 탭은 9/30 탭에 없는 거래지원종료·스테이블 (MONKY·PURSE·USD1) 용
    for name, label in (("data_bnb28.json", "8/25 BNB 탭"), ("data_audit0930.json", "9/30 탭 (9/29 스냅샷)")):
        for r in json.loads((DIR / name).read_text()):
            h = {k: r.get(k) for k in HISTORY}
            if any(v is not None for v in h.values()):
                hist[r["coin"]] = h | {"history_note": f"점수·갭·과거 실사 = {label}"}
    return hist


def load_past() -> dict[tuple[str, str], dict]:
    """(이벤트, 코인) → {"bsc": 김프 측정, "revbsc": 역현선 측정}. 그 이벤트 공지 대상 코인만."""
    out: dict[tuple[str, str], dict] = {}
    for ev in PAST:
        members = {r["coin"] for r in json.loads((DIR / f"data_D_{ev}.json").read_text())}
        for key, kind, flag in (("bsc", "premium", ""), ("revbsc", "futures_premium", " --futures")):
            path = DIR / f"audit_{ev}_{kind}.json"
            if not path.exists():
                raise SystemExit(f"{path.name} 없음 — uv run measure_audit0630.py --event={ev}{flag}")
            for r in json.loads(path.read_text()):
                if r["exchange"] == "bithumb" and r["coin"] in members:
                    out.setdefault((ev, r["coin"]), {})[key] = r
    return out


def fetch_perps() -> dict[str, dict[str, float]]:
    """거래소 → {기초 티커: USDT 가격}, 거래 중인 USDT 무기한만 (각 거래소 공식 docs 2026-12-04 확인)."""
    get: Any = live.fetch_json  # JSON 응답을 그대로 인덱싱 — 키 누락·형식 오류는 아래 except 로
    try:
        info = get("https://fapi.binance.com/fapi/v1/exchangeInfo", "Binance exchangeInfo")
        base_of = {s["symbol"]: s["baseAsset"] for s in info["symbols"]  # TRADIFI_PERPETUAL(주식)·SETTLING(폐지) 제외
                   if s["contractType"] == "PERPETUAL" and s["status"] == "TRADING" and s["quoteAsset"] == "USDT"}
        marks = get("https://fapi.binance.com/fapi/v1/premiumIndex", "Binance premiumIndex")
        bybit = get("https://api.bybit.com/v5/market/tickers?category=linear", "Bybit linear tickers")
        if bybit["retCode"] != 0:
            raise ValueError(f"Bybit retCode={bybit['retCode']}")
        gate = get("https://api.gateio.ws/api/v4/futures/usdt/contracts", "Gate USDT contracts")
        return {  # 가격이 빈 문자열(상장 전)이면 0 → 대조 못 함으로 툴팁에 남김
            "binance": {base_of[m["symbol"]]: float(m["markPrice"] or 0) for m in marks if m["symbol"] in base_of},
            # XXXUSDT 만 — 만기물 BTCUSDT-26DEC26·USDC 무기한 XXXPERP 제외
            "bybit": {t["symbol"][:-4]: float(t["lastPrice"] or 0) for t in bybit["result"]["list"]
                      if t["symbol"].endswith("USDT")},
            "gate": {c["name"][:-5]: float(c["last_price"] or 0) for c in gate
                     if c["name"].endswith("_USDT") and c["status"] == "trading" and not c["in_delisting"]},
        }
    except (live.LiveSourceError, KeyError, TypeError, ValueError) as exc:
        # 한 곳이라도 못 받으면 "없음"이 거짓이 됨 → 표를 덮지 않고 멈춤
        raise SystemExit(f"해외 무기한 목록 실패 — {exc}") from exc


def match_perps(sym: str, usd: float, perps: dict[str, dict[str, float]],
                lots: tuple[tuple[str, int], ...] = LOTS) -> tuple[list[str], list[str]]:
    """빗썸 USD 가격과 맞는 무기한 → (거래소 약칭, 툴팁 메모). 가격이 PARITY 밖이면 같은 티커의 다른 코인."""
    found: list[str] = []
    notes: list[str] = []
    for ex, short in PERP_EX.items():
        for prefix, lot in lots:
            price = perps[ex].get(prefix + sym)
            if price is None:
                continue
            if price <= 0:  # 계약은 있는데 가격이 비어 같은 코인인지 못 가림 → 툴팁에 남김
                notes.append(f"{short} {prefix}{sym} 가격 없음 — 대조 못 함")
                continue
            ratio = usd / (price / lot)
            if PARITY[0] <= ratio <= PARITY[1]:
                found.append(short)
                notes.append(f"{short} {prefix}{sym}")
                break
            notes.append(f"{short} {prefix}{sym} 제외 (빗썸가가 {ratio:.2f}배 — 다른 코인)")
    return found, notes


def apply_metric(row: Row, metric: live.LiveMetric, fx: float) -> None:
    if metric.market_cap_usd > 0 and metric.circulating_supply > 0:
        bnb.apply_live(row, metric, fx)
        row["data_note"] = (f"{metric.bithumb_timestamp} KST 빗썸 내부지표 + {metric.coingecko_updated_at} "
                            f"CoinGecko 시총. {row['history_note']}")
        ratio = metric.price_krw / (metric.market_cap_usd / metric.circulating_supply * fx)
        if not PARITY[0] <= ratio <= PARITY[1]:  # ID 오매핑 또는 CoinGecko 시세 오염
            row["data_note"] += f" ⚠ 빗썸가가 CoinGecko가의 {ratio:.2f}배 — 시총·빗썸가치/MC 신뢰 낮음"
        return
    # BB: CoinGecko 시총·유통량이 0 → 빗썸 지표만 채우고 시총 파생값(빗썸비중·빗썸가치/MC)은 비움
    iv = round(metric.accumulation_deposit_amt * metric.price_krw)
    row.update({
        "internal_value": iv, "iv_fmt": base.fmt_krw(iv), "cum_deposit": round(metric.accumulation_deposit_amt),
        "net_deposit": metric.purity_deposit, "holders": metric.number_of_holders,
        "hold_pct": metric.holding_percentage, "trade_pct": metric.trading_percentage,
        "bithumb_code": metric.coin_type, "price_krw": metric.price_krw,
        "as_of": metric.bithumb_timestamp[:10], "bithumb_as_of": metric.bithumb_timestamp,
        "live_status": "partial", "source_provenance": metric.source_note,
        "data_note": f"CoinGecko 시총·유통량 0 — 빗썸비중·빗썸가치/MC 비움. {metric.bithumb_timestamp} KST 빗썸 내부지표",
    })


def build_rows(fetched: bnb.FetchResult, history: dict[str, Row], past: dict,
               perps: dict[str, dict[str, float]]) -> list[Row]:
    rows: list[Row] = []
    for sym in SYMBOLS:
        row = empty_row(sym) | history.get(sym, {})
        for ev in PAST:
            for key, cols in (("bsc", KIMP), ("revbsc", REV)):
                m = past.get((ev, sym), {}).get(key, {})
                if "delta" in m:
                    row.update({f"{key}{ev}{suf}": m.get(src) for suf, src in cols.items()})
        metric, susp, fx = fetched.metrics.get(sym), (fetched.suspended or {}).get(sym), fetched.fx_usd_krw
        try:
            if metric is not None and fx is not None:
                apply_metric(row, metric, fx)
            elif susp is not None and fx is not None:
                bnb.apply_suspended(row, susp, fx)  # MONKY·PURSE: 거래지원종료 (출금 전용)
            else:
                row["source_errors"] = fetched.errors.get(sym, "현재 지표 없음")
        except (live.LiveSourceError, base.BuildError, OverflowError, ValueError) as exc:
            row["source_errors"] = str(exc)
        row["dep_change"] = (fetched.deposit_change or {}).get(sym)
        price = row["price_krw"]  # 빗썸 KRW 시세 (MONKY·PURSE 는 CoinGecko USD×환율)
        if isinstance(price, (int, float)) and price > 0 and fx:
            found, notes = match_perps(sym, price / fx, perps)
            row.update({"perp_n": len(found), "perp_ex": "·".join(found),
                        "perp_note": " · ".join(notes) or "바이낸스·바이비트·Gate 에 USDT 무기한 없음"})
        rows.append(row)
    validate(rows)
    return rows


def validate(rows: list[Row]) -> None:
    if [r["coin"] for r in rows] != SYMBOLS or len(set(SYMBOLS)) != 33:
        raise SystemExit("공지 1656031 의 33종 순서·개수와 다름")
    schema = set(rows[0])
    for r in rows:
        if set(r) != schema:
            raise SystemExit(f"{r['coin']}: 행 스키마 불일치")
        if any(isinstance(v, float) and not math.isfinite(v) for v in r.values()):
            raise SystemExit(f"{r['coin']}: 유한하지 않은 숫자")


def embed(html: str, rows: list[Row]) -> str:
    new = f"const D_BSC1208={bnb.inline_json(rows)};"
    out, n = re.subn(r"const D_BSC1208=\[.*?\];", lambda _: new, html, count=1)
    if n != 1:
        raise SystemExit("index.html 에 const D_BSC1208=[...]; 자리가 없음")
    return out


def main() -> None:
    history, past, perps = load_history(), load_past(), fetch_perps()
    rows = build_rows(bnb.fetch_current(SYMBOLS, GECKO), history, past, perps)
    (DIR / "data_bsc1208.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    index = DIR / "index.html"
    index.write_text(embed(index.read_text(encoding="utf-8"), rows), encoding="utf-8")
    status = {s: sum(r["live_status"] == s for r in rows) for s in ("complete", "partial", "missing")}
    print(f"BSC 12/8 {len(rows)}종 저장 · 현재 지표 {status} · 변화율 {sum(r['dep_change'] is not None for r in rows)}종")
    print(f"  해외 선물 없음: {[r['coin'] for r in rows if r['perp_n'] == 0]} · 대조 못 함: "
          f"{[r['coin'] for r in rows if r['perp_n'] is None]}")
    for r in rows:
        if "제외" in str(r["perp_note"]):
            print(f"  {r['coin']}: {r['perp_note']}")
    for r in rows:
        if r["live_status"] != "complete":
            print(f"  {r['coin']}: {r['live_status']} — {r['source_errors'] or r['data_note']}")


if __name__ == "__main__":
    main()
