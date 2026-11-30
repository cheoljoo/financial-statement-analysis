"""Discounted cash flow value of the shareholders' free cash flow (FCFE).

FCF = operating cash flow - capital expenditure, which is after interest, so it is discounted at the cost of equity
and compared with the market cap directly (cash and debt are not collected and are neither added nor subtracted).
The assumptions are fixed per market so that companies can be compared; they are not estimated per company.
"""

# per market: cost of equity, terminal growth (percent)
ASSUMPTIONS = {"KR": (10.0, 2.0), "US": (9.0, 2.5)}
GROWTH_LIMITS = (-5.0, 15.0)  # the starting growth is the past revenue growth, kept inside these
YEARS, STEADY_YEARS = 10, 5  # growth holds for 5 years, then moves in a straight line to the terminal growth
IMPLIED_LIMITS = (-30.0, 50.0)


def present_value(base, growth, rate, terminal):
    """(value, present value of the part after year 10). All rates in percent."""
    flow, total = base, 0.0
    for year in range(1, YEARS + 1):
        fade = max(0, year - STEADY_YEARS) / (YEARS - STEADY_YEARS)
        flow *= 1 + (growth + (terminal - growth) * fade) / 100
        total += flow / (1 + rate / 100) ** year
    after = flow * (1 + terminal / 100) / (rate / 100 - terminal / 100) / (1 + rate / 100) ** YEARS
    return total + after, after


def implied_growth(base, target, rate, terminal):
    """Starting growth at which the value equals target (the market cap); None outside IMPLIED_LIMITS."""
    low, high = IMPLIED_LIMITS
    if not present_value(base, low, rate, terminal)[0] <= target <= present_value(base, high, rate, terminal)[0]:
        return None
    for _ in range(60):
        middle = (low + high) / 2
        if present_value(base, middle, rate, terminal)[0] < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def value(market, annual_fcf, ttm_fcf, past_growth, market_cap, owner_share=1.0):
    """DCF of one company, or {"skip": reason}.

    annual_fcf: {fiscal year end: FCF}; the latest three are used together with the latest four quarters.
    owner_share: part of the consolidated cash flow that belongs to the parent's shareholders.
    """
    years = sorted(annual_fcf)[-3:]
    if len(years) < 3:
        return {"skip": "영업현금흐름과 설비투자가 함께 있는 회계연도가 3개 미만"}
    flows = [annual_fcf[y] for y in years] + ([] if ttm_fcf is None else [ttm_fcf])
    base = sum(flows) / len(flows) * owner_share
    if base <= 0:
        return {"skip": "평균 잉여현금흐름이 0 이하"}
    if not market_cap:
        return {"skip": "시가총액 자료가 없음"}
    if past_growth is None:
        return {"skip": "과거 매출 성장률을 계산할 수 없음"}
    rate, terminal = ASSUMPTIONS[market]
    growth = min(max(past_growth, GROWTH_LIMITS[0]), GROWTH_LIMITS[1])
    total, after = present_value(base, growth, rate, terminal)
    rates = [rate - 1, rate, rate + 1]
    terminals = [terminal - 0.5, terminal, terminal + 0.5]
    return {
        "base_fcf": base,
        "owner_share": owner_share,
        "past_growth": past_growth,
        "growth": growth,
        "rate": rate,
        "terminal": terminal,
        "value": total,
        "upside": (total / market_cap - 1) * 100,
        "terminal_share": after / total * 100,
        "implied_growth": implied_growth(base, market_cap, rate, terminal),
        "rates": rates,
        "terminals": terminals,
        # upside (percent) for each discount rate (row) and terminal growth (column)
        "grid": [
            [(present_value(base, growth, r, t)[0] / market_cap - 1) * 100 for t in terminals]
            for r in rates
        ],
    }
