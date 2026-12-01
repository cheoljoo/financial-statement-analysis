"""Extra company analyses, taken from the methods in claude-trading-skills (the code is written here).

DuPont, efficiency and PEG: us-stock-analysis/references/financial-metrics.md.
Profit not backed by cash and mid-cycle earnings: us-undervalued-growth-screener (FCF and earnings quality, cyclicals).
Quarterly growth and acceleration: canslim-screener (C). Relative strength: canslim-screener (L, 3/6/12 months),
here as a rank within the market. Trend template: vcp-screener (Minervini, 7 conditions).
Everything uses what finstat.db already holds. None of it changes the verdict (BUY, SELL, ...).
"""

import json
from html import escape

DAYS = {"3m": 63, "6m": 126, "12m": 252}
RS_WEIGHTS = {"3m": 0.4, "6m": 0.3, "12m": 0.3}
RANKED = ("roe", "op_margin", "rev_growth", "per")
# outside these a ratio says nothing and is left empty
PEG_GROWTH = (5.0, 100.0)  # profit growth in percent
HIGHEST_PER = 500.0


def divide(a, b, scale=1.0):
    return None if a is None or b is None or b <= 0 else a / b * scale


def latest(values):
    return values[max(values)] if values else None


def ttm(values, back=0):
    """Sum of four consecutive quarters ending `back` quarters before the latest one, or None."""
    from datetime import date

    ends = sorted(values)
    ends = ends[: len(ends) - back][-4:]
    if len(ends) < 4 or not 250 <= (date.fromisoformat(ends[-1]) - date.fromisoformat(ends[0])).days <= 300:
        return None
    return sum(values[e] for e in ends)


def dupont(income, revenue, assets, equity):
    """ROE = net margin (%) x asset turnover x leverage (assets / equity)."""
    return {
        "net_margin": divide(income, revenue, 100),
        "asset_turnover": divide(revenue, assets),
        "leverage": divide(assets, equity),
        "roa": divide(income, assets, 100),
    }


def accrual_ratio(income, ocf, assets):
    """(net income - operating cash flow) / assets in percent; high means profit that has not arrived as cash."""
    return None if income is None or ocf is None else divide(income - ocf, assets, 100)


def days(balance, revenue):
    """Days of revenue held in a balance item (revenue: the latest four quarters)."""
    return divide(balance, revenue, 365)


def quick_ratio(current, inventory, liabilities):
    return None if current is None else divide(current - (inventory or 0), liabilities, 100)


def margin_change(op, revenue):
    """Operating margin of the latest four quarters minus that of the four before, in percentage points."""
    now = divide(ttm(op), ttm(revenue), 100)
    before = divide(ttm(op, 4), ttm(revenue, 4), 100)
    # holding companies can report operating profit above revenue: a margin over 100% is not a margin
    return None if now is None or before is None or max(abs(now), abs(before)) > 100 else now - before


def quarter_growth(values):
    """(year-on-year growth of up to the latest four quarters, oldest first; True when the last one is the fastest so far)."""
    from datetime import date

    out = []
    for end in sorted(values)[-4:]:
        before = next((v for e, v in values.items() if 350 <= (date.fromisoformat(end) - date.fromisoformat(e)).days <= 380), None)
        if before is not None and before > 0:
            out.append((values[end] / before - 1) * 100)
    return out, len(out) >= 3 and out[-1] > max(out[:-1]) and out[-1] > 0


def normalized_per(market_cap, annual_income):
    """PER on the average profit of the last three fiscal years, so that one peak year does not make it look cheap."""
    years = sorted(annual_income)[-3:]
    if len(years) < 3:
        return None
    found = divide(market_cap, sum(annual_income[y] for y in years) / 3)
    return None if found is None or found > HIGHEST_PER else found


def peg(per, growth):
    """PER / profit growth (%). Empty for slow or shrinking profit, for a jump from a very low year and a huge PER."""
    if per is None or growth is None or not PEG_GROWTH[0] <= growth <= PEG_GROWTH[1] or per > HIGHEST_PER:
        return None
    return per / growth


