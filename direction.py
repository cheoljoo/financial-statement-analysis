"""Trend and direction: is the business getting better, and which way has the price been going.

What is measured, and on what evidence (docs/trend_analysis.md):
  profitability trend   slope of gross profit / assets over 8 quarters (Akbas, Jiang and Koch 2017)
  earnings surprise     change from the same quarter a year before, against its usual size (Novy-Marx 2015)
  12-1 momentum         return over a year without the latest month (Jegadeesh and Titman)
  moving averages and the regression line are drawn to be seen; they are not evidence by themselves.
None of it changes the verdict (BUY, SELL, ...).
"""

from datetime import date
from html import escape
from math import exp, log, sqrt

from quality import rows_table, series, text, ttm

QUARTERS = 8
CLEAR_T = 2.0  # a slope smaller than this many standard errors is called unclear


def consecutive(ends):
    return all(75 <= (date.fromisoformat(b) - date.fromisoformat(a)).days <= 125 for a, b in zip(ends, ends[1:]))


def seasonal_trend(ends, values):
    """(slope per quarter, t value, fitted values) of a straight line with a level of its own for each quarter of the
    year, so that a strong fourth quarter every year is not taken for a trend."""
    groups = {}
    for i, end in enumerate(ends):
        month = date.fromisoformat(end).month
        groups.setdefault((month - 1 + 11) % 12 // 3, []).append(i)  # 52/53-week years drift a few days
    time, value = [0.0] * len(ends), [0.0] * len(ends)
    means = {}
    for key, found in groups.items():
        mt, mv = sum(found) / len(found), sum(values[i] for i in found) / len(found)
        for i in found:
            time[i], value[i], means[i] = i - mt, values[i] - mv, (mt, mv)
    spread = sum(t * t for t in time)
    free = len(ends) - len(groups) - 1
    if not spread or free < 1:
        return None
    slope = sum(t * v for t, v in zip(time, value)) / spread
    errors = sum((v - slope * t) ** 2 for t, v in zip(time, value))
    error = sqrt(errors / free / spread)
    t_value = slope / error if error > 1e-12 else (0.0 if abs(slope) < 1e-12 else 99.0 * (1 if slope > 0 else -1))
    return slope, t_value, [means[i][1] + slope * (i - means[i][0]) for i in range(len(ends))]


def profitability(gross, assets):
    """Quarterly gross profit / assets (%) of the latest eight consecutive quarters and its trend."""
    ends = sorted(e for e in gross if assets.get(e))[-QUARTERS:]
    if len(ends) < QUARTERS or not consecutive(ends) or ends[-1] != max(assets):  # old quarters are not the trend now
        return None
    values = [gross[e] / assets[e] * 100 for e in ends]
    found = seasonal_trend(ends, values)
    if found is None:
        return None
    slope, t_value, _ = found
    # the line through the middle of the data, for the chart
    middle, mean = (len(ends) - 1) / 2, sum(values) / len(values)
    return {
        "ends": ends,
        "values": values,
        "line": [mean + slope * (i - middle) for i in range(len(ends))],
        "slope": slope,
        "t": t_value,
        "direction": "뚜렷하지 않음" if abs(t_value) < CLEAR_T else ("상승" if slope > 0 else "하락"),
    }


def surprise(income):
    """Latest year-on-year change of quarterly profit in units of the usual size of those changes."""
    changes = []
    for end in sorted(income):
        before = next((v for e, v in income.items() if 350 <= (date.fromisoformat(end) - date.fromisoformat(e)).days <= 380), None)
        if before is not None:
            changes.append(income[end] - before)
    recent = changes[-QUARTERS:]
    if len(recent) < 6:
        return None
    mean = sum(recent) / len(recent)
    deviation = sqrt(sum((c - mean) ** 2 for c in recent) / (len(recent) - 1))
    return None if not deviation else recent[-1] / deviation


def price_trend(closes):
    """12-1 momentum, distance from the moving averages and the log-linear regression line of the last year."""
    if len(closes) < 253:
        return None
    window = [log(c) for c in closes[-252:]]
    middle, mean = (len(window) - 1) / 2, sum(window) / len(window)
    spread = sum((i - middle) ** 2 for i in range(len(window)))
    slope = sum((i - middle) * (v - mean) for i, v in enumerate(window)) / spread
    total = sum((v - mean) ** 2 for v in window)
    left = sum((v - mean - slope * (i - middle)) ** 2 for i, v in enumerate(window))
    average = {n: sum(closes[-n:]) / n for n in (50, 200)}
    return {
        "momentum": (closes[-22] / closes[-253] - 1) * 100,
        "from_ma50": (closes[-1] / average[50] - 1) * 100,
        "from_ma200": (closes[-1] / average[200] - 1) * 100,
        "slope_year": (exp(slope * 252) - 1) * 100,
        "r2": 1 - left / total if total else 0.0,
        "line_start": exp(mean - slope * middle),
        "line_slope": slope,
    }


def gross_series(db, code):
    revenue, cost = series(db, code, "Q", "revenue"), series(db, code, "Q", "cost_of_sales")
    found = {e: revenue[e] - cost[e] for e in revenue if e in cost}
    found.update(series(db, code, "Q", "gross_profit"))
    return found


def company(db, code, m):
    closes = [c for (c,) in db.execute("SELECT close FROM price WHERE code=? ORDER BY date", (code,))]
    price = price_trend(closes)
    if "통화" in (m.get("dcf") or {}).get("skip", ""):
        return {"price": price, "profitability": None, "surprise": None}
    income = series(db, code, "Q", "net_income_owner") or series(db, code, "Q", "net_income")
    return {
        "price": price,
        "profitability": profitability(gross_series(db, code), series(db, code, "Q", "assets")),
        "surprise": surprise(income),
    }


# ---- charts: one value axis each, hover shows the numbers


def line_chart(labels, lines, show, every=1, height=240):
    """lines: [(name, values (None leaves a gap), css colour variable, dashed)]. show(value) -> text."""
    known = [v for _, values, _, _ in lines for v in values if v is not None]
    if len(labels) < 2 or not known:
        return ""
    low, high = min(known), max(known)
    pad = (high - low or abs(high) or 1) * 0.06
    low, high = low - pad, high + pad
    left, right, top, width = 74, 12, 8, 900
    step = (width - left - right) / (len(labels) - 1)

    def x(i):
        return left + i * step

    def y(v):
        return top + (high - v) / (high - low) * height

    parts = []
    for i in range(5):
        v = low + (high - low) * i / 4
        parts.append(
            f"<line x1='{left}' x2='{width - right}' y1='{y(v):.1f}' y2='{y(v):.1f}' stroke='#888' stroke-opacity='.25'/>"
            f"<text x='{left - 6}' y='{y(v) + 4:.1f}' text-anchor='end'>{show(v)}</text>"
        )
    if low < 0 < high:
        parts.append(f"<line x1='{left}' x2='{width - right}' y1='{y(0):.1f}' y2='{y(0):.1f}' stroke='#888'/>")
    marks = max(1, (len(labels) - 1) // 7)
    for i in range(0, len(labels), marks):
        anchor = "start" if i == 0 else "end" if (len(labels) - 1 - i) * step < 30 else "middle"
        parts.append(f"<text x='{x(i):.1f}' y='{top + height + 18}' text-anchor='{anchor}'>{escape(labels[i][2:7])}</text>")
    for name, values, colour, dashed in lines:
        runs, run = [], []
        for i, v in enumerate(values):
            if v is None:
                runs.append(run)
                run = []
            else:
                run.append(f"{x(i):.1f},{y(v):.1f}")
        dash = " stroke-dasharray='6 4'" if dashed else ""
        parts += [f"<polyline fill='none' style='stroke:var({colour})' stroke-width='2'{dash} points='{' '.join(r)}'/>" for r in [*runs, run] if len(r) > 1]
        if len(labels) <= 24 and not dashed:
            parts += [f"<circle cx='{x(i):.1f}' cy='{y(v):.1f}' r='3.5' style='fill:var({colour})'/>" for i, v in enumerate(values) if v is not None]
    # invisible columns: hovering one shows every value at that date
    for i in range(len(labels) - 1, -1, -every):
        tip = "\n".join([labels[i]] + [f"{name}: {show(values[i])}" for name, values, _, _ in lines if values[i] is not None])
        parts.append(
            f"<rect x='{x(i) - step * every / 2:.1f}' y='{top}' width='{step * every:.1f}' height='{height}' fill='transparent'><title>{escape(tip)}</title></rect>"
        )
    legend = "　".join(
        f"<span style='color:var({colour})'>{'┅' if dashed else '━'}</span> {escape(name)}" for name, _, colour, dashed in lines
    )
    return (
        f"<p>{legend}</p><div style='overflow-x:auto'><svg viewBox='0 0 {width} {top + height + 26}' width='{width}' "
        f"style='max-width:100%;min-width:640px;height:auto'>{''.join(parts)}</svg></div>"
    )


def moving_average(values, n):
    out, total = [], 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        out.append(total / n if i >= n - 1 else None)
    return out


def price_chart(db, code, found, market):
    rows = db.execute("SELECT date, close FROM price WHERE code=? ORDER BY date", (code,)).fetchall()
    if len(rows) < 253:
        return ""
    days, closes = [r[0] for r in rows], [r[1] for r in rows]
    shown = min(len(rows), 504)
    regression = [None] * (shown - 252) + [found["line_start"] * exp(found["line_slope"] * i) for i in range(252)]
    lines = [
        ("주가 (배당 조정)", closes[-shown:], "--s1", False),
        ("50일 평균", moving_average(closes, 50)[-shown:], "--s2", False),
        ("200일 평균", moving_average(closes, 200)[-shown:], "--s3", False),
        ("1년 회귀선", regression, "--ref", True),
    ]
    show = (lambda v: f"{v:,.0f}") if market == "KR" else (lambda v: f"{v:,.2f}")
    return "<h3>주가의 방향 (최근 2년)</h3>" + line_chart(days[-shown:], lines, show, every=5)


def trailing(values, end_list):
    """Sum of the four quarters ending at each date, or None."""
    return [ttm({e: v for e, v in values.items() if e <= end}) if end in values else None for end in end_list]


def business_charts(db, code, market):
    revenue = series(db, code, "Q", "revenue")
    income = series(db, code, "Q", "net_income")
    operating, gross = series(db, code, "Q", "op_income"), gross_series(db, code)
    ends = sorted(revenue)[3:]
    if len(ends) < 2:
        return ""
    sales = trailing(revenue, ends)
    sums = [("매출", sales, "--s1"), ("영업이익", trailing(operating, ends), "--s2"), ("순이익", trailing(income, ends), "--s3")]
    scale, unit = (1e8, "억원") if market == "KR" else (1e6, "백만달러")
    out = f"<h3>실적의 방향: 최근 4개 분기 합 ({unit})</h3>" + line_chart(
        ends, [(n, [None if v is None else v / scale for v in values], c, False) for n, values, c in sums], lambda v: f"{v:,.0f}"
    )

    def margin(values):
        found = [None if v is None or not s or s <= 0 else v / s * 100 for v, s in zip(values, sales)]
        return [None if v is None or abs(v) > 100 else v for v in found]

    lines = [("매출총이익률", margin(trailing(gross, ends)), "--s1", False), ("영업이익률", margin(sums[1][1]), "--s2", False),
             ("순이익률", margin(sums[2][1]), "--s3", False)]
    lines = [line for line in lines if any(v is not None for v in line[1])]
    return out + "<h3>이익률의 방향 (최근 4개 분기 합 기준, %)</h3>" + line_chart(ends, lines, lambda v: f"{v:,.1f}")


def section(db, code, m, market):
    """HTML of the trend part of a company page."""
    found = m.get("direction") or {}
    price, profit = found.get("price"), found.get("profitability")
    mixed = "통화" in (m.get("dcf") or {}).get("skip", "")
    out = "<h2>추세와 방향</h2>" + rows_table(
        ["수익성 추세 (8개 분기)", "분기당 변화 %p", "이익 서프라이즈", "12-1개월 수익률 %", "200일 평균 대비 %", "1년 회귀선 연율 %", "회귀선 설명력 R²"],
        [[
            escape(profit["direction"]) if profit else "-",
            text(profit["slope"] if profit else None, 2),
            text(found.get("surprise"), 1),
            text(price["momentum"] if price else None),
            text(price["from_ma200"] if price else None),
            text(price["slope_year"] if price else None, 0),
            text(price["r2"] if price else None, 2),
        ]],
    )
    if profit:
        out += "<h3>수익성의 방향: 분기 매출총이익 ÷ 자산 (%)</h3>" + line_chart(
            profit["ends"],
            [("매출총이익 ÷ 자산", profit["values"], "--s1", False), ("추세선 (계절 효과 제거)", profit["line"], "--ref", True)],
            lambda v: f"{v:,.2f}",
        )
    if not mixed:
        out += business_charts(db, code, market)
    if price:
        out += price_chart(db, code, price, market)
    return out + (
        "<p class=note>추세는 지난 일이며 이어진다는 보장이 없습니다. 장기 이익 성장은 우연 이상으로 이어지지 않는다는 연구가 있고, "
        "주가 모멘텀은 급락 뒤 반등장에서 크게 틀릴 수 있으며, 한국 시장 전체에서는 효과가 약하다고 보고됩니다. 회귀선과 이동평균은 방향을 보기 위한 것입니다.</p>"
    )


GUIDE = [
    ("수익성 추세", "분기 매출총이익 ÷ 자산의 8개 분기 기울기 (분기별 계절 효과 제거)", "사업의 수익성이 좋아지는가", "기울기가 오차의 2배를 넘어야 상승·하락으로 표시"),
    ("이익 서프라이즈", "최근 분기 순이익의 전년 동기 대비 증감 ÷ 최근 8번 증감의 표준편차", "이번 변화가 평소보다 큰가", "+1 이상이면 평소보다 큰 개선"),
    ("12-1개월 수익률", "1년 전부터 한 달 전까지의 주가 수익률", "가격의 중기 방향 (모멘텀)", "최근 한 달은 단기 반전이 있어 뺌"),
    ("1년 회귀선", "최근 252일 로그 주가의 직선", "방향과 그 매끄러움 (R²)", "R² 가 낮으면 방향이라 부르기 어려움. 매매 근거는 아님"),
]
