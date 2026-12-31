import json
import re
import subprocess
from pathlib import Path

import pytest

import base28_live_sources as live
import build_bnb28
import build_bsc1208 as bsc

INDEX = Path(__file__).resolve().parents[1] / "index.html"
FX = 1400.0
# 빗썸 공지 1656031 대상 33종, 공지 순서
NOTICE = ("AEON ASTER AT BANK BB BNB BR BSB BTW C98 CAKE COOKIE CYS DEBIT DNA EDU FLOKI GMT IOST LISTA MONKY "
          "PARTI PUMPBTC PURSE Q SFP SOLV THE UB USD1 XTER XVS ZEST").split()


def metric(i: int, mc: float = 5_000_000.0, circ: float = 1_000_000.0, parity: float = 1.0) -> live.LiveMetric:
    return live.LiveMetric(
        coin_type=f"C{i:04d}", market_cap_usd=mc, circulating_supply=circ,
        price_krw=(mc / circ * FX if circ else 7000.0) * parity, accumulation_deposit_amt=10_000.0 + i,
        purity_deposit=-5, number_of_holders=1000 + i, holding_percentage=20, trading_percentage=40,
        bithumb_timestamp="2026-12-04 12:00:30", coingecko_updated_at="2026-12-04T03:06:58.000Z", source_note="fake",
    )


def fetched() -> build_bnb28.FetchResult:
    metrics = {s: metric(i) for i, s in enumerate(bsc.SYMBOLS) if s not in ("MONKY", "PURSE")}
    metrics["BB"] = metric(99, mc=0.0, circ=0.0)  # CoinGecko 시총·유통량 0 (2026-12-04 실제)
    metrics["PUMPBTC"] = metric(98, parity=1.77)  # CoinGecko 시세 오염
    suspended = {"MONKY": build_bnb28.SuspendedData(
        coin_type="C1013", market_cap_usd=206_134.0, circulating_supply=8.5e12, price_usd=2.4e-08,
        accumulation_deposit_amt=4.4e10, purity_deposit=0, number_of_holders=24_000, holding_percentage=11,
        bithumb_timestamp="2026-12-04 12:00:30", coingecko_updated_at="2026-12-04T03:06:58.000Z")}
    return build_bnb28.FetchResult(metrics, FX, {"PURSE": "빗썸 내부지표 실패"}, "2026-12-04T12:10:00+09:00",
                                   suspended, {"BNB": 0.03, "CAKE": -6.5})


# metric() 기본 빗썸가 = 7000원 = $5 (FX 1400)
PERPS = {"binance": {"BNB": 5.1, "1000BNB": 5100.0, "1000FLOKI": 4950.0},
         "bybit": {"BNB": 9.0, "FLOKI": 0.004, "1000FLOKI": 5000.0}, "gate": {"BNB": 0.0}}


def test_assets_match_notice_order_and_ids_are_unique() -> None:
    assert bsc.SYMBOLS == NOTICE
    assert len(set(bsc.GECKO.values())) == 33
    assert bsc.KOR["Q"] == "쿼크에이아이" and bsc.KOR["DNA"] == "네오소울"


def test_rows_cover_complete_partial_suspended_and_missing_paths() -> None:
    history = {"BNB": {k: None for k in bsc.HISTORY} | {"score": 50, "history_note": "점수·갭·과거 실사 = 9/30 탭"}}
    past = {("0825", "BNB"): {
        "bsc": {"exchange": "bithumb", "coin": "BNB", "source": "binance", "delta": 3.2, "max_prem": 4.0,
                "max_time": "08-25 10:00", "pre_delta": 1.0, "pre_time": "08-25 08:00"},
        "revbsc": {"exchange": "bithumb", "coin": "BNB", "source": "binance_perp", "delta": 0.5, "rev_delta": -4.1,
                   "min_prem": -3.5, "min_time": "08-25 11:15"}},
        ("0428", "BNB"): {"bsc": {"exchange": "bithumb", "coin": "BNB", "err": "해외 기준가 없음"}}}

    rows = bsc.build_rows(fetched(), history, past, PERPS)
    by = {r["coin"]: r for r in rows}

    assert [r["coin"] for r in rows] == NOTICE
    assert len({frozenset(r) for r in rows}) == 1  # 모든 행 같은 칸
    bnb = by["BNB"]
    assert bnb["live_status"] == "complete" and bnb["score"] == 50 and bnb["dep_change"] == 0.03
    assert bnb["bsc0825"] == 3.2 and bnb["bsc0825_src"] == "binance" and bnb["bsc0825_pre"] == 1.0
    assert bnb["revbsc0825"] == -4.1 and bnb["revbsc0825_min"] == -3.5 and bnb["revbsc0825_src"] == "binance_perp"
    assert bnb["bsc0428"] is None  # 측정 실패 → 빈칸
    assert "⚠" not in bnb["data_note"]
    assert by["CAKE"]["dep_change"] == -6.5 and by["AT"]["dep_change"] is None
    bb = by["BB"]  # 시총 0 → 빗썸 지표만, 시총 파생값 비움
    assert bb["live_status"] == "partial" and bb["holders"] == 1099 and bb["internal_value"] > 0
    assert bb["mc"] is None and bb["bithumb_ratio"] is None and bb["iv_mc_ratio"] is None
    assert "빗썸가가 CoinGecko가의 1.77배" in by["PUMPBTC"]["data_note"]
    assert by["MONKY"]["live_status"] == "partial" and by["MONKY"]["trade_pct"] is None
    assert by["PURSE"]["live_status"] == "missing" and by["PURSE"]["source_errors"] == "빗썸 내부지표 실패"


