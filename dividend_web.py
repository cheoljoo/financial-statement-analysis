"""Screens and company page sections for dividend.py. The values are in each company's metrics."""

from html import escape

import flow
from analyze import LABELS
from dividend import RULES, holdings

# (file, name in the menu)
MENU = [
    ("dividend_safety.html", "배당 안전성"),
    ("dividend_stocks.html", "배당주"),
    ("dividend_watch.html", "배당 감시"),
    ("dividend_timing.html", "매수 시점"),
    ("foreign.html", "외국인 매매"),
]
MARKS = {"pass": "✓", "caution": "△", "fail": "✗", "unknown": "?", "na": "-"}
WORDS = {"pass": "통과", "caution": "주의", "fail": "미달", "unknown": "확인 불가", "na": "해당 없음"}
CHECKS = [
    ("payout_ni", "순이익 대비 배당성향"),
    ("payout_fcf", "잉여현금흐름 대비 배당성향"),
    ("coverage", "이자보상배율"),
    ("cut", "배당 감소"),
    ("net_debt", "순차입금 추세"),
]
STATE_TEXT = {"REVIEW": "재검토", "WARN": "주의", "OK": "정상"}
# the row colours of the verdicts, reused
SHADE = {"안전": "BUY", "주의": "WATCH", "위험": "AVOID", "통과": "BUY", "조건부": "WATCH", "함정 의심": "SELL", "미달": "AVOID",
         "REVIEW": "AVOID", "WARN": "WATCH", "OK": ""}
NOTE = ("<p class=note>배당 판단은 위의 BUY·SELL 판정과 따로입니다. 기준값은 dividend_rules.json, 뜻은 지표 읽는 법의 "
        "'배당 기준'에 있습니다. 배당은 배당락일 기준 주당 금액(분할 반영, 특별배당 제외)이며, 수익률은 세전입니다.</p>")


