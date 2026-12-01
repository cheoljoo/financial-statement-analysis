"""Net debt and enterprise value, cash flow pattern, margins, ROIC and yearly ratios.

Uses the items market-data-hub reads from the filings. A missing item leaves the figure empty; it is never taken as
zero where that would flatter the company. None of it changes the verdict (BUY, SELL, ...).
"""

from html import escape

from quality import divide, latest, rows_table, series, text, ttm

# signs of (operating, investing, financing) cash flow
PATTERNS = {
    (True, False, False): "번 돈으로 투자하고 빚 상환·주주환원",
    (True, False, True): "번 돈에 차입·증자를 더해 투자 확대",
    (True, True, False): "자산 회수·매각까지 해서 상환·환원",
    (True, True, True): "현금 쌓기 (벌고, 팔고, 빌림)",
    (False, False, True): "본업은 마이너스, 밖에서 조달해 투자",
    (False, True, True): "위험: 본업 마이너스를 자산 매각과 차입으로 메움",
    (False, True, False): "본업 마이너스, 자산을 팔아 상환",
    (False, False, False): "본업 마이너스, 쌓아 둔 현금으로 투자·상환",
}
RISKY = (False, True, True)
ITEMS = (
    "revenue", "op_income", "net_income", "net_income_owner", "gross_profit", "cost_of_sales", "sga", "pretax_income", "tax",
    "interest", "ocf", "investing_cf", "financing_cf", "dividends_paid", "buyback",
    "cash", "short_investments", "debt", "lease_debt", "equity", "equity_total", "equity_owner", "liabilities", "assets",
    "current_assets", "current_liabilities",
)


def gross(values, end):
    """Gross profit as filed, else revenue minus cost of sales."""
    found = values["gross_profit"].get(end)
    if found is None and end in values["revenue"] and end in values["cost_of_sales"]:
        found = values["revenue"][end] - values["cost_of_sales"][end]
    return found


def net_debt(values, end, market):
    """Borrowings less cash and short-term investments. Korean leases count as debt; under US GAAP the rent of an
    operating lease is already an operating cost. None when borrowings or cash are not known."""
    debt, cash = values["debt"].get(end), values["cash"].get(end)
    if debt is None or cash is None:
        return None
    lease = values["lease_debt"].get(end, 0) if market == "KR" else 0
    return debt + lease - cash - values["short_investments"].get(end, 0)


def total_equity(values, end):
    return values["equity_total"].get(end, values["equity"].get(end))


def tax_rate(values, end):
    rate = divide(values["tax"].get(end), values["pretax_income"].get(end))
    return None if rate is None else min(max(rate, 0.0), 0.4)


def roic(operating, rate, equity, debt):
    """Operating profit after tax / (equity + net debt), %."""
    if operating is None or rate is None or equity is None or debt is None or equity + debt <= 0:
        return None
    return operating * (1 - rate) / (equity + debt) * 100


def pattern(ocf, investing, financing):
    if ocf is None or investing is None or financing is None:
        return None
    return (ocf > 0, investing > 0, financing > 0)


def year(values, end, before, market):
    revenue = values["revenue"].get(end)
    owner = values["net_income_owner"] if end in values["net_income_owner"] else values["net_income"]
    equity = values["equity_owner"] if end in values["equity_owner"] else values["equity"]
    average = (equity[end] + equity[before]) / 2 if before and end in equity and before in equity else None
    debt = net_debt(values, end, market)
    flows = pattern(values["ocf"].get(end), values["investing_cf"].get(end), values["financing_cf"].get(end))

    def margin(part):
        return None if part is None else divide(part, revenue, 100)

    return {
        "end": end,
        "gross_margin": margin(gross(values, end)),
        "sga_ratio": margin(values["sga"].get(end)),
        "op_margin": margin(values["op_income"].get(end)),
        "roe_avg": divide(owner.get(end), average, 100),
        "roic": roic(values["op_income"].get(end), tax_rate(values, end), total_equity(values, end), debt),
        "current_ratio": divide(values["current_assets"].get(end), values["current_liabilities"].get(end), 100),
        "debt_ratio": divide(values["liabilities"].get(end), total_equity(values, end), 100),
        "net_debt": debt,
        "coverage": divide(values["op_income"].get(end), values["interest"].get(end)),
        "ocf": values["ocf"].get(end),
        "investing_cf": values["investing_cf"].get(end),
        "financing_cf": values["financing_cf"].get(end),
        "pattern": PATTERNS.get(flows),
        "risky": flows == RISKY,
        "dividends": values["dividends_paid"].get(end),
        "buyback": values["buyback"].get(end),
    }