def test_perp_column_matches_lot_tickers_and_drops_price_mismatch() -> None:
    by = {r["coin"]: r for r in bsc.build_rows(fetched(), {}, {}, PERPS)}
    # 바낸 BNB 맞으면 1000BNB 는 안 봄 (한 거래소 한 번), 바빗 BNB $9 = 0.56배 → 다른 코인, Gate 가격 0 → 대조 못 함
    bnb = by["BNB"]
    assert bnb["perp_n"] == 1 and bnb["perp_ex"] == "바낸"
    assert bnb["perp_note"] == ("바낸 BNB · 바빗 BNB 제외 (빗썸가가 0.56배 — 다른 코인) · "
                                "게이트 BNB 가격 없음 — 대조 못 함")
    floki = by["FLOKI"]  # 바빗 FLOKI $0.004 = 1250배라 제외, 같은 거래소 1000FLOKI $5000 ÷ 1000 은 맞음
    assert floki["perp_n"] == 2 and floki["perp_ex"] == "바낸·바빗"
    assert floki["perp_note"] == "바낸 1000FLOKI · 바빗 FLOKI 제외 (빗썸가가 1250.00배 — 다른 코인) · 바빗 1000FLOKI"
    assert by["AT"]["perp_n"] == 0 and by["AT"]["perp_ex"] == "" and "무기한 없음" in by["AT"]["perp_note"]
    assert by["MONKY"]["perp_n"] == 0  # 거래지원종료 — CoinGecko 환산가로 대조
    assert by["PURSE"]["perp_n"] is None and "대조 못 함" in by["PURSE"]["perp_note"]  # 빗썸가 없음


def test_perp_parity_bounds_are_inclusive() -> None:
    found, notes = bsc.match_perps("X", 1.0, {"binance": {"X": 1.25}, "bybit": {"X": 0.8}, "gate": {"X": 1.26}})
    assert found == ["바낸", "바빗"]  # 비율 0.8·1.25 포함
    assert notes[-1].startswith("게이트 X 제외 (빗썸가가 0.79배")


