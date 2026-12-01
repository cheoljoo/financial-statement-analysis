"""The search screen: many select boxes, each value explained, and only the companies that meet every choice.

Each company gets one value per box (None when it cannot be known); the filtering itself runs in the browser.
"""

import json
from html import escape

import flow
from analyze import LABELS
from dividend import RULES as DIVIDEND

FILE, TITLE = "search.html", "종목 검색"


def band(value, *limits):
    """The key of the first (key, lowest value) limit the value reaches; limits go from high to low."""
    if value is None:
        return None
    return next((key for key, low in limits if value >= low), None)


def below(value, *limits):
    """The key of the first (key, highest value) limit the value does not pass; limits go from low to high."""
    if value is None:
        return None
    return next((key for key, high in limits if value <= high), None)


def dividend_of(c):
    d = c["m"].get("dividend") or {}
    return d if d.get("status") == "paying" else {}


def flow_of(c):
    return c["m"].get("foreign") or {}


def sell_step(c):
    import signals

    shown = {step for step, _, _, on in signals.signals(c["m"]) if on}
    return "sell" if "매도 검토" in shown else "warn" if "경계" in shown else "check" if "점검" in shown else "none"


def foreign_streak(c):
    f = flow_of(c)
    if not f:
        return None
    if f.get("days", 0) >= flow.RULES["streak_days"] and f["date"] == c["latest_flow"]:
        return "buy" if f["direction"] > 0 else "sell"
    return "none"


def running(c, key):
    """A figure of the running streak, only when there is one."""
    return flow_of(c).get(key) if foreign_streak(c) in ("buy", "sell") else None


def flow_grade(c):
    f = flow_of(c)
    if not f:
        return None
    if foreign_streak(c) in ("buy", "sell") and f.get("grade"):
        return f"{f['side']}_{f['grade']}"
    return "none"


def dividend_yield(c):
    d = c["m"].get("dividend") or {}
    if d.get("status") == "none":
        return "none"
    return band(dividend_of(c).get("yield"), ("trap", DIVIDEND["yield"]["trap"]), ("high", DIVIDEND["yield"]["min"]), ("mid", 1.5), ("low", 0))


def net_debt(c):
    value = (c["m"].get("balance") or {}).get("net_debt")
    return None if value is None else "cash" if value <= 0 else "debt"


def flag(value, yes="yes", no="no"):
    return None if value is None else yes if value else no


def metric(key):
    return lambda c: c["m"].get(key)