def trend_template(closes, rs_rank):
    """[(condition, passed)] of Minervini's seven; [] without about a year of prices."""
    if len(closes) < 222:
        return []

    def average(n, back=0):
        end = len(closes) - back
        return sum(closes[end - n : end]) / n

    price, high, low = closes[-1], max(closes[-252:]), min(closes[-252:])
    return [
        ("주가 > 150일·200일 평균", price > average(150) and price > average(200)),
        ("150일 평균 > 200일 평균", average(150) > average(200)),
        ("200일 평균이 한 달 전보다 높음", average(200) > average(200, 22)),
        ("주가 > 50일 평균", price > average(50)),
        ("1년 최저가보다 25% 이상 위", price >= low * 1.25),
        ("1년 최고가에서 25% 이내", price >= high * 0.75),
        ("상대강도 순위 70 초과", rs_rank is not None and rs_rank > 70),
    ]


def weighted_return(closes):
    """0.4 x 3 month + 0.3 x 6 month + 0.3 x 12 month return (%); None without a full year."""
    if len(closes) <= DAYS["12m"]:
        return None
    return sum(RS_WEIGHTS[k] * (closes[-1] / closes[-1 - n] - 1) * 100 for k, n in DAYS.items())


def ranks(values):
    """{key: 1..99}: where each value stands among the others (99 = highest). Keys without a value are left out."""
    known = {k: v for k, v in values.items() if v is not None}
    if len(known) == 1:
        return dict.fromkeys(known, 50)
    ordered = sorted(known.values())
    return {k: min(99, max(1, round(ordered.index(v) / (len(ordered) - 1) * 100))) for k, v in known.items()}


def series(db, code, period_type, metric):
    return dict(db.execute("SELECT period_end, value FROM financial WHERE code=? AND period_type=? AND metric=?", (code, period_type, metric)))


def company(db, code, m):
    """Metrics of one company that need only its own statements. m: what analyze.metrics has computed."""
    q = {k: series(db, code, "Q", k) for k in ("revenue", "op_income", "net_income", "assets", "current_assets", "current_liabilities", "receivables", "inventory")}
    equity = m.get("equity")
    revenue, income, ocf = m.get("ttm_revenue"), m.get("ttm_ni"), m.get("ttm_ocf")
    assets = latest(q["assets"])
    revenue_growth, revenue_faster = quarter_growth(q["revenue"])
    profit_growth, profit_faster = quarter_growth(q["op_income"])
    annual = series(db, code, "FY", "net_income")
    return {
        "dupont": dupont(income, revenue, assets, equity),
        "accrual": accrual_ratio(ttm(q["net_income"]), ocf, assets),
        "receivable_days": days(latest(q["receivables"]), revenue),
        "inventory_days": days(latest(q["inventory"]), revenue),
        "quick_ratio": quick_ratio(latest(q["current_assets"]), latest(q["inventory"]), latest(q["current_liabilities"])),
        "margin_change": margin_change(q["op_income"], q["revenue"]),
        "growth_quarters": revenue_growth,
        "faster": revenue_faster,
        "profit_quarters": profit_growth,
        "profit_faster": profit_faster,
        "normalized_per": normalized_per(m.get("market_cap"), annual),
        "peg": peg(m.get("per"), m.get("op_growth")),
    }


def add_ranks(db):
    """Relative strength, the trend template and ranks within the market, written into analysis.metrics."""
    rows = db.execute("SELECT code, market, metrics FROM analysis JOIN company USING(code)").fetchall()
    found = {code: (market, json.loads(metrics)) for code, market, metrics in rows}
    closes = {code: [c for (c,) in db.execute("SELECT close FROM price WHERE code=? ORDER BY date", (code,))] for code in found}
    for market in {market for market, _ in found.values()}:
        codes = [c for c, (m, _) in found.items() if m == market]
        strength = ranks({c: weighted_return(closes[c]) for c in codes})
        placed = {key: ranks({c: found[c][1].get(key) for c in codes}) for key in RANKED}
        for code in codes:
            metrics = found[code][1]
            metrics["rs_rank"] = strength.get(code)
            metrics["trend"] = trend_template(closes[code], strength.get(code))
            metrics["rank"] = {key: placed[key].get(code) for key in RANKED}
            db.execute("UPDATE analysis SET metrics=? WHERE code=?", (json.dumps(metrics), code))
    db.commit()


# ---- the part of a company page


def text(value, digits=1, suffix=""):
    return "-" if value is None else f"{value:,.{digits}f}{suffix}"


def rows_table(head, rows):
    cells = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return "<table><tr>" + "".join(f"<th>{escape(h)}</th>" for h in head) + f"</tr>{cells}</table>"