def test_fetch_perps_keeps_only_trading_usdt_perpetuals(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {
        "Binance exchangeInfo": {"symbols": [
            {"symbol": "BNBUSDT", "baseAsset": "BNB", "contractType": "PERPETUAL", "status": "TRADING", "quoteAsset": "USDT"},
            {"symbol": "1000FLOKIUSDT", "baseAsset": "1000FLOKI", "contractType": "PERPETUAL", "status": "TRADING",
             "quoteAsset": "USDT"},
            {"symbol": "PUMPBTCUSDT", "baseAsset": "PUMPBTC", "contractType": "PERPETUAL", "status": "SETTLING",
             "quoteAsset": "USDT"},
            {"symbol": "AAPLUSDT", "baseAsset": "AAPL", "contractType": "TRADIFI_PERPETUAL", "status": "TRADING",
             "quoteAsset": "USDT"},
            {"symbol": "BNBUSDC", "baseAsset": "BNB", "contractType": "PERPETUAL", "status": "TRADING", "quoteAsset": "USDC"}]},
        "Binance premiumIndex": [{"symbol": s, "markPrice": "1.5"} for s in
                                 ("BNBUSDT", "1000FLOKIUSDT", "PUMPBTCUSDT", "AAPLUSDT", "BNBUSDC")],
        "Bybit linear tickers": {"retCode": 0, "result": {"list": [
            {"symbol": "CAKEUSDT", "lastPrice": "2"}, {"symbol": "BTCUSDT-26DEC26", "lastPrice": "9"},
            {"symbol": "CAKEPERP", "lastPrice": "2"}, {"symbol": "NEWUSDT", "lastPrice": ""}]}},
        "Gate USDT contracts": [
            {"name": "XVS_USDT", "last_price": "3", "status": "trading", "in_delisting": False},
            {"name": "OLD_USDT", "last_price": "3", "status": "trading", "in_delisting": True},
            {"name": "GONE_USDT", "last_price": "3", "status": "delisted", "in_delisting": False}],
    }
    monkeypatch.setattr(live, "fetch_json", lambda url, context: answers[context])
    assert bsc.fetch_perps() == {"binance": {"BNB": 1.5, "1000FLOKI": 1.5}, "bybit": {"CAKE": 2.0, "NEW": 0.0},
                                 "gate": {"XVS": 3.0}}

    answers["Bybit linear tickers"] = {"retCode": 10001, "result": {}}
    with pytest.raises(SystemExit, match="해외 무기한 목록 실패 — Bybit retCode=10001"):
        bsc.fetch_perps()  # 한 곳이라도 실패 → "없음"이 거짓이 되므로 멈춤

    def down(url: str, context: str) -> object:
        raise live.LiveSourceError(f"{context}: API 호출 실패")
    monkeypatch.setattr(live, "fetch_json", down)
    with pytest.raises(SystemExit, match="Binance exchangeInfo"):
        bsc.fetch_perps()


def test_past_results_only_for_coins_on_that_event_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bsc, "DIR", tmp_path)
    for ev in bsc.PAST:
        (tmp_path / f"data_D_{ev}.json").write_text(json.dumps([{"coin": "BNB"}]))
        for kind in ("premium", "futures_premium"):
            rows = [{"exchange": "bithumb", "coin": c, "delta": 1.0, "rev_delta": -1.0} for c in ("BNB", "BTC")]
            (tmp_path / f"audit_{ev}_{kind}.json").write_text(json.dumps(rows))
    past = bsc.load_past()
    assert set(past) == {("0428", "BNB"), ("0825", "BNB")}  # 같은 구간에 잰 BSC 밖 코인(BTC)은 제외
    assert set(past[("0825", "BNB")]) == {"bsc", "revbsc"}
    (tmp_path / "audit_0825_futures_premium.json").unlink()
    with pytest.raises(SystemExit, match="--event=0825 --futures"):
        bsc.load_past()


def test_history_prefers_930_snapshot_only_when_it_has_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bsc, "DIR", tmp_path)
    (tmp_path / "data_bnb28.json").write_text(json.dumps(
        [{"coin": "BNB", "score": 10}, {"coin": "MONKY", "score": 0}, {"coin": "AEON", "score": None}]))
    (tmp_path / "data_audit0930.json").write_text(json.dumps(
        [{"coin": "BNB", "score": 15}, {"coin": "MONKY", "score": None}, {"coin": "AT", "score": None}]))
    hist = bsc.load_history()
    assert hist["BNB"]["score"] == 15 and "9/30 탭" in hist["BNB"]["history_note"]
    assert hist["MONKY"]["score"] == 0 and "8/25 BNB 탭" in hist["MONKY"]["history_note"]  # 9/30 쪽이 비어 있음
    assert "AEON" not in hist and "AT" not in hist  # 이력 없음 → empty_row 기본 메모
    assert bsc.empty_row("AT")["history_note"] == "점수·갭·과거 실사 이력 없음"


def test_embed_needs_exactly_one_placeholder() -> None:
    rows = [{"coin": "BNB", "note": "</script>"}]
    out = bsc.embed("<script>const D_BSC1208=[];\nlet x=1;</script>", rows)
    assert "const D_BSC1208=[{\"coin\":\"BNB\",\"note\":\"\\u003c/script\\u003e\"}];" in out
    with pytest.raises(SystemExit):
        bsc.embed("<script></script>", rows)