# (key, name, what it is, value of a company, [(value, label, explanation)])
GROUPS = [
    ("기본", [
        ("market", "시장", "상장된 시장", lambda c: c["market"], [
            ("KR", "한국", "KOSPI200·KOSDAQ50 과 관심 종목"), ("US", "미국", "S&P500·NASDAQ100 과 관심 종목")]),
        ("index", "지수", "속한 지수 (여러 곳에 속할 수 있음)", lambda c: c["groups"], [
            ("KOSPI200", "KOSPI200", "한국 대표 200종목"), ("KOSDAQ50", "KOSDAQ50", "코스닥 시가총액 상위 50"),
            ("S&P500", "S&P500", "미국 대형 500"), ("NASDAQ100", "NASDAQ100", "나스닥 비금융 대형 100"), ("관심", "관심", "직접 고른 종목")]),
        ("class", "재무 판정", "analyze.py 의 규칙 판정", lambda c: c["class"], [
            ("BUY", LABELS["BUY"], "수익성·안전성·성장·가격·추세를 모두 통과"), ("WATCH", LABELS["WATCH"], "좋지만 가격·부채·추세 중 하나가 부족"),
            ("HOLD", LABELS["HOLD"], "어느 조건에도 해당하지 않음"), ("SELL", LABELS["SELL"], "이익 급감·적자·고평가가 하락 추세와 겹침"),
            ("AVOID", LABELS["AVOID"], "감사의견·적자 지속 등 재무 위험"), ("NODATA", LABELS["NODATA"], "자료 부족")]),
        ("cyclical", "경기 민감", "경기에 따라 이익이 크게 오르내리는 업종인지", lambda c: flag(c["cyclical"]), [
            ("yes", "경기 민감", "반도체·화학·조선 등. 이익 정점에서 PER 이 낮아 보일 수 있음"), ("no", "그 밖", "경기 영향이 상대적으로 작음")]),
    ]),
    ("성장·수익성", [
        ("rev", "매출 성장", "최근 4개 분기 매출 ÷ 그 전 4개 분기", lambda c: band(c["m"].get("rev_growth"), ("high", 15), ("mid", 5), ("low", 0), ("down", -1e18)), [
            ("high", "15% 이상", "빠르게 커지는 중"), ("mid", "5~15%", "성장으로 보는 수준"), ("low", "0~5%", "거의 제자리"), ("down", "감소", "매출이 줄어듦")]),
        ("op", "영업이익 성장", "최근 4개 분기 영업이익의 전년 대비", lambda c: band(c["m"].get("op_growth"), ("high", 20), ("up", 0), ("down", -20), ("crash", -1e18)), [
            ("high", "20% 이상 증가", "이익이 크게 늘어남"), ("up", "0~20% 증가", "늘어남"), ("down", "0~20% 감소", "줄어듦"),
            ("crash", "20% 넘게 감소", "매도 검토 조건의 하나")]),
        ("margin", "영업이익률", "영업이익 ÷ 매출", lambda c: band(c["m"].get("op_margin"), ("high", 15), ("mid", 8), ("low", 0), ("loss", -1e18)), [
            ("high", "15% 이상", "가격 결정력이 강한 편"), ("mid", "8~15%", "기본선 이상"), ("low", "0~8%", "얇은 이익"), ("loss", "영업적자", "본업에서 손실")]),
        ("roe", "ROE", "순이익 ÷ 자본", lambda c: band(c["m"].get("roe"), ("high", 15), ("mid", 12), ("low", 0), ("loss", -1e18)), [
            ("high", "15% 이상", "자본을 잘 굴림"), ("mid", "12~15%", "양호 기준선"), ("low", "0~12%", "낮은 편"), ("loss", "마이너스", "순손실")]),
    ]),
    ("안전성·현금", [
        ("debt", "부채비율", "부채 ÷ 자본", lambda c: below(c["m"].get("debt_ratio"), ("low", 100), ("mid", 200), ("high", 1e18)), [
            ("low", "100% 이하", "빚이 자본보다 적음"), ("mid", "100~200%", "기본선 안"), ("high", "200% 초과", "빚 부담이 큼 (업종 특성 확인)")]),
        ("netdebt", "순차입금", "차입금 − 현금·단기금융자산", net_debt, [
            ("cash", "순현금", "빚보다 현금이 많음"), ("debt", "순차입", "현금보다 빚이 많음")]),
        ("quality", "이익의 질", "영업현금흐름 ÷ 순이익", lambda c: band(c["m"].get("cash_conversion"), ("high", 1), ("mid", 0.8), ("low", -1e18)), [
            ("high", "1배 이상", "장부 이익보다 현금이 더 들어옴"), ("mid", "0.8~1배", "대체로 따라옴"), ("low", "0.8배 미만", "매출채권·재고·평가이익 확인")]),
        ("fcf", "FCF 수익률", "(영업현금흐름 − 설비투자) ÷ 시가총액", lambda c: band(c["m"].get("fcf_yield"), ("high", 8), ("mid", 3), ("low", 0), ("minus", -1e18)), [
            ("high", "8% 이상", "가격 대비 현금 창출이 큼"), ("mid", "3~8%", "보통"), ("low", "0~3%", "적음"), ("minus", "마이너스", "투자가 영업현금흐름보다 많음")]),
        ("review", "주석 재평가", "주석의 숫자로 다시 본 결과 (읽은 회사만)", lambda c: (c["m"].get("review") or {}).get("result", "NOT_READ"), [
            ("KEEP", "유지", "주석에서 판정을 흔들 숫자를 찾지 못함"), ("CAUTION", "주의", "확인할 부담이 있음"), ("REVIEW", "재검토", "판정을 다시 따져야 함"),
            ("UNKNOWN", "판단 불가", "필요한 숫자를 확인하지 못함"), ("NOT_READ", "읽지 않음", "아직 주석을 읽지 않은 회사")]),
    ]),
    ("가격·추세", [
        ("per", "PER", "시가총액 ÷ 최근 4개 분기 순이익", lambda c: None if c["m"].get("per") is None or c["m"]["per"] <= 0 else below(c["m"]["per"], ("p10", 10), ("p20", 20), ("p40", 40), ("p99", 1e18)), [
            ("p10", "10배 이하", "이익 대비 쌈. 일시적 이익인지 확인"), ("p20", "10~20배", "부담 낮음"), ("p40", "20~40배", "성장 기대가 반영"), ("p99", "40배 초과", "기대가 매우 큼")]),
        ("pbr", "PBR", "시가총액 ÷ 자본", lambda c: None if c["m"].get("pbr") is None or c["m"]["pbr"] <= 0 else below(c["m"]["pbr"], ("b1", 1), ("b2", 2), ("b5", 5), ("b99", 1e18)), [
            ("b1", "1배 이하", "순자산보다 싸게 거래"), ("b2", "1~2배", "보통 이하"), ("b5", "2~5배", "수익성 기대 반영"), ("b99", "5배 초과", "순자산 대비 비쌈")]),
        ("ma200", "200일 평균", "현재가와 200거래일 평균", lambda c: flag(c["m"].get("above_200d"), "above", "below"), [
            ("above", "평균 위", "장기 상승 흐름"), ("below", "평균 아래", "장기 하락 흐름")]),
        ("high", "고점 대비", "1년 최고가에서 내려온 폭", lambda c: band(c["m"].get("from_high"), ("near", -10), ("mid", -30), ("deep", -1e18)), [
            ("near", "10% 이내", "고점 근처"), ("mid", "10~30% 아래", "조정 중"), ("deep", "30% 넘게 아래", "크게 하락")]),
        ("rs", "상대강도", "같은 시장 안의 주가 강도 순위 (99가 가장 강함)", lambda c: band(c["m"].get("rs_rank"), ("strong", 80), ("mid", 50), ("weak", 0)), [
            ("strong", "80 이상", "시장보다 강함"), ("mid", "50~80", "중간 이상"), ("weak", "50 미만", "시장보다 약함")]),
        ("signal", "매도 신호", "켜진 매도 신호의 가장 높은 단계", sell_step, [
            ("none", "없음", "켜진 신호 없음"), ("check", "점검까지", "가벼운 확인 신호만"), ("warn", "경계까지", "추세·이익이 꺾이는 신호"),
            ("sell", "매도 검토", "이익 급감·적자·고평가 규칙에 걸림")]),
    ]),
    ("배당", [
        ("dyield", "배당수익률", "연 정규 배당 ÷ 현재가", dividend_yield, [
            ("trap", f"{DIVIDEND['yield']['trap']}% 이상", "함정 의심: 주가 급락이나 배당 삭감 예정일 수 있음"),
            ("high", f"{DIVIDEND['yield']['min']}~{DIVIDEND['yield']['trap']}%", "배당주 선별 대상"), ("mid", f"1.5~{DIVIDEND['yield']['min']}%", "보통"),
            ("low", "1.5% 미만", "배당은 작음"), ("none", "배당 없음", "최근 2년 배당이 없음")]),
        ("dsafe", "배당 안전성", "배당성향·이자보상·감소 이력", lambda c: dividend_of(c).get("safety"), [
            ("안전", "안전", "모든 항목 통과"), ("주의", "주의", "주의 항목 있음"), ("위험", "위험", "미달 항목 있음"),
            ("확인 불가", "확인 불가", "핵심 항목을 계산하지 못함"), ("업종 확인", "업종 확인", "리츠·부동산")]),
        ("dpick", "배당주 선별", "Kanchi 방식 (수익률 기준을 넘는 곳만)", lambda c: dividend_of(c).get("selection"), [
            ("통과", "통과", "수익률·안전성·성장·무삭감 모두 충족"), ("조건부", "조건부", "안전성에 주의 항목"), ("함정 의심", "함정 의심", "수익률이 지나치게 높음"),
            ("확인 불가", "확인 불가", "판단할 자료 부족"), ("미달", "미달", "조건 하나 이상 미달")]),
        ("dwatch", "배당 감시", "보유 중이라면 다시 볼 상태", lambda c: dividend_of(c).get("state"), [
            ("OK", "정상", "걸리는 것 없음"), ("WARN", "주의", "다음 점검 때 확인"), ("REVIEW", "재검토", "바로 확인")]),
        ("dgrow", "3년 배당 성장", "주당 배당의 연평균 증가율", lambda c: band(dividend_of(c).get("cagr3"), ("fast", 12), ("up", 5), ("flat", 0), ("down", -1e18)), [
            ("fast", "연 12% 이상", "빠르게 늘림"), ("up", "5~12%", "꾸준히 늘림"), ("flat", "0~5%", "거의 그대로"), ("down", "감소", "줄었음")]),
        ("dyears", "연속 배당", "배당이 끊기지 않은 햇수", lambda c: band(dividend_of(c).get("streak_years"), ("long", 10), ("mid", 5), ("short", 0)), [
            ("long", "10년 이상", "오래 이어 옴"), ("mid", "5~9년", "5년 점검 가능"), ("short", "5년 미만", "이력이 짧음")]),
        ("dtime", "매수 시점", "수익률이 5년 평균보다 0.5%p 이상 높은지", lambda c: None if dividend_of(c).get("average_yield") is None else flag(dividend_of(c)["timing"]), [
            ("yes", "충족", "과거 평균보다 높은 수익률. 이유가 위험인지 확인"), ("no", "아님", "평균 수준 이하")]),
        ("rsi", "RSI(14)", "최근 14일 오르내림의 강도 (배당주만 계산)", lambda c: below(dividend_of(c).get("rsi"), ("low", DIVIDEND["growth"]["rsi"]), ("mid", 70), ("high", 100)), [
            ("low", f"{DIVIDEND['growth']['rsi']} 이하", "단기에 많이 눌림"), ("mid", "40~70", "보통"), ("high", "70 초과", "단기 과열")]),
    ]),
    ("외국인 수급·거래량 (한국)", [
        ("fstreak", "연속 매매", f"외국인 순매수·순매도가 {flow.RULES['streak_days']}거래일 이상", foreign_streak, [
            ("buy", "연속 순매수", "사는 흐름이 이어짐"), ("sell", "연속 순매도", "파는 흐름이 이어짐"), ("none", "해당 없음", "연속이 아님")]),
        ("fstrength", "수급 강도", "연속 기간 외국인 순매수·매도 금액 ÷ 거래대금", lambda c: band(running(c, "intensity"), ("high", 20), ("mid", flow.RULES["intensity_pct"]), ("low", 0)), [
            ("high", "20% 이상", "거래의 큰 몫이 외국인의 한쪽 매매"), ("mid", f"{flow.RULES['intensity_pct']}~20%", "검토 기준 이상"), ("low", f"{flow.RULES['intensity_pct']}% 미만", "약함")]),
        ("volume", "거래량(대금) 변화", f"연속 기간 하루 평균 거래대금 ÷ 직전 {flow.RULES['volume_base_days']}일 평균", lambda c: band(running(c, "volume"), ("burst", 1.5), ("up", 1.0), ("down", 0)), [
            ("burst", "1.5배 이상", "거래가 크게 늘며 나타난 매매. 순매도라면 이후 더 내린 편"), ("up", "1~1.5배", "평소보다 조금 늘어남"),
            ("down", "1배 미만", "거래가 줄어든 가운데의 매매. 순매수라면 신호가 약했음")]),
        ("fgrade", "수급 검토", "수급 조건과 기업 상태를 함께 본 결과", flow_grade, [
            ("buy_review", "매수 검토", "순매수 + 강도·거래·기관·추세 + 재무 양호"), ("sell_review", "매도 검토", "순매도 + 강도·거래·기관·추세 + 기업 약화"),
            ("buy_flow", "순매수, 수급만", "수급 조건은 충족, 재무 판정이 부족"), ("sell_flow", "순매도, 수급만", "수급 조건은 충족, 기업은 약하지 않음"),
            ("none", "해당 없음", "조건 미달 또는 연속 아님")]),
    ]),
]