def company(db, code, m, market):
    """m: what analyze.metrics has computed (market_cap, ttm_op, dcf)."""
    fy = {k: series(db, code, "FY", k) for k in ITEMS}
    q = {k: series(db, code, "Q", k) for k in ITEMS}
    ends = sorted(fy["revenue"])
    years = [year(fy, end, ends[i - 1] if i else None, market) for i, end in enumerate(ends)][-4:]
    # a filer that changed its reporting currency gives sums that mean nothing next to the market cap
    mixed = "통화" in (m.get("dcf") or {}).get("skip", "")
    now = max(q["assets"], default=None)
    debt = None if now is None else net_debt(q, now, market)
    equity = None if now is None else total_equity(q, now)
    owner = None if now is None else q["equity_owner"].get(now, q["equity"].get(now) if market == "US" else None)
    minority = max(equity - owner, 0) if equity is not None and owner is not None else 0
    cap, operating = m.get("market_cap"), m.get("ttm_op")
    ev = None if mixed or cap is None or debt is None else cap + debt + minority
    # a company that stopped filing an item must not have old quarters taken for the latest ones
    interest = ttm(q["interest"]) if now in q["interest"] else None
    if interest is not None:
        coverage = divide(operating, interest)
    else:  # quarterly interest is often missing: take the latest fiscal year
        coverage = years[-1]["coverage"] if years else None
    return {
        "as_of": now,
        "cash": None if now is None else q["cash"].get(now),
        "short_investments": None if now is None else q["short_investments"].get(now),
        "debt": None if now is None else q["debt"].get(now),
        "lease_debt": None if now is None or market != "KR" else q["lease_debt"].get(now),
        "net_debt": debt,
        "ev": ev,
        "ev_op": None if ev is None or ev <= 0 else divide(ev, operating),
        "coverage": coverage,
        "roic": None if mixed or not ends else roic(operating, tax_rate(fy, ends[-1]), equity, debt),
        "gross_margin": years[-1]["gross_margin"] if years else None,
        "years": years,
    }


def cautions(found):
    out = []
    if found.get("coverage") is not None and 0 <= found["coverage"] < 1:
        out.append(f"영업이익이 이자보다 적음 (이자보상배율 {found['coverage']:.1f}배)")
    years = found.get("years") or []
    if years and years[-1]["risky"]:
        out.append("현금흐름 유형이 위험: 영업은 마이너스, 자산 매각과 차입으로 조달")
    return out


# ---- the part of a company page


def section(found, market):
    """HTML from what company() returned."""
    if not found or not found.get("years"):
        return ""
    scale, unit = (1e8, "억원") if market == "KR" else (1e6, "백만달러")

    def amount(value):
        return "-" if value is None else f"{value / scale:,.0f}"

    out = f"<h2>빚과 현금, 현금흐름 ({unit})</h2>"
    out += f"<h3>지금의 빚과 현금 ({escape(found['as_of'] or '-')} 분기 말)</h3>" + rows_table(
        ["현금", "단기금융자산", "차입금·사채", "리스부채", "순차입금 (음수는 순현금)", "기업가치 EV", "EV ÷ 영업이익", "이자보상배율", "ROIC %"],
        [[amount(found["cash"]), amount(found["short_investments"]), amount(found["debt"]), amount(found["lease_debt"]),
          amount(found["net_debt"]), amount(found["ev"]), text(found["ev_op"]), text(found["coverage"]), text(found["roic"])]],
    )
    years = found["years"]
    head = ["항목", *[f"{y['end'][:4]} ({y['end'][5:]})" for y in years]]
    lines = [
        ("매출총이익률 %", "gross_margin"), ("판관비율 %", "sga_ratio"), ("영업이익률 %", "op_margin"), ("ROE % (평균자본)", "roe_avg"),
        ("ROIC %", "roic"), ("유동비율 %", "current_ratio"), ("부채비율 %", "debt_ratio"), ("이자보상배율", "coverage"),
    ]
    out += "<h3>연도별 비율</h3>" + rows_table(head, [[label, *[text(y[key]) for y in years]] for label, key in lines])
    flows = [
        ("영업현금흐름", "ocf"), ("투자현금흐름", "investing_cf"), ("재무현금흐름", "financing_cf"), ("순차입금", "net_debt"),
        ("배당금 지급", "dividends"), ("자사주 취득", "buyback"),
    ]
    out += "<h3>연도별 현금흐름</h3>" + rows_table(
        head,
        [[label, *[amount(y[key]) for y in years]] for label, key in flows]
        + [["유형", *[escape(y["pattern"] or "-") for y in years]]],
    )
    return out + (
        "<p class=note>빈 칸(-)은 공시에서 그 항목을 읽지 못했다는 뜻이며 0이 아닐 수 있습니다. 차입금은 계정 이름을 모아 더한 값이라 원문과 다를 수 있고, "
        "금융 자회사가 있는 회사(자동차 등)는 그 빚이 섞입니다. 투자현금흐름에는 설비뿐 아니라 금융상품 매매도 들어갑니다. "
        "만기가 1년 넘는 투자증권은 현금으로 보지 않으므로, 장기 증권이 많은 회사는 순차입금이 실제보다 크게 보입니다. "
        "DCF 는 이자를 낸 뒤의 현금흐름을 쓰므로 순차입금을 따로 빼지 않습니다.</p>"
    )


GUIDE = [
    ("순차입금", "차입금·사채(+한국 리스부채) − 현금 − 단기금융자산", "빚을 다 갚고 남는 현금이 있는가", "음수면 순현금"),
    ("EV ÷ 영업이익", "(시가총액 + 순차입금 + 비지배지분) ÷ 최근 4개 분기 영업이익", "빚까지 포함한 가격", "PER 과 달리 빚과 현금 차이를 반영"),
    ("이자보상배율", "영업이익 ÷ 이자 (한국은 지급액, 미국은 이자비용)", "본업으로 이자를 감당하는가", "1 미만이면 주의"),
    ("ROIC", "영업이익 × (1 − 세율) ÷ (자본 + 순차입금)", "사업에 묶인 돈의 수익률", "순현금이 아주 크면 지나치게 높게 나옴"),
    ("매출총이익률·판관비율", "(매출 − 매출원가) ÷ 매출, 판관비 ÷ 매출", "이익률 변화가 원가에서인가 비용에서인가", "업종마다 수준이 크게 다름"),
    ("현금흐름 유형", "영업·투자·재무 현금흐름의 부호 조합", "돈이 어디서 나와 어디로 가는가", "영업 −, 투자 +, 재무 + 는 위험 신호"),
]