def test_index_embeds_33_rows_and_wires_default_tab() -> None:
    html = INDEX.read_text(encoding="utf-8")
    match = re.search(r"const D_BSC1208=(\[.*?\]);\n", html)
    assert match is not None
    rows = json.loads(match.group(1))
    assert [r["coin"] for r in rows] == NOTICE
    assert 'id="tabBsc"' in html and 'id="bscInfo"' in html and 'id="liveBoxBsc"' in html
    assert "isBsc=(w==='bsc1208')" in html and "if(isBsc)liveFreeze('bsc1208');if(isBsc||isA1231)startLive();" in html
    assert "net:'BSC',total:33,countMarkup:'/33</b>'" in html
    # 재개 시점 과거 사례 (2026-12-08 분석, 빗썸 입출금 공지 전수 · 18:21 재개 공지 → 19:30 재개 완료) — 표 머리글이 아니라 배너 안 작은 표 (<thead> 없음 → 아래 칸 개수 검사와 안 섞임)
    past = html[html.index('<b>재개 완료 12/8(화) 19:30'):html.index('<div class="live-box" id="liveBoxBsc">')]
    assert '<thead>' not in past and '<th' not in past and past.count('<tr>') == 9
    assert '<tr><td>2026-04-28</td><td>09:00</td><td>11:30</td><td>16:36</td><td>17:10</td></tr>' in past
    head = html[html.index("<thead>"):html.index("</thead>")]
    assert head.count('class="r bsc"') == 7  # 실시간 진입·정리갭 · 유통량 변화 · 4/28·8/25 Δ김프·역현선
    assert head.count('class="c bsc"') == 2 and "코인▲</th>\n<th class=\"c bsc\" data-g=\"종목\" onclick=\"sortBy(event,'perp_n')\"" in head
    assert html.count(",'bsc')+") == 4 and "'<td class=\"r bsc\">'+dcH+'</td>'+" in html
    assert "asof+'</td>'+\n'<td class=\"c bsc\" title=\"'+escapeHtml(r.perp_note||'')+'\">'+pfH+'</td>'+" in html
    assert "k.startsWith('rev')||k==='perp_n'||k==='coin'?1:-1" in html  # 해외 선물 첫 클릭 = 없음 먼저
    assert all(isinstance(r["perp_n"], int) for r in rows)  # 빌드 시 33종 모두 대조됨
    # body 클래스가 칸 클래스(.bsc)와 같으면 .bsc{display:none} 이 body 를 숨겨 화면 전체가 빔
    assert ".bsc{display:none}body.bsctab .bsc{display:table-cell}body.bsctab .nonaud{display:none}" in html
    assert "document.body.classList.toggle('bsctab',isBsc);" in html and "toggle('bsc'," not in html
    assert "'<td class=\"c\"><span class=\"'+sc+'\">'" in html  # 점수 칸 (모든 탭)


def test_index_design_b_groups_and_two_colors(tmp_path: Path) -> None:
    """시안 B (2026-12-04) · 다크 그래파이트 고정 (2026-12-05): 칸 묶음 머리글 · 오르내림은 빨강 / 파랑 두 가지 (단계색은 아래 tier 테스트)."""
    html = INDEX.read_text(encoding="utf-8")
    # 화면 스크립트 전체 문법 검사 (실행 없이) — 한 줄 빠지면 페이지 전체가 빈 화면
    js = tmp_path / "page.js"
    js.write_text(html[html.rindex("<script>") + len("<script>"):html.rindex("</script>")], encoding="utf-8")
    subprocess.run(["node", "--check", str(js)], check=True, capture_output=True, text=True)
    head = html[html.index("<thead>"):html.index("</thead>")]
    assert '<tr id="grpRow"></tr><tr id="colRow">' in head
    assert head.count("<th ") == head.count("data-g=") == 46  # 모든 칸이 묶음에 속함 → 윗줄이 빠짐없이 덮음
    assert "buildGroups();renderStats(CUR);resetFilter();}" in html  # 탭마다 보이는 칸 기준으로 다시 묶음
    assert '<style id="grpSep"></style>' in html
    data_start = html.index("\nconst D=")
    screen = html[:data_start] + html[html.index("\nlet sk="):]
    css_tokens = screen[screen.index(":root{"):screen.index("}", screen.index(":root{"))]
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b", screen.replace(css_tokens, "")) == []  # 색은 :root 토큰에만 (#fff 같은 3자리도)
    assert "color-scheme:dark" in css_tokens and "--up:#ff6b5f" in css_tokens and "--dn:#5c9bff" in css_tokens  # 다크 고정 (선택 상자·스크롤바도 어둡게)
    assert re.findall(r"[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u269F\u26A1-\u27BF\u2B00-\u2BFF\uFE0F]", screen) == []  # 컬러 이모지·컬러 표시 선택자 없음 (⚠ U+26A0·▲▼·화살표는 글자형이라 허용)
    # 보기 편하게 (2026-12-05): 줄무늬 · 코인 칸 고정 · 강한 신호만 칸 채움 · 빈 값 비움 · 긴 설명 접기
    for rule in ("#tb tr:nth-child(even){background:var(--zebra)}", "position:sticky;left:0", ".na{visibility:hidden}",
                 "td:has(>.up.em:first-child){background:var(--upbg)}", "td:has(>.dn.em:first-child){background:var(--dnbg)}",
                 ".freeze-banner:not(.open) .fb-note", "b.classList.toggle('open')"):
        assert rule in screen, rule