COLUMNS = ["종목", "시장", "재무 판정", "PER", "PBR", "ROE%", "영업이익 성장%", "부채비율%", "배당수익률%", "배당 안전성", "외국인(일)", "거래대금 배수"]

SCRIPT = """<script>
(()=>{
const boxes=[...document.querySelectorAll('select[data-key]')], rows=[...document.querySelectorAll('#found tbody tr')];
const data=JSON.parse(document.getElementById('values').textContent);
const apply=()=>{
 const chosen=boxes.filter(b=>b.value).map(b=>[b.dataset.key,b.value]);
 let n=0;
 rows.forEach(r=>{const v=data[r.dataset.code];
  r.hidden=!chosen.every(([k,x])=>Array.isArray(v[k])?v[k].includes(x):v[k]===x); n+=!r.hidden});
 document.getElementById('count').textContent=n;
 document.getElementById('chosen').textContent=chosen.length?boxes.filter(b=>b.value).map(b=>b.dataset.name+': '+b.selectedOptions[0].text).join(' · '):'선택 없음';
 boxes.forEach(b=>{b.parentNode.classList.toggle('on',!!b.value);b.parentNode.querySelector('.explain').textContent=b.selectedOptions[0].title});
 history.replaceState(null,'',chosen.length?'#'+new URLSearchParams(chosen):location.pathname+location.search);
};
const saved=new URLSearchParams(location.hash.slice(1));
boxes.forEach(b=>{const x=saved.get(b.dataset.key); if(x&&[...b.options].some(o=>o.value===x)) b.value=x; b.addEventListener('change',apply)});
document.getElementById('reset').onclick=()=>{boxes.forEach(b=>b.value='');apply()};
apply();
})();
</script>"""