def table(head, rows, empty="해당 없음"):
    if not rows:
        return f"<p>{empty}</p>"
    return ("<div class=scroll><table class=sort><thead><tr>" + "".join(f"<th>{escape(h)}</th>" for h in head)
            + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")


def cell(text, cls="", value=None):
    data = f" data-v='{value}'" if value is not None else ""
    return f"<td class='{cls}'{data}>{text}</td>"


def number(value, digits=1, suffix=""):
    return cell("-", "n") if value is None else cell(f"{value:,.{digits}f}{suffix}", "n", value)


def per_share(value, market):
    return "-" if value is None else f"{value:,.0f}원" if market == "KR" else f"${value:,.2f}"


def row(cells, shade=""):
    return f"<tr class='{shade}'>{''.join(cells)}</tr>"


def link(c):
    return cell(f"<a href='c/{escape(c['code'])}.html'>{escape(c['name'])}</a>") + cell("한국" if c["market"] == "KR" else "미국")


def mark(check):
    status, text = check
    return cell(f"{MARKS[status]} {escape(text)}", "", ["fail", "caution", "unknown", "na", "pass"].index(status))


def paying(companies):
    return [c for c in companies if c["d"] and c["d"]["status"] == "paying"]


def by_yield(chosen):
    return sorted(chosen, key=lambda c: -(c["d"]["yield"] or 0))


def fold(title, count, inside, open_=False):
    return f"<details{' open' if open_ else ''}><summary>{escape(title)} ({count})</summary>{inside}</details>"


# ---- 1. safety

def safety_page(companies):
    head = ["종목", "시장", "안전성", "수익률%", *[name for _, name in CHECKS], "3년 배당성장%", "연속 배당(년)"]

    def lines(chosen):
        return [row([link(c), cell(c["d"]["safety"]), number(c["d"]["yield"], 2), *[mark(c["d"]["checks"][k]) for k, _ in CHECKS],
                     number(c["d"]["cagr3"]), number(c["d"]["streak_years"], 0)], SHADE.get(c["d"]["safety"], "")) for c in chosen]

    found = paying(companies)
    body = NOTE + (
        f"<p>최근 2년 안에 배당한 {len(found)}개. 배당 이력이 없는 {sum(bool(c['d']) and c['d']['status'] == 'none' for c in companies)}개는 뺐습니다. "
        f"이력을 확인하지 못한 곳: {escape(', '.join(c['name'] for c in companies if c['d'] and c['d']['status'] == 'unknown') or '없음')}</p>"
        "<p class=note>안전: 모든 항목 통과 / 주의: 주의 항목 있음 / 위험: 미달 항목 있음 / 확인 불가: 핵심 항목을 계산하지 못함 / "
        "업종 확인: 리츠·부동산처럼 이 기준이 맞지 않음</p>")
    for label in ("안전", "주의", "위험", "확인 불가", "업종 확인"):
        chosen = by_yield([c for c in found if c["d"]["safety"] == label])
        body += fold(label, len(chosen), table(head, lines(chosen)), label == "안전")
    return body


# ---- 2. dividend stocks

def stocks_page(companies):
    head = ["종목", "시장", "결과", "수익률%", "연 배당", "안전성", "매출 추세", "순이익 추세", "배당 감소", "3년 배당성장%",
            "PER", "PBR", "RSI(14)"]

    def lines(chosen):
        return [row([
            link(c), cell(c["d"]["selection"] or "-"), number(c["d"]["yield"], 2), cell(per_share(c["d"]["rate"], c["market"]), "n", c["d"]["rate"]),
            cell(c["d"]["safety"]), *[mark(c["d"]["growth"][k]) for k in ("revenue", "earnings", "dividend")],
            number(c["d"]["cagr3"]), number(c["d"]["per"]), number(c["d"]["pbr"], 2), number(c["d"]["rsi"], 0),
        ], SHADE.get(c["d"]["selection"], "")) for c in chosen]

    found = paying(companies)
    low, trap = RULES["yield"]["min"], RULES["yield"]["trap"]
    body = NOTE + (
        f"<p>Kanchi 방식: 수익률 {low}% 이상({trap}% 이상은 함정 의심), 안전성, 5년 매출·순이익 증가, 5년간 배당 감소 없음. "
        "통과는 모두 충족, 조건부는 안전성에 주의 항목이 있는 경우입니다. 5년 EPS 대신 순이익을 씁니다(주식 수 이력이 없음).</p>")
    for label in ("통과", "조건부", "함정 의심", "확인 불가", "미달"):
        chosen = by_yield([c for c in found if c["d"]["selection"] == label])
        body += fold(f"수익률 {low}% 이상 · {label}", len(chosen), table(head, lines(chosen)), label in ("통과", "조건부"))
    value, growth = RULES["value"], RULES["growth"]
    cheap = by_yield([
        c for c in found
        if (c["d"]["yield"] or 0) >= low and c["d"]["per"] and 0 < c["d"]["per"] <= value["per"]
        and c["d"]["pbr"] and 0 < c["d"]["pbr"] <= value["pbr"] and (c["d"]["cagr3"] or -1) >= value["div_cagr_3y"]
        and c["d"]["growth"]["revenue"][0] == "pass" and c["d"]["growth"]["earnings"][0] == "pass"
    ])
    pullback = by_yield([
        c for c in found
        if (c["d"]["cagr3"] or 0) >= growth["div_cagr_3y"] and (c["d"]["yield"] or 0) >= growth["min_yield"]
        and c["d"]["rsi"] is not None and c["d"]["rsi"] <= growth["rsi"]
    ])
    body += "<h2>참고: 다른 선별 기준</h2>" + fold(
        f"싸고 배당이 많은 곳 (PER≤{value['per']}, PBR≤{value['pbr']}, 3년 배당 연 {value['div_cagr_3y']}% 이상 증가)",
        len(cheap), table(head, lines(cheap))) + fold(
        f"배당이 빨리 늘다가 눌린 곳 (3년 연 {growth['div_cagr_3y']}% 이상, 수익률 {growth['min_yield']}% 이상, RSI≤{growth['rsi']})",
        len(pullback), table(head, lines(pullback)))
    return body


# ---- 3. monitoring

def watch_page(companies, changes):
    """changes: [(recorded_at, code, state, [reasons])] newest first."""
    names = {c["code"]: c for c in companies}
    held = [names[code] for code in holdings() if code in names]
    head = ["종목", "시장", "상태", "수익률%", "이유"]

    def lines(chosen):
        out = []
        for c in chosen:
            d = c["d"]
            if not d or d["status"] != "paying":
                out.append(row([link(c), cell("-"), number(None), cell("최근 2년 배당 이력 없음", "w")]))
                continue
            out.append(row([link(c), cell(STATE_TEXT[d["state"]], "", ["OK", "WARN", "REVIEW"].index(d["state"])), number(d["yield"], 2),
                            cell(escape("; ".join(d["state_reasons"])) or "-", "w")], SHADE[d["state"]]))
        return out

    body = NOTE + ("<p>자동으로 팔지 않습니다. <b>재검토</b>는 바로 사람이 확인할 것, <b>주의</b>는 다음 점검 때 볼 것(추가 매수 보류)입니다.</p>")
    if held:
        body += "<h2>보유 종목</h2>" + table(head, lines(held))
    else:
        body += "<p class=note>보유 종목만 따로 보려면 data/holdings.txt 에 종목 코드를 한 줄에 하나씩 적으세요 (저장소에 올라가지 않습니다).</p>"
    found = paying(companies)
    for label in ("REVIEW", "WARN"):
        chosen = by_yield([c for c in found if c["d"]["state"] == label])
        body += fold(STATE_TEXT[label], len(chosen), table(head, lines(chosen)), label == "REVIEW")
    items = [row([cell(when[:10]), *([link(names[code])] if code in names else [cell(escape(code)), cell("-")]), cell(STATE_TEXT[state]),
                  cell(escape("; ".join(reasons)) or "-", "w")]) for when, code, state, reasons in changes]
    body += "<h2>상태 변화 기록</h2>" + table(["날짜", "종목", "시장", "상태", "이유"], items, "아직 변화가 없습니다")
    return body


# ---- 4. entry timing

def timing_page(companies):
    head = ["종목", "시장", "현재 수익률%", "5년 평균%", "차이(%p)", "현재가", "기준 가격", "안전성", "감시 상태", "RSI(14)"]

    def lines(chosen):
        return [row([
            link(c), number(c["d"]["yield"], 2), number(c["d"]["average_yield"], 2), number(c["d"]["yield_gap"], 2),
            cell(per_share(c["d"]["price"], c["market"]), "n", c["d"]["price"]),
            cell(per_share(c["d"]["target_price"], c["market"]), "n", c["d"]["target_price"]),
            cell(c["d"]["safety"]), cell(STATE_TEXT[c["d"]["state"]]), number(c["d"]["rsi"], 0),
        ], SHADE.get(c["d"]["safety"], "")) for c in chosen]

    alpha = RULES["timing"]["alpha_pp"]
    found = paying(companies)
    chosen = sorted((c for c in found if c["d"]["timing"]), key=lambda c: -c["d"]["yield_gap"])
    good = [c for c in chosen if c["d"]["safety"] == "안전" and c["d"]["state"] != "REVIEW"]
    other = [c for c in chosen if c not in good]
    withheld = sum(c["d"]["average_yield"] is None for c in found)
    return NOTE + (
        f"<p>현재 배당수익률이 최근 5년(월말 {RULES['timing']['months']}개) 평균보다 {alpha}%p 이상 높은 곳입니다. 기준 가격은 그 조건이 되는 가격입니다. "
        f"배당 이력이나 주가가 모자라 평균을 내지 않은 곳: {withheld}개.</p>"
    ) + fold("조건 충족 · 배당 안전", len(good), table(head, lines(good)), True) + fold(
        "조건 충족 · 먼저 따져볼 것 (수익률이 높아진 이유가 위험일 수 있음)", len(other), table(head, lines(other)))


# ---- 5. foreign investors

def eok(value):
    return cell("-", "n") if value is None else cell(f"{value / 1e8:,.0f}", "n", value)


def condition(check):
    _, ok, text = check
    return cell(f"{'✓' if ok else '✗'} {escape(text)}", "", int(ok))


def foreign_conditions():
    r = flow.RULES
    common = f"{r['streak_days']}거래일 이상 연속, 거래대금의 {r['intensity_pct']}% 이상, 기관도 같은 방향"
    volume = lambda side: f"그 기간 거래대금이 직전 {r['volume_base_days']}일 평균의 {r['volume_ratio'][side]}배 이상"
    return (
        f"<ul><li><b>매수 검토:</b> 외국인 순매수 {common}, {volume('buy')}, 주가가 {r['ma_days']}일 평균 위, 재무 판정이 "
        f"{'·'.join(LABELS[k] for k in r['buy_classes'])}</li>"
        f"<li><b>매도 검토 (보유 중이라면):</b> 외국인 순매도 {common}, {volume('sell')}, 주가가 {r['ma_days']}일 평균 아래, 재무 판정이 "
        f"{'·'.join(LABELS[k] for k in r['sell_classes'])} 이거나 매도 신호({'·'.join(r['sell_signal_steps'])}) 있음</li></ul>"
    )


WARNING = (
    "<p class=WATCH><b>수급만 보고 사고팔 근거는 확인되지 않았습니다.</b> 2026-05~11 자료로 확인했을 때 연속 순매수만으로는 이후 수익률 차이가 "
    "없었고, 수급 조건을 모두 채운 순매수는 전체 평균을 조금 앞섰지만 우연과 구별되지 않았습니다. 연속 순매도 종목은 오히려 평균보다 "
    "덜 내렸습니다. 거래가 늘며 나타난 경우가 줄며 나타난 경우보다 방향이 맞는 편이었으나 이것도 확실한 수준은 아닙니다"
    " (거래대금 기준값은 같은 자료를 보고 정했습니다). 기업 상태 조건은 과거 시점의 판정이 없어 확인하지 못했습니다. 다시 따져볼 곳을 고르는 용도로만 쓰세요.</p>"
)


def foreign_page(companies, signals_seen=()):
    """signals_seen: [(date, code, side, close)] of the recorded reviews, newest first."""
    head = ["종목", "연속(일)", "시작일", "외국인 누적(억원)", "강도", "거래 동반", "기관 동행", "가격 추세", "기업 상태", "판정", "PER", "PBR", "ROE%",
            "영업이익 성장%", "지분율%"]
    days = flow.RULES["streak_days"]
    have = [c for c in companies if c["f"]]
    latest = max((c["f"]["date"] for c in have), default="")
    running = [c for c in have if c["f"]["side"] and c["f"]["date"] == latest]
    names = {c["code"]: c for c in companies}

    def lines(chosen):
        out = []
        for c in sorted(chosen, key=lambda c: -(c["f"]["intensity"] or 0)):
            f, m = c["f"], c.get("m") or {}
            out.append(row([
                cell(f"<a href='c/{escape(c['code'])}.html'>{escape(c['name'])}</a>"), number(f["days"], 0), cell(f["start"]),
                eok(f["amount"]), *[condition(x) for x in f["checks"]], cell(LABELS.get(f["label"], "-"), f["label"]),
                number(m.get("per")), number(m.get("pbr"), 2), number(m.get("roe")), number(m.get("op_growth")), number(f["ratio"], 2),
            ]))
        return out

    def pick(side, grade):
        return [c for c in running if c["f"]["side"] == side and c["f"]["grade"] == grade]

    body = WARNING + foreign_conditions() + (
        f"<p>기준일 {latest}, 수급 자료가 있는 한국 종목 {len(have)}개. 연속 {days}일 이상인 곳 {len(running)}개. "
        "지분율 이력은 2026-09-28부터 있습니다.</p>")
    for side, grade, title, opened in (
        ("buy", flow.REVIEW, "매수 검토", True),
        ("sell", flow.REVIEW, "매도 검토 (보유 중이라면)", True),
        ("buy", flow.FLOW_ONLY, "순매수 · 수급 조건만 충족 (기업 상태 미달)", False),
        ("sell", flow.FLOW_ONLY, "순매도 · 수급 조건만 충족 (기업은 약하지 않음)", False),
        ("buy", None, f"연속 순매수 {days}일 이상 · 그 밖", False),
        ("sell", None, f"연속 순매도 {days}일 이상 · 그 밖", False),
    ):
        chosen = pick(side, grade)
        body += fold(title, len(chosen), table(head, lines(chosen)), opened)
    items = [row([cell(when), *([link(names[code])] if code in names else [cell(escape(code)), cell("-")]),
                  cell("매수 검토" if side == "buy" else "매도 검토"),
                  cell("-" if close is None else f"{close:,.0f}원", "n", close),
                  cell("-" if code not in names or not names[code].get("price") else f"{(names[code]['price'] / close - 1) * 100:+.1f}%", "n")])
             for when, code, side, close in signals_seen]
    body += "<h2>검토 기록</h2>" + table(["신호일", "종목", "시장", "구분", "당시 종가", "이후 주가 변화"], items, "아직 없습니다")
    return body


def pages(companies, changes, signals_seen=()):
    """{file name: (title, body)}. companies: [{code, name, market, d, f[, m, price]}]."""
    return {
        "dividend_safety.html": ("배당 안전성", safety_page(companies)),
        "dividend_stocks.html": ("배당주", stocks_page(companies)),
        "dividend_watch.html": ("배당 감시", watch_page(companies, changes)),
        "dividend_timing.html": ("배당 매수 시점", timing_page(companies)),
        "foreign.html": ("외국인 연속 매매", foreign_page(companies, signals_seen)),
    }


# ---- the company page

def company_section(m, market):
    d = m.get("dividend")
    if not d:
        return ""
    head = "<h2>배당</h2>"
    if d["status"] == "none":
        return head + "<p>최근 2년 배당 이력이 없습니다.</p>"
    if d["status"] == "unknown":
        return head + "<p>배당 이력을 확인하지 못했습니다 (공시에는 지급액이 있거나 내려받기에 실패).</p>"
    average = "-" if d["average_yield"] is None else f"{d['average_yield']:.2f}%"
    lead = (
        f"<p class='{SHADE.get(d['safety'], '')}'><b>안전성: {d['safety']}</b> · <b>감시: {STATE_TEXT[d['state']]}</b>"
        + (f" · <b>배당주 선별: {d['selection']}</b>" if d["selection"] else "")
        + (" · <b>매수 시점 조건 충족</b>" if d["timing"] else "") + "</p>"
        f"<p>연 배당 {per_share(d['rate'], market)}, 수익률 {d['yield']:.2f}% (5년 평균 {average}), 연속 배당 {d['streak_years']}년, "
        f"마지막 배당락 {d['last_date']} {per_share(d['last_amount'], market)}"
        + (f", 최근 1년 특별배당 {per_share(d['special_year'], market)} (수익률에서 제외)" if d["special_year"] else "")
        + ("" if d["target_price"] is None else f", 매수 시점 기준 가격 {per_share(d['target_price'], market)}") + "</p>"
    )
    if d["state_reasons"]:
        lead += "<ul>" + "".join(f"<li>{escape(r)}</li>" for r in d["state_reasons"]) + "</ul>"
    names = [*CHECKS, ("revenue", "5년 매출 추세"), ("earnings", "5년 순이익 추세")]
    values = {**d["checks"], **{k: d["growth"][k] for k in ("revenue", "earnings")}}
    checks = table(["점검", "결과", "값"], [
        row([cell(name), cell(f"{MARKS[values[k][0]]} {WORDS[values[k][0]]}"), cell(escape(values[k][1]), "w")]) for k, name in names])
    years = list(d["by_year"])
    history = table(["연도", *years], [row([cell("주당 배당 (정규)"), *[cell(per_share(d["by_year"][y], market), "n") for y in years]])])
    scale, unit = (1e8, "억원") if market == "KR" else (1e6, "백만달러")
    ends = list(d["figures"])
    amounts = table([f"회계연도 ({unit})", *ends], [
        row([cell(label), *[number(None if d["figures"][e][k] is None else d["figures"][e][k] / scale, 0) for e in ends]])
        for k, label in (("paid", "배당 지급 총액"), ("net_income", "순이익"), ("fcf", "잉여현금흐름"), ("net_debt", "순차입금"))])
    return head + lead + checks + history + amounts + NOTE


def foreign_section(m):
    f = m.get("foreign")
    if not f:
        return ""
    word = {1: "순매수", -1: "순매도", 0: "매매 없음"}[f["direction"]]
    run = f"{f['start']}부터 {f['days']}일 연속 {word}, 누적 {f['amount'] / 1e8:,.0f}억원" if f["days"] else word
    ratio = "" if f["ratio"] is None else f", 지분율 {f['ratio']:.2f}%"
    out = (f"<h2>외국인 매매</h2><p>{escape(run)}. 최근 20일 합계 {f['net20'] / 1e8:,.0f}억원{ratio} ({f['date']} 기준). "
           "단기 수급 참고 자료입니다.</p>")
    if not f.get("checks"):
        return out + f"<p class=note>{flow.RULES['streak_days']}일 이상 이어지지 않아 매수·매도 검토 대상이 아닙니다.</p>"
    action = "매수" if f["side"] == "buy" else "매도"
    result = {flow.REVIEW: f"{action} 검토", flow.FLOW_ONLY: "수급 조건만 충족", None: "조건 미달"}[f["grade"]]
    names = ["강도", "거래 동반", "기관 동행", "가격 추세", "기업 상태"]
    return out + f"<p><b>{result}</b></p>" + table([f"{action} 조건", "충족", "값"], [
        row([cell(name), cell("✓" if ok else "✗"), cell(escape(text), "w")]) for name, (_, ok, text) in zip(names, f["checks"])
    ]) + "<p class=note>수급만으로 이후 수익률을 가를 수 있다는 근거는 확인되지 않았습니다 (외국인 매매 화면 참고).</p>"


GUIDE = [
    ("배당 기준: 수익률", "연 정규 배당 ÷ 현재가", "지금 사면 받는 배당의 크기",
     f"{RULES['yield']['min']}% 이상이 선별 대상. {RULES['yield']['trap']}% 이상은 주가가 급락한 함정일 수 있음. 미국 분기 배당은 최근 지급액×4, 한국은 최근 1년치"),
    ("배당 기준: 순이익 대비 배당성향", "배당 지급 총액 ÷ 순이익 (같은 회계연도)", "번 돈 중 배당으로 나가는 몫",
     f"{RULES['payout_ni']['pass']}% 이하 통과, {RULES['payout_ni']['fail']}% 초과 미달. 지급 총액은 그해에 나간 현금이라 한국은 전년 결산 배당이 섞임"),
    ("배당 기준: 잉여현금흐름 대비 배당성향", "배당 지급 총액 ÷ (영업현금흐름 − 설비투자)", "배당을 현금으로 감당하는가",
     f"{RULES['payout_fcf']['pass']}% 이하 통과, {RULES['payout_fcf']['fail']}% 초과 미달. 할부금융 자회사가 있는 회사(자동차 등)는 크게 왜곡됨"),
    ("배당 기준: 이자보상배율", "영업이익 ÷ 이자", "이자를 내고도 배당할 여력",
     f"{RULES['coverage']['pass']}배 이상 통과, {RULES['coverage']['fail']}배 미만 미달"),
    ("배당 기준: 배당 감소", "연간 정규 주당 배당의 전년 대비", "배당을 지켜 왔는가",
     "5% 넘게 줄면 감소. 직전 회계연도·최근 감소는 미달, 그 전 감소는 안전성에서 주의. 배당주 선별은 5년 안의 감소가 하나라도 있으면 미달"),
    ("배당 기준: 매수 시점", f"현재 수익률 − 5년 평균 수익률 ≥ {RULES['timing']['alpha_pp']}%p", "과거보다 싸게 살 수 있는가",
     "수익률이 높아진 이유가 실적 악화일 수 있어 안전성과 함께 볼 것"),
    ("배당 기준: 감시", "삭감·중단, 지급 여력, 빚, 경고 공시, 구조적 약화", "보유 중 다시 따져볼 때", "정상 / 주의 / 재검토. 자동 매도 신호가 아님"),
    ("외국인 연속 매매", f"외국인 순매수 금액의 부호가 {flow.RULES['streak_days']}거래일 이상 같음", "수급의 방향이 이어지는가",
     "단기 참고. 재무 판정에 쓰지 않음"),
    ("외국인 수급 매수·매도 검토", f"연속 + 거래대금의 {flow.RULES['intensity_pct']}% 이상 + 거래 증가 + 기관 동행 + {flow.RULES['ma_days']}일 평균 + 기업 상태",
     "다시 따져볼 곳", "과거 확인에서 뚜렷한 예측력이 없었음. 특히 순매도 뒤 주가는 평균보다 덜 내림"),
]