def test_max_kimp_cell_signs_and_bold_threshold() -> None:
    html = INDEX.read_text(encoding="utf-8")
    fn = re.search(r"function maxKimp\(.*?\}\n", html)
    assert fn is not None
    script = fn.group(0) + (
        "const assert=require('node:assert/strict');"
        "assert.ok(maxKimp(null,5).includes('\"na\">—'));assert.ok(maxKimp(0,5).includes('\"mu\">-<'));"  # 데이터 없음은 숨김, 0(없음 확인)은 흐리게 보임
        "assert.ok(maxKimp(5,5).includes('up em'));assert.ok(maxKimp(4,4).includes('up em'));"
        "assert.ok(maxKimp(4.9,5).includes('\"up\"'));assert.ok(maxKimp(1.2,5).includes('>1.2%<')&&!maxKimp(1.2,5).includes('mu'));"  # 기준 미달 값도 진한 글씨 (회색 X)
        "assert.ok(maxKimp(-1.5,5).includes('\"dn\"')&&maxKimp(-1.5,5).includes('-1.5%'));"
    )
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)


def test_render_keeps_dates_tooltips_and_low_scores() -> None:
    """보기 편하게 (2026-12-05) 정보 손실 방지: 탭 공통 날짜는 개수 옆 한 번 (필터로 안 바뀜) · 다른 날짜 행만 배지 ·
    행 주의 문구는 코인 칸 툴팁 · 50점 미만 점수와 '없음(-)' 은 흐리게 보임."""
    html = INDEX.read_text(encoding="utf-8")
    parts = [re.search(rf"function {n}\([^)]*\)\{{.*?\}}\n", html, re.DOTALL) for n in ("known", "escapeHtml")]
    parts += [re.search(rf"function {n}\(.*?\}}\n", html, re.DOTALL) for n in ("deltaCell", "revCell", "maxKimp")]
    over = re.search(r"const OVER=.*?;\n", html)
    assert all(parts) and over
    render = html[html.index("function render(d)"):html.index("let sortKeys")] + html[html.index("const LIVE="):html.index("function startLive")]
    script = over.group(0) + "".join(p.group(0) for p in parts) + render + """
const assert=require('node:assert/strict');
const els={fQ:{value:''},tb:{replaceChildren(){},insertAdjacentHTML(_,h){this.html=h}},cntL:{textContent:''}};
var document={getElementById:id=>els[id]};
var isBase=true,isBase28=false,isBnb28=false,isAudit=false,isBsc=false,isA1231=false;
const opg={coin:'OPG',kor_name:'오픈',as_of:'2026-05-24',score:45,has_gap:false};
const prompt={coin:'PROMPT',kor_name:'프롬프트',score:58,has_gap:true};
var CUR=[opg,prompt,{coin:'AERO',score:null}];
render([opg,prompt]);// BASE 27 처럼 탭 대부분이 날짜 없음 → 다른 날짜 행은 필터해도 배지 유지
assert.ok(els.tb.html.includes('class="asof"')&&els.tb.html.includes('>05/24</span>'));
assert.equal(els.cntL.textContent,'2개');
assert.ok(els.tb.html.includes('<td title="3/31 실사 스냅샷이 아닌 2026-05-24'));
assert.ok(els.tb.html.includes('<span class="mu">45</span>')&&els.tb.html.includes('<span class="mu">-</span>'));
CUR=[opg,{...opg,coin:'UP'},prompt];
render(CUR);// 대부분 같은 날짜 → 행 배지 대신 개수 옆에 한 번
assert.equal((els.tb.html.match(/class="asof"/g)||[]).length,0);
assert.equal(els.cntL.textContent,'3개 · 지표 05/24 기준');
render([prompt]);// 화면에 그 날짜 행이 없으면 날짜 문구도 없음
assert.equal(els.cntL.textContent,'1개');
"""
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)



