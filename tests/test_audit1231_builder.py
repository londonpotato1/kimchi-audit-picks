"""12/31 정기실사 탭 — 후보 조건 판정과 화면 칸."""
import json
import re
import subprocess
from pathlib import Path

import build_audit1231 as b
import build_bsc1208 as bsc

INDEX = Path(__file__).resolve().parents[1] / "index.html"


def test_conditions_count_only_verified_signals() -> None:
    def row(coin: str, perp_n: int | None) -> dict:
        return {"coin": coin, "on_bithumb": True, "upbit_symbol": None, "perp_n": perp_n}

    pre = {"bithumb": {f"X{i}": {"base": i / 100, "guard": False} for i in range(9)}, "upbit": {}}
    pre["bithumb"] |= {"HOT": {"base": 3.0, "guard": False, "ret24": 12.0, "dep": 1, "warn": False},
                       "FAR": {"base": 40.0, "guard": True, "ret24": -1.0, "dep": 0, "warn": True},
                       "TICK": {"tick": 16.7, "dep": 1, "warn": False}}  # 호가 한 칸이 너무 커서 김프·등락을 안 잼
    rows = [row("HOT", 0), row("FAR", None), row("TICK", 3), row("NEW", 2)]
    b.add_conditions(rows, pre, {"HOT": (38.6, "9/30 빗썸 +39%p")})
    by = {r["coin"]: r for r in rows}
    assert by["HOT"]["cond_n"] == 4 and by["HOT"]["past_lab"] == "9/30 빗썸" and by["HOT"]["past_max"] == 38.6
    assert by["FAR"]["cond_n"] == 0 and by["FAR"]["bt_dep"] == 0 and by["FAR"]["bt_warn"]  # 막힌 고김프·대조 못 함은 조건으로 안 침
    assert by["TICK"]["cond_n"] == 0 and by["TICK"]["base24"] is None
    assert by["NEW"]["cond_n"] == 0


def test_perp_lots_extend_only_when_asked() -> None:
    perps = {"binance": {"1000000MOG": 0.5}, "bybit": {}, "gate": {}}
    assert bsc.match_perps("MOG", 5e-7, perps)[0] == []
    assert bsc.match_perps("MOG", 5e-7, perps, b.LOTS)[0] == ["바낸"]


def test_index_tab_is_wired_and_cells_render() -> None:
    html = INDEX.read_text(encoding="utf-8")
    rows = json.loads(re.search(r"\nconst D_AUDIT1231=(\[.*?\]);\n", html).group(1))
    assert len({r["coin"] for r in rows}) == len(rows) > 450 and not any(r["stable"] for r in rows)
    assert all(r["cond_n"] == (len(r["cond"].split(" · ")) if r["cond"] else 0) for r in rows)
    assert "\nswitchTab('audit1231');\n</script>" in html  # 다음 이벤트 탭이 기본
    assert "1656395" in html and "6926" in html
    assert html.count("url(data:image/png;base64,") == 2 and 'aria-label="빗썸"' in html and 'aria-label="업비트"' in html  # 상장 거래소 로고
    # 시안 B: 숨기는 칸 번호가 머리글 순서와 맞는지 (칸을 더하면 여기서 걸림)
    ths = re.findall(r"<th [^>]*>([^<]*)", html[html.index('<tr id="colRow">'):html.index("</thead>")])
    assert ths[15:17] == ["점수▼", "갭전력▼"] and ths[25:28] == ["고래거래", "갭일", "평균갭"]
    # 과거 실사 김프 8칸은 보이고 (2026-12-31 사용자 선택: 맨 오른쪽), 역현선부터 끝까지 숨김
    assert ths[28:36] == ["'25 9/30 실사▼", "'25 12/31 실사▼", "3/31 빗썸▼", "3/31 실사▼", "6/30 빗썸▼", "6/30 업비트▼", "9/30 빗썸▼", "9/30 업비트▼"] and ths[36] == "6/30 빗썸▲"
    assert "#tb td:nth-child(27),body.a1231 #tb td:nth-child(28),body.a1231 #tb td:nth-child(n+37){display:none}" in html
    # 코인 검색 · 알파벳 정렬
    assert 'id="fQ" type="search"' in html and "[r.coin,r.upbit_symbol,r.kor_name].some(" in html and "getElementById('fQ').value='';" in html
    assert "sortBy(event,'coin')" in html and '<option value="coin">' in html and "else if(st==='coin'){F.sort(byCoin)}" in html
    cells = re.search(r"function condCells\(r\)\{.*?</td>'\}\n", html, re.DOTALL).group(0)
    funcs = "".join(re.search(rf"function {n}\([^)]*\)\{{.*?\}}\n", html, re.DOTALL).group(0) for n in ("known", "escapeHtml"))
    script = funcs + cells + """
const assert=require('node:assert/strict');
let h=condCells({cond_n:3,cond:'해외 선물 없음 · 24h 평균 김프 +2.7% (상위 10%) · 9/30 빗썸 +6%p',base24:2.7,ret24:4.6,past_max:6.2,past_lab:'9/30 빗썸',bt_dep:1});
assert.equal((h.match(/<td/g)||[]).length,5);
assert.ok(h.includes('class="cn t1">3<')&&h.includes('up em">+2.7%')&&h.includes('+6%p')&&h.includes('>가능<'));
h=condCells({cond_n:0,cond:'',base24:40.2,guard:true,ret24:null,past_max:null,bt_dep:0,bt_warn:true});
assert.ok(h.includes('class="mu">0<')&&h.includes('+40%⚠')&&h.includes('막힘')&&h.includes('유의'));
"""
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)


def test_audit_result_line_counts_hits_by_condition() -> None:
    html = INDEX.read_text(encoding="utf-8")
    funcs = "".join(re.search(rf"function {n}\([^)]*\)\{{.*?\}}\n", html, re.DOTALL).group(0) for n in ("known", "auditResult"))
    script = funcs + """
const assert=require('node:assert/strict');
assert.equal(auditResult([{coin:'A',cond_n:2}]),null);// 실사 전에는 아무것도 안 보임
const t=auditResult([{coin:'A',cond_n:3,a1231_bt:12.4,a1231_up:null},{coin:'B',cond_n:2,a1231_bt:1},{coin:'C',cond_n:0,a1231_bt:5,a1231_up:7},{coin:'D',cond_n:0,a1231_bt:null}]);
assert.ok(t.includes('빗썸 2종: A +12 · C +5')&&t.includes('업비트 1종: C +7'),t);
assert.ok(t.includes('2개 이상 1/2 (50.0%)')&&t.includes('1개 0/0')&&t.includes('0개 1/1 (100.0%)'),t);
"""
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)


def test_results_only_keeps_snapshot(monkeypatch) -> None:
    rows = [{"coin": "A", "upbit_symbol": "A2", "cond_n": 2, "mc": 1.0}]
    meas = {("1231", "premium", "bithumb", "A"): {"delta": 9.0, "max_prem": 9.5, "max_time": "12-31 17:15", "source": "gate", "pre_delta": 0.1, "pre_time": "x"},
            ("1231", "futures_premium", "upbit", "A2"): {"rev_delta": -4.0, "min_prem": -4.2, "min_time": "y", "source": "gate_perp"}}
    monkeypatch.setattr(b.a0930, "load_measurements", lambda results: meas)
    r = b.add_results(rows)[0]
    assert (r["mc"], r["a1231_bt"], r["a1231_bt_time"], r["a1231_up"], r["rev1231_up"]) == (1.0, 9.0, "12-31 17:15", None, -4.0)
