"""Sell signals of one company: which of them show now, and the prices at which the price signals would appear.

Three steps: 점검 (look again), 경계 (the reason for holding is weakening), 매도 검토 (the SELL rules of analyze.classify).
The levels are fixed rules for looking again, not forecasts, and they have not been back-tested.
"""

from html import escape

from quality import rows_table

DRAWDOWN = -20.0


def signals(m):
    """[(step, signal, current value as text, True / False / None when unknown)]"""
    balance, trend = m.get("balance") or {}, m.get("direction") or {}
    price, profit = trend.get("price") or {}, trend.get("profitability") or {}
    years = balance.get("years") or []

    def check(value, test, shown="{:+.1f}%"):
        return ("-", None) if value is None else (shown.format(value), bool(test(value)))

    def both(*parts):
        if any(p is False for p in parts):
            return False
        return None if any(p is None for p in parts) else True

    below_200 = None if m.get("above_200d") is None else not m["above_200d"]
    falls = [None if m.get(k) is None else m[k] < -20 for k in ("op_growth", "q_op_growth")]
    falling = True if True in falls else None if None in falls else False
    loss = None if m.get("ttm_op") is None else m["ttm_op"] < 0
    dear = None if m.get("per") is None or m.get("rev_growth") is None else m["per"] > 60 and m["rev_growth"] < 5
    return [
        ("점검", "주가가 50일 평균 아래", *check(price.get("from_ma50"), lambda v: v < 0)),
        ("점검", f"1년 최고가에서 {-DRAWDOWN:.0f}% 넘게 하락", *check(m.get("from_high"), lambda v: v < DRAWDOWN)),
        ("점검", "최근 분기 영업이익이 전년보다 감소", *check(m.get("q_op_growth"), lambda v: v < 0)),
        ("점검", "영업현금흐름이 순이익의 0.8배 미만", *check(m.get("cash_conversion"), lambda v: v < 0.8, "{:.1f}배")),
        ("점검", "수익성 추세 하락 (8개 분기)", profit.get("direction", "-"), profit.get("direction") == "하락" if profit else None),
        ("경계", "주가가 200일 평균 아래", *check(price.get("from_ma200"), lambda v: v < 0)),
        ("경계", "최근 4개 분기 영업이익이 전년보다 감소", *check(m.get("op_growth"), lambda v: v < 0)),
        ("경계", "이자보상배율 1 미만", *check(balance.get("coverage"), lambda v: 0 <= v < 1, "{:.1f}배")),
        ("경계", "현금흐름 유형이 위험 (영업 −, 투자 +, 재무 +)", (years[-1]["pattern"] or "-") if years else "-", years[-1]["risky"] if years else None),
        ("매도 검토", "영업이익 20% 넘게 감소 그리고 200일 평균 아래", "", both(falling, below_200)),
        ("매도 검토", "최근 4개 분기 영업적자 그리고 200일 평균 아래", "", both(loss, below_200)),
        ("매도 검토", "PER 60배 초과 그리고 매출 성장 5% 미만", "", dear),
    ]


def levels(m, price):
    """[(label, price)] where a price rule changes, from the current price."""
    found = (m.get("direction") or {}).get("price") or {}
    out = []
    for label, key in (("50일 평균", "from_ma50"), ("200일 평균", "from_ma200")):
        if price and found.get(key) is not None:
            out.append((label, price / (1 + found[key] / 100)))
    if price and m.get("from_high") is not None:
        out.append((f"1년 최고가의 {100 + DRAWDOWN:.0f}%", price / (1 + m["from_high"] / 100) * (1 + DRAWDOWN / 100)))
    if price and m.get("per") and m["per"] > 0:
        out += [(f"PER {n}배가 되는 가격", price * n / m["per"]) for n in (10, 15, 20, 30)]
    return out


def section(m, market, price):
    found = signals(m)
    shown = {True: "🔴 나타남", False: "없음", None: "판단 불가"}
    count = {step: sum(1 for s, _, _, on in found if s == step and on) for step in ("점검", "경계", "매도 검토")}
    out = "<h2>매도 신호 점검</h2><p>지금 나타난 신호: " + ", ".join(f"{k} <b>{v}</b>개" for k, v in count.items()) + "</p>"
    out += rows_table(["단계", "신호", "지금 값", "상태"], [[step, escape(name), escape(value), shown[on]] for step, name, value, on in found])
    marks = levels(m, price)
    if marks:
        digits = 0 if market == "KR" else 2
        out += "<h3>가격 기준선 (현재가 기준으로 역산)</h3>" + rows_table(
            ["기준", "가격", "현재가 대비"], [[label, f"{value:,.{digits}f}", f"{(value / price - 1) * 100:+.0f}%"] for label, value in marks]
        )
    return out + (
        "<p class=note>목표주가나 예상주가가 아닙니다. 평균선은 날마다 움직이고, PER 가격은 최근 4개 분기 이익이 그대로라고 볼 때의 값입니다. "
        "기준은 다시 확인할 때를 알려 주는 고정 규칙이며 과거 자료로 검증(백테스트)하지 않았습니다.</p>"
    )


GUIDE = [
    ("매도 신호 점검", "점검·경계·매도 검토 3단계의 고정 규칙", "보유 이유가 약해지는가", "점검은 원인 확인, 경계는 비중 재검토, 매도 검토는 판정 규칙과 같음"),
]