def test_render_tier_colors_and_exchange_brand_colors() -> None:
    """색 단계 (2026-12-05 사용자 지정): 점수 70/60/50 · MC $10M/50M/100M/300M (작을수록 진하게) · 내부가치 10억/20억 (작을수록 진하게).
    경계는 화면 표시값 기준 ($9.7M → "$10M" 은 10M 구간) · 해외 선물 거래소 이름은 현선봇·김프봇과 같은 색."""
    html = INDEX.read_text(encoding="utf-8")
    parts = [re.search(rf"function {n}\([^)]*\)\{{.*?\}}\n", html, re.DOTALL) for n in ("known", "escapeHtml")]
    parts += [re.search(rf"function {n}\(.*?\}}\n", html, re.DOTALL) for n in ("deltaCell", "revCell", "maxKimp")]
    consts = [re.search(rf"const {n}=.*?;", html) for n in ("OVER", "EXC")]
    assert all(parts) and all(consts)
    css_tokens = html[html.index(":root{"):html.index("}", html.index(":root{"))]
    for tok in ("--binance:#f0b90b", "--bybit:#f7a600", "--gate:#17e6a1"):  # 현선봇 variables.css · 김프봇 style.css 와 같은 값
        assert tok in css_tokens, tok
    for rule in (".t1{color:var(--t1)}", ".t2{color:var(--t2)}", ".t3{color:var(--t3)}", ".ex-binance{color:var(--binance)}",
                 ".ex-bybit{color:var(--bybit)}", ".ex-gate{color:var(--gate)}", '<span class="t1">핑크</span>'):  # 색 규칙·범례가 지워지면 실패
        assert rule in html, rule
    render = html[html.index("function render(d)"):html.index("let sortKeys")] + html[html.index("const LIVE="):html.index("function startLive")]
    script = "".join(c.group(0) + "\n" for c in consts) + "".join(p.group(0) for p in parts) + render + """
const assert=require('node:assert/strict');
const els={fQ:{value:''},tb:{replaceChildren(){},insertAdjacentHTML(_,h){this.html=h}},cntL:{textContent:''}};
var document={getElementById:id=>els[id]};
var isBase=false,isBase28=false,isBnb28=false,isAudit=false,isBsc=true,isA1231=false;
const rows=[
 {coin:'A',score:70,mc:9.7e6,mc_fmt:'$10M',internal_value:9.6e8,iv_fmt:'10억',perp_n:3,perp_ex:'바낸·바빗·게이트'},
 {coin:'B',score:69,mc:9.4e6,mc_fmt:'$9M',internal_value:9.4e8,iv_fmt:'9억',perp_n:0,perp_ex:''},
 {coin:'C',score:50,mc:99.6e6,mc_fmt:'$100M',internal_value:2.1e9,iv_fmt:'21억'},
 {coin:'D',score:49,mc:3.1e8,mc_fmt:'$310M',internal_value:1.9e9,iv_fmt:'19억'},
 {coin:'E',score:60,mc:45e6,mc_fmt:'$45M',internal_value:null,iv_fmt:'—'},
 {coin:'F',score:null,mc:299.6e6,mc_fmt:'$300M',internal_value:5e7,iv_fmt:'5000만',perp_n:2,perp_ex:'바낸·constructor'},
 {coin:'G',perp_n:1}];// F: 299.6M 은 "$300M" 으로 보이므로 회색 · G: 라벨 빠진 행도 표 전체가 안 깨짐
var CUR=rows;render(rows);const h=els.tb.html;
for(const s of ['<span class="t1 em">70</span>','<span class="t2 em">69</span>','<span class="t2 em">60</span>','<span class="t3">50</span>','<span class="mu">49</span>',
 '<td class="r em t2">$10M</td>','<td class="r em t1">$9M</td>','<td class="r">$100M</td>','<td class="r mu">$310M</td>','<td class="r t2">$45M</td>',
 '<td class="r t2">10억</td>','<td class="r t1">9억</td>','<td class="r">21억</td>','<td class="r t2">19억</td>','<td class="r"><span class="na">—</span></td>',
 '<span class="ex"><span class="ex-binance">바낸</span>·<span class="ex-bybit">바빗</span>·<span class="ex-gate">게이트</span></span>','<span class="up em">없음</span>','<td class="r mu">$300M</td>','<td class="r t1">5000만</td>','<span class="ex-binance">바낸</span>·<span class="">constructor</span>'])
 assert.ok(h.includes(s),s);
"""
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)