STYLE = """<style>.boxes{display:grid;grid-template-columns:repeat(auto-fill,minmax(15em,1fr));gap:.6em;margin:.4em 0 1em}
.box{border:1px solid #8886;border-radius:6px;padding:.4em .6em}.box.on{border:2px solid var(--s1)}.box select{width:100%}
.box b{display:block}.explain{display:block;color:#888;font-size:12px;min-height:2.6em;line-height:1.3}
#bar{position:sticky;top:0;background:Canvas;padding:.4em 0;border-bottom:1px solid #8886}</style>"""


def values_of(c):
    """{box key: value of the company}; unknown values are left out."""
    found = {}
    for _, boxes in GROUPS:
        for key, _, _, value, _ in boxes:
            result = value(c)
            if result is not None:
                found[key] = result
    return found


def cell(text, value=None, cls=""):
    data = f" data-v='{value}'" if value is not None else ""
    return f"<td class='{cls}'{data}>{text}</td>"


def number(value, digits=1):
    return cell("-", cls="n") if value is None else cell(f"{value:,.{digits}f}", value, "n")


def result_row(c):
    m, d, f = c["m"], dividend_of(c), flow_of(c)
    streak = f.get("days", 0) * f.get("direction", 0) if foreign_streak(c) in ("buy", "sell") else None
    cells = [
        cell(f"<a href='c/{escape(c['code'])}.html'>{escape(c['name'])}</a>"), cell("한국" if c["market"] == "KR" else "미국"),
        cell(LABELS[c["class"]], cls=c["class"]), number(m.get("per")), number(m.get("pbr"), 2), number(m.get("roe")),
        number(m.get("op_growth")), number(m.get("debt_ratio"), 0), number(d.get("yield"), 2), cell(d.get("safety") or "-"),
        cell("-", cls="n") if streak is None else cell(f"{streak:+d}", streak, "n"),
        number(running(c, "volume"), 2),
    ]
    return f"<tr data-code='{escape(c['code'])}'>{''.join(cells)}</tr>"