def section(m, cyclical):
    """HTML of the extra analyses from the metrics stored by company() and add_ranks()."""
    d = m.get("dupont") or {}
    trend = m.get("trend") or []
    place = m.get("rank") or {}
    out = "<h2>추가 분석</h2>"
    out += "<h3>ROE 분해 (듀폰)</h3>" + rows_table(
        ["순이익률 %", "자산회전율 (회)", "재무레버리지 (자산÷자본)", "ROA %"],
        [[text(d.get("net_margin")), text(d.get("asset_turnover"), 2), text(d.get("leverage"), 2), text(d.get("roa"))]],
    )
    out += "<h3>이익의 질과 효율</h3>" + rows_table(
        ["발생액 비율 %", "매출채권 일수", "재고 일수 (매출 기준)", "당좌비율 %", "영업이익률 변화 %p"],
        [[text(m.get("accrual")), text(m.get("receivable_days"), 0), text(m.get("inventory_days"), 0), text(m.get("quick_ratio"), 0), text(m.get("margin_change"))]],
    )
    growth = [["매출", " → ".join(text(g, 0, "%") for g in m.get("growth_quarters") or []) or "-", "예" if m.get("faster") else "아니오"],
              ["영업이익", " → ".join(text(g, 0, "%") for g in m.get("profit_quarters") or []) or "-", "예" if m.get("profit_faster") else "아니오"]]
    out += "<h3>분기 성장의 흐름 (전년 같은 분기 대비)</h3>" + rows_table(["항목", "최근 4개 분기", "가속 중"], growth)
    out += "<h3>가격 점검</h3>" + rows_table(
        ["PEG", "정상화 PER (3년 평균이익)"], [[text(m.get("peg"), 2), text(m.get("normalized_per"))]]
    )
    if cyclical:
        out += "<p class=note>경기민감 업종입니다. 지금 PER 보다 정상화 PER 을 우선해서 보세요.</p>"
    names = {"roe": "ROE", "op_margin": "영업이익률", "rev_growth": "매출 성장률", "per": "PER (높을수록 비쌈)"}
    out += "<h3>같은 시장 안의 위치 (99가 가장 높은 값)</h3>" + rows_table(
        [*names.values(), "상대강도"], [[*[text(place.get(k), 0) for k in names], text(m.get("rs_rank"), 0)]]
    )
    if trend:
        out += f"<h3>추세 조건 (Minervini) {sum(ok for _, ok in trend)}/{len(trend)}</h3><ul>" + "".join(
            f"<li>{'✅' if ok else '❌'} {escape(label)}</li>" for label, ok in trend) + "</ul>"
    return out + "<p class=note>추가 분석은 참고용이며 판정(살 만한 후보 등)에는 쓰지 않습니다.</p>"


GUIDE = [
    ("듀폰 분해", "ROE = 순이익률 × 자산회전율 × 재무레버리지", "ROE가 어디에서 나오는가", "레버리지 때문에 높은 ROE는 빚에 기댄 것"),
    ("발생액 비율", "(순이익 − 영업현금흐름) ÷ 자산", "현금으로 들어오지 않은 이익", "10% 넘으면 매출채권·재고·평가이익 확인. 마이너스는 현금이 이익보다 많음"),
    ("매출채권·재고 일수", "잔액 ÷ 최근 4개 분기 매출 × 365", "돈이 묶이는 기간", "늘어나면 경고. 원가 자료가 없어 재고도 매출 기준"),
    ("분기 성장 가속", "전년 같은 분기 대비 성장률의 흐름", "성장이 빨라지는가", "O'Neil 은 최근 분기 이익 +18~20% 이상을 기준으로 봄. 전년이 적자면 계산하지 않음"),
    ("PEG", "PER ÷ 영업이익 성장률", "성장을 감안한 가격", "1 미만이면 부담 낮음. 성장률이 5~100% 밖이면 표시하지 않음. 경기민감주에서는 믿기 어려움"),
    ("정상화 PER", "시가총액 ÷ 3개년 평균 순이익", "경기 고점을 걷어낸 가격", "현재 PER보다 훨씬 높으면 지금 이익이 평소보다 큼"),
    ("상대강도 순위", "3개월 40% + 6·12개월 30%씩의 수익률을 같은 시장 안에서 순위화", "시장 대비 강한 종목인가", "70 초과를 강함으로 봄"),
    ("추세 조건", "이동평균·1년 고저·상대강도의 7개 조건", "상승 추세에 있는가", "6개 이상이면 상승 추세. 매수 신호 자체는 아님"),
]