def test_live_gap_matches_gap_dashboard_formula() -> None:
    """실시간 현선갭 (2026-12-08 사용자 요청): 빗썸 KRW 1호가 ÷ 업비트 USDT ↔ 바이낸스(없으면 바이비트) 무기한 1호가.
    식은 갭대시보드 calculate_sf 와 같음 (진입 = 현물 ask vs 선물 bid, 정리 = 현물 bid vs 선물 ask, 선물가 대비 %).
    멈춤 = 빗썸 180초 · 선물 90초 · 환율 180초 (거래소 이벤트 시각 기준) → 회색 + 정렬값 없음."""
    html = INDEX.read_text(encoding="utf-8")
    live = html[html.index("const LIVE="):html.index("function startLive")]
    assert "t>1e14?t/1e3:t" in html  # 빗썸 v1 WS timestamp μs → ms
    assert "wss://fstream.binance.com/public/ws'" in html and "'orderbook.1.'+x[1].sym" in html
    assert "if(isBsc||isA1231)paintGaps();" in html  # 새로 그린 칸을 바로 채움
    css_tokens = html[html.index(":root{"):html.index("}", html.index(":root{"))]
    for tok in ("--gp:#4caf50", "--gps:#00e676", "--gn:#f44336", "--gns:#ff1744", "--gz:#888888"):  # 갭대시보드 theme.py 와 같은 색
        assert tok in css_tokens, tok
    for rule in (".gap-t1{font-size:15px;font-weight:700}", ".gap-t2{font-size:17px;font-weight:800}", ".gap-t3{font-size:20px;font-weight:900}",
                 ".gap-ps{color:var(--gps)}", ".gap-ns{color:var(--gns)}", ".gap-p{color:var(--gp)}", ".gap-n{color:var(--gn)}", ".gap-z{color:var(--gz)}",
                 '<span class="bsc">실시간 갭 칸만 갭대시보드 색: <span class="gap-p">초록</span>'):  # 페이지 범례(빨강 = 오름)와 반대라 별도 범례
        assert rule in html, rule  # 갭대시보드 _TIER_FONTS (15px Bold · 17px ExtraBold · 20px Black)
    script = live + """
const assert=require('node:assert/strict');
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-9,a+' vs '+b);
const els={};var document={getElementById:id=>els[id]};
for(const [v,c] of [[0,'gap-z'],[0.05,'gap-z'],[-0.05,'gap-z'],[0.06,'gap-p'],[-0.06,'gap-n'],[2,'gap-p'],[-2,'gap-n'],[2.01,'gap-ps gap-t1'],[5,'gap-ps gap-t1'],[10,'gap-ps gap-t2'],[-2.01,'gap-ns gap-t1'],[5.01,'gap-ps gap-t2'],[-7,'gap-ns gap-t2'],[10.01,'gap-ps gap-t3'],[-12,'gap-ns gap-t3']])assert.equal(gapCls(v),c,String(v));// gap_style: 초과(>) 기준
const floki={coin:'FLOKI',perp_note:'바낸 1000FLOKI · 바빗 1000FLOKI · 게이트 FLOKI'};
assert.deepEqual(perpOf(floki),{ex:'binance',name:'바낸',sym:'1000FLOKIUSDT',lot:1000});
assert.deepEqual(perpOf({coin:'AEON',perp_note:'바빗 AEON · 게이트 AEON'}),{ex:'bybit',name:'바빗',sym:'AEONUSDT',lot:1});
assert.equal(perpOf({coin:'X',perp_note:'바낸 X 제외 (빗썸가가 2.00배 — 다른 코인) · 바빗 X'}).ex,'bybit');// 제외된 바이낸스는 안 씀
assert.equal(perpOf({coin:'X',perp_note:'바낸 X 가격 없음 — 대조 못 함 · 게이트 X'}),null);
assert.equal(perpOf({coin:'DEBIT',perp_note:'바이낸스·바이비트·Gate 에 USDT 무기한 없음'}),null);
assert.equal(perpOf({coin:'1000X',perp_note:'바낸 1000X'}).lot,1);assert.equal(perpOf({coin:'PROS',perp_note:'바낸 PHAROS'}).lot,1);assert.equal(perpOf({coin:'MOG',perp_note:'바낸 1000000MOG · 바빗 1000000MOG'}).lot,1e6);assert.equal(perpOf({coin:'BABYDOGE',perp_note:'바낸 1MBABYDOGE'}).lot,1e6);// 코인 이름 자체가 1000 으로 시작하면 묶음 아님
ON.bithumb({type:'orderbook',code:'KRW-Z',orderbook_units:[{ask_price:2,bid_price:1}],timestamp:1796719349162791});assert.equal(LIVE.spot.Z.t,1796719349162.791);// μs → ms
ON.binance({result:null,id:1});ON.binance({e:'bookTicker',s:'ZUSDT',b:'1.5',a:'1.6',E:1796719352069,T:1});assert.deepEqual(LIVE.fut.ZUSDT,{b:1.5,a:1.6,t:1796719352069});// 이벤트 시각 E
ON.bybit({topic:'orderbook.1.YUSDT',ts:7,type:'delta',data:{s:'YUSDT',b:[['1','0']],a:[['2','1']]}});assert.equal(LIVE.fut.YUSDT,undefined);// delta 는 안 받음
ON.bybit({topic:'orderbook.1.YUSDT',ts:7,type:'snapshot',data:{s:'YUSDT',b:[['1','5']],a:[['2','1']]}});assert.deepEqual(LIVE.fut.YUSDT,{b:1,a:2,t:7});
ON.upbit({type:'ticker',code:'KRW-USDT',trade_price:1352,timestamp:9});assert.deepEqual(LIVE.rate,{v:1352,t:9});
const now=1796719352000,bnb={coin:'BNB',perp_note:'바낸 BNB · 바빗 BNB · 게이트 BNB'};
var CUR=[bnb,floki];
LIVE.rate={v:1352,t:now};LIVE.spot.BNB={a:608000,b:606500,t:now-1000};LIVE.fut.BNBUSDT={b:449.25,a:449.26,t:now};
let g=gapOf(bnb,now);
near(g.in,(608000/1352-449.25)/449.25*100);near(g.out,(606500/1352-449.26)/449.26*100);assert.equal(g.stale,false);
assert.ok(g.tip.includes('바낸 BNBUSDT')&&g.tip.includes('빗썸 1초'));
LIVE.spot.FLOKI={a:0.0194,b:0.0193,t:now};LIVE.fut['1000FLOKIUSDT']={b:14.3,a:14.31,t:now};
near(gapOf(floki,now).in,(0.0194/1352-0.0143)/0.0143*100);// 1000 묶음은 ÷1000
assert.equal(gapOf(bnb,now+180000).stale,true);// 선물 90초 넘음
LIVE.fut.BNBUSDT.t=LIVE.rate.t=now+178000;assert.equal(gapOf(bnb,now+179000).stale,false);// 빗썸 180초 = 아직
assert.equal(gapOf(bnb,now+181001).stale,true);// 빗썸만 180초 넘음
LIVE.spot.BNB.t=now;LIVE.fut.BNBUSDT.t=now;LIVE.rate.t=now-181000;assert.equal(gapOf(bnb,now).stale,true);// 환율 180초 넘음
LIVE.rate.t=now;LIVE.fut.BNBUSDT.t=undefined;assert.equal(gapOf(bnb,now).stale,true);// 시각 없음 = 멈춤
LIVE.fut.BNBUSDT.t=now;LIVE.spot.BNB.t=now-1000;
els['gi-BNB']={};els['go-BNB']={};els.gapSt={};LIVE.on={bithumb:true,binance:false,bybit:null};
Date.now=()=>now;paintGaps();
assert.equal(els['gi-BNB'].textContent,'+'+((608000/1352-449.25)/449.25*100).toFixed(2)+'%');
assert.equal(els['gi-BNB'].className,'r bsc gap-p');assert.equal(els['go-BNB'].className,'r bsc gap-n');// +0.10% 초록 · −0.15% 빨강
near(bnb.gap_in,g.in);
assert.ok(els.gapSt.textContent.includes('빗썸 연결')&&els.gapSt.textContent.includes('바낸 선물 끊김')&&els.gapSt.textContent.includes('바빗 선물 연결 중'));
Date.now=()=>now+100000;paintGaps();// 선물 멈춤 → 회색 · 정렬값 없음
assert.equal(els['gi-BNB'].className,'r bsc mu');assert.equal(els['go-BNB'].className,'r bsc mu');assert.equal(bnb.gap_in,null);assert.equal(bnb.gap_out,null);
"""
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)

def test_cell_helpers_take_column_class_and_default_to_aud() -> None:
    html = INDEX.read_text(encoding="utf-8")
    funcs = [re.search(rf"function {name}\([^)]*\)\{{.*?\}}\n", html, re.DOTALL) for name in ("known", "escapeHtml")]
    delta = re.search(r"function deltaCell\(.*?\}\n", html, re.DOTALL)
    rev = re.search(r"function revCell\(.*?\}\n", html, re.DOTALL)
    assert all(funcs) and delta and rev
    script = "".join(f.group(0) for f in funcs) + delta.group(0) + rev.group(0) + (
        "const assert=require('node:assert/strict');"
        "assert.ok(deltaCell(2,3,'t','binance',null,null,'bsc').startsWith('<td class=\"r bsc\"'));"
        "assert.ok(deltaCell(null,null,null,null,null,null,'bsc').startsWith('<td class=\"r bsc\"'));"
        "assert.ok(deltaCell(2,3,'t','binance').startsWith('<td class=\"r aud\"'));"
        "assert.ok(revCell(-4,-3,'t','binance_perp','bsc').startsWith('<td class=\"r bsc\"'));"
        "assert.ok(revCell(null,null,null,null).startsWith('<td class=\"r aud\"'));"
    )
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