def box(key, name, how, options):
    items = f"<option value='' title='{escape(how, quote=True)}'>전체</option>" + "".join(
        f"<option value='{escape(v, quote=True)}' title='{escape(label + ': ' + text, quote=True)}'>{escape(label)}</option>" for v, label, text in options)
    return (f"<label class=box><b>{escape(name)}</b><select data-key='{key}' data-name='{escape(name, quote=True)}'>{items}</select>"
            "<span class=explain></span></label>")


def body(companies):
    """companies: [{code, name, market, class, cyclical, groups, m, latest_flow}]."""
    out = [STYLE, "<p>선택한 조건을 <b>모두</b> 만족하는 종목만 보여 줍니다. 각 상자 아래에 선택한 값의 뜻이 나옵니다. "
           "값을 알 수 없는 종목(자료 없음, 배당 없는 곳의 배당 항목, 미국의 외국인 수급 등)은 그 상자를 고르면 빠집니다. "
           "고른 상태는 주소에 남아 즐겨찾기할 수 있습니다.</p>"]
    for title, boxes in GROUPS:
        out.append(f"<h3>{escape(title)}</h3><div class=boxes>" + "".join(box(k, n, h, o) for k, n, h, _, o in boxes) + "</div>")
    out.append("<div id=bar><button id=reset type=button>선택 지우기</button> <b><span id=count></span>개</b> / "
               f"{len(companies)}개 <span class=note id=chosen></span></div>")
    out.append("<div class=scroll><table class=sort id=found><thead><tr>" + "".join(f"<th>{escape(h)}</th>" for h in COLUMNS)
               + "</tr></thead><tbody>" + "".join(result_row(c) for c in sorted(companies, key=lambda c: c["name"])) + "</tbody></table></div>")
    explain = "".join(
        f"<tr><td>{escape(name)}</td><td class=w>{escape(how)}</td><td>{escape(label)}</td><td class=w>{escape(text)}</td></tr>"
        for _, boxes in GROUPS for _, name, how, _, options in boxes for _, label, text in options)
    out.append("<details><summary>선택 값 설명 전체</summary><table><thead><tr><th>항목</th><th>계산</th><th>선택 값</th><th>뜻</th></tr></thead>"
               f"<tbody>{explain}</tbody></table></details>")
    data = json.dumps({c["code"]: values_of(c) for c in companies}, ensure_ascii=False).replace("<", "\\u003c")
    out.append(f"<script type='application/json' id=values>{data}</script>{SCRIPT}")
    return "".join(out)
