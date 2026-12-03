#!/usr/bin/env python3
"""Compute ratios, scores, verification checks and a rule-based class for every company in finstat.db.

Run: python3 analyze.py
"""

import json
import sqlite3
import sys
from itertools import pairwise
from pathlib import Path

import balance
import dcf
import direction
import quality
import review
import tracking

DB = Path(__file__).resolve().parent / "data" / "finstat.db"
LABELS = {
    "BUY": "살 만한 후보",
    "WATCH": "눈여겨볼 종목",
    "HOLD": "중립",
    "SELL": "매도 검토",
    "AVOID": "제외(위험)",
    "NODATA": "판단 불가",
}


def ratio(a, b, scale=1.0):
    return None if a is None or b is None or b <= 0 else a / b * scale


def growth(now, before):
    return None if now is None or before is None or before <= 0 else (now / before - 1) * 100


def classify(m):
    """Return (class, reasons). Thresholds are deliberately simple and shown on the guide page."""

    def ok(key, test):
        return m.get(key) is not None and test(m[key])

    avoid = []
    if m.get("audit_bad"):
        avoid.append("감사의견이 적정이 아니거나 재무제표 신뢰 불가 통지")
    negative_equity = ok("equity", lambda v: v <= 0)
    if negative_equity and (
        m.get("loss_years", 0) >= 1
        or ok("ttm_ni", lambda v: v < 0)
        or ok("ttm_ocf", lambda v: v < 0)
    ):
        avoid.append("자본총계 0 이하이면서 손실 또는 영업현금흐름 마이너스")
    if m.get("loss_years", 0) >= 2 and ok("ttm_ocf", lambda v: v < 0):
        avoid.append(f"최근 3년 중 {m['loss_years']}년 순손실이고 영업현금흐름도 마이너스")
    if ok("debt_ratio", lambda v: v > 300) and ok("ttm_op", lambda v: v < 0):
        avoid.append("부채비율 300% 초과에 영업적자")
    if avoid:
        return "AVOID", avoid
    if m.get("ttm_op") is None and m.get("ttm_ni") is None:
        return "NODATA", ["최근 4개 분기 손익을 만들 수 없음"]

    sell = []
    falling = ok("q_op_growth", lambda v: v < -20) or ok("op_growth", lambda v: v < -20)
    if falling and m.get("above_200d") is False:
        changes = ", ".join(
            f"{label} {m[key]:+.0f}%"
            for key, label in (("op_growth", "최근 4개 분기"), ("q_op_growth", "최근 분기"))
            if m.get(key) is not None
        )
        sell.append(f"영업이익 감소({changes}, 전년 대비)이고 주가가 200일 평균 아래")
    if ok("ttm_op", lambda v: v < 0) and m.get("above_200d") is False:
        sell.append(("최근 회계연도" if m.get("annual_basis") else "최근 4개 분기") + " 영업적자이고 주가가 하락 추세")
    if ok("per", lambda v: v > 60) and ok("rev_growth", lambda v: v < 5):
        sell.append("PER 60배 초과인데 매출 성장 5% 미만")
    if sell:
        return "SELL", sell

    quality = (
        ok("roe", lambda v: v >= 12)
        and ok("op_margin", lambda v: v >= 8)
        and ok("cash_conversion", lambda v: v >= 0.8)
    )
    safe = ok("debt_ratio", lambda v: v <= 200)
    growing = ok("rev_growth", lambda v: v >= 5) and ok("q_op_growth", lambda v: v >= 0)
    cheap = ok("per", lambda v: 0 < v <= 20) or (
        ok("per", lambda v: 0 < v <= 30) and ok("op_growth", lambda v: v >= 25)
    )
    evidence = []
    if quality:
        evidence.append(f"수익성·현금 양호 (ROE {m['roe']:.0f}%, 영업이익률 {m['op_margin']:.0f}%)")
    if growing:
        evidence.append(
            f"성장 (매출 {m['rev_growth']:+.0f}%, 최근 분기 영업이익 {m['q_op_growth']:+.0f}%)"
        )
    if cheap:
        evidence.append(f"가격 부담이 낮음 (PER {m['per']:.1f}배)")
    if quality and safe and growing and cheap:
        if m.get("peak_warning"):
            return "WATCH", [
                *evidence,
                "경기민감 업종의 이익이 3년 평균보다 크게 높음: PER이 낮아 보이는 정점일 수 있음",
            ]
        if m.get("above_200d") is False:
            return "WATCH", [*evidence, "주가가 200일 평균 아래: 추세 회복을 기다림"]
        return "BUY", evidence
    profitable = ok("roe", lambda v: v >= 12) and ok("op_margin", lambda v: v >= 8)
    if negative_equity:
        return "HOLD", ["자본총계가 마이너스(자사주 매입 등): ROE·부채비율로 판단할 수 없음"]
    if profitable and not quality and growing and cheap:
        converted = m.get("cash_conversion")
        note = (
            "영업현금흐름 자료가 없음"
            if converted is None
            else f"영업현금흐름이 순이익의 {converted:.1f}배로 이익이 현금으로 덜 들어옴"
        )
        return "WATCH", [
            f"수익성·성장·가격은 통과 (ROE {m['roe']:.0f}%, PER {m['per']:.1f}배)",
            note,
        ]
    if quality and (growing or cheap):
        missing = [
            t for t, passed in (("부채", safe), ("성장", growing), ("가격", cheap)) if not passed
        ]
        return "WATCH", [*evidence, "부족한 조건: " + ", ".join(missing)]
    if ok("q_op_growth", lambda v: v >= 40) and m.get("above_200d"):
        return "WATCH", [
            f"이익이 빠르게 회복 중 (최근 분기 영업이익 {m['q_op_growth']:+.0f}%)",
            "수익성 조건은 아직 미달",
        ]
    return "HOLD", evidence or ["매수·매도 조건에 해당하지 않음"]


def series(db, code, period_type, metric):
    rows = db.execute(
        "SELECT period_end, value FROM financial WHERE code=? AND period_type=? AND metric=? ORDER BY period_end",
        (code, period_type, metric),
    )
    return dict(rows.fetchall())


def ttm(quarters):
    """Sum of the latest four consecutive quarters, or None."""
    from datetime import date

    ends = sorted(quarters)[-4:]
    if (
        len(ends) < 4
        or not 250 <= (date.fromisoformat(ends[-1]) - date.fromisoformat(ends[0])).days <= 300
    ):
        return None
    return sum(quarters[e] for e in ends)


def year_ago(quarters, end):
    from datetime import date

    for other, value in quarters.items():
        if 350 <= (date.fromisoformat(end) - date.fromisoformat(other)).days <= 380:
            return value
    return None


def last(values):
    return values[max(values)] if values else None


def dcf_of(db, code, m):
    """DCF from the stored statements; see dcf.py."""
    market = db.execute("SELECT market FROM company WHERE code=?", (code,)).fetchone()[0]
    revenue = [v for _, v in sorted(series(db, code, "FY", "revenue").items())]
    # a filer that switched its reporting currency (KRW -> USD) shows up as a jump of about a thousand times
    if any(a > 0 and b > 0 and max(a / b, b / a) > 300 for a, b in pairwise(revenue)):
        return {"skip": "연도별 금액의 통화·단위가 섞여 있음 (다른 지표도 믿을 수 없음)"}
    ocf, capex = series(db, code, "FY", "ocf"), series(db, code, "FY", "capex")
    annual = {end: ocf[end] - abs(capex[end]) for end in ocf if end in capex}
    total = series(db, code, "Q", "equity_total") or series(db, code, "Q", "equity")
    owner = series(db, code, "Q", "equity_owner")
    # Korean statements are consolidated: leave out the part of the cash flow owned by minority shareholders
    share = 1.0
    if owner and total and last(total) > 0:
        share = min(max(last(owner) / last(total), 0.0), 1.0)
    return dcf.value(market, annual, m["fcf"], m["rev_cagr"], m["market_cap"], share)


def verify(db, code):
    """Cross-checks (idea: custom-stock-analyst, ai-equity-research-agent)."""
    checks = []
    for metric in ("revenue", "op_income"):
        fy, q = series(db, code, "FY", metric), series(db, code, "Q", metric)
        for end in sorted(fy)[-3:]:
            from datetime import date

            parts = [
                v
                for e, v in q.items()
                if 0 <= (date.fromisoformat(end) - date.fromisoformat(e)).days < 330
            ]
            if len(parts) == 4:
                diff = abs(sum(parts) - fy[end])
                checks.append(
                    (f"{end} {metric}: 4개 분기 합 = 연간", diff <= max(abs(fy[end]) * 0.01, 1))
                )
    assets, liabilities = series(db, code, "FY", "assets"), series(db, code, "FY", "liabilities")
    equity = series(db, code, "FY", "equity_total") or series(db, code, "FY", "equity")
    for end in sorted(assets)[-3:]:
        if end in liabilities and end in equity:
            checks.append(
                (
                    f"{end} 자산 = 부채 + 자본",
                    abs(assets[end] - liabilities[end] - equity[end]) <= assets[end] * 0.01,
                )
            )
    return checks


def metrics(db, code, cyclical):
    fy = {k: series(db, code, "FY", k) for k in ("revenue", "op_income", "net_income", "ocf")}
    q = {
        k: series(db, code, "Q", k)
        for k in ("revenue", "op_income", "net_income", "net_income_owner", "ocf", "capex")
    }
    point = {
        k: series(db, code, "Q", k)
        for k in (
            "assets",
            "liabilities",
            "equity",
            "equity_total",
            "equity_owner",
            "current_assets",
            "current_liabilities",
            "receivables",
            "inventory",
        )
    }
    t = {k: ttm(v) for k, v in q.items()}
    # a foreign filer (20-F, 40-F) has no quarterly statements here: the latest fiscal year stands in for the last four quarters
    annual = fy["revenue"] and all(v is None for v in t.values())
    if annual:
        yearly = {k: series(db, code, "FY", k) for k in q}
        fiscal_end = max(fy["revenue"])
        t = {k: yearly[k].get(fiscal_end) for k in q}
    equity = last(point["equity_total"]) if point["equity_total"] else last(point["equity"])
    owner_equity = last(point["equity_owner"]) or last(point["equity"])
    liabilities = last(point["liabilities"])
    if liabilities is None and equity is not None and last(point["assets"]) is not None:
        liabilities = last(point["assets"]) - equity
    income = t["net_income_owner"] if t["net_income_owner"] is not None else t["net_income"]
    cap = db.execute("SELECT market_cap FROM quote WHERE code=?", (code,)).fetchone()
    cap = cap[0] if cap else None
    fcf = None if t["ocf"] is None or t["capex"] is None else t["ocf"] - abs(t["capex"])

    years = sorted(fy["revenue"])[-3:]
    q_end = max(q["op_income"] or q["revenue"], default=None)
    m = {
        "latest_quarter": q_end,
        "market_cap": cap,
        "ttm_revenue": t["revenue"],
        "ttm_op": t["op_income"],
        "ttm_ni": income,
        "ttm_ocf": t["ocf"],
        "fcf": fcf,
        "equity": equity,
        "rev_growth": growth(t["revenue"], sum_before(q["revenue"])),
        "op_growth": growth(t["op_income"], sum_before(q["op_income"])),
        "q_op_growth": growth(q["op_income"].get(q_end), year_ago(q["op_income"], q_end))
        if q_end
        else None,
        "rev_cagr": ((fy["revenue"][years[-1]] / fy["revenue"][years[0]]) ** (1 / 2) - 1) * 100
        if len(years) == 3 and fy["revenue"][years[0]] > 0 and fy["revenue"][years[-1]] > 0
        else None,
        "op_margin": None
        if t["op_income"] is None or not t["revenue"]
        else t["op_income"] / t["revenue"] * 100,
        "roe": None
        if income is None or not owner_equity or owner_equity <= 0
        else income / owner_equity * 100,
        "debt_ratio": ratio(liabilities, equity, 100),
        "current_ratio": ratio(
            last(point["current_assets"]), last(point["current_liabilities"]), 100
        ),
        "cash_conversion": None
        if t["ocf"] is None or not income or income <= 0
        else t["ocf"] / income,
        "per": ratio(cap, income),
        "pbr": ratio(cap, owner_equity),
        "psr": ratio(cap, t["revenue"]),
        "fcf_yield": None if fcf is None or not cap else fcf / cap * 100,
        "receivable_gap": gap(point["receivables"], q["revenue"]),
        "inventory_gap": gap(point["inventory"], q["revenue"]),
    }
    if annual:
        for key, metric in (("rev_growth", "revenue"), ("op_growth", "op_income")):
            before = [e for e in sorted(fy[metric]) if e < fiscal_end]
            m[key] = growth(fy[metric].get(fiscal_end), fy[metric][before[-1]]) if before and fiscal_end in fy[metric] else None
    m["annual_basis"] = bool(annual)
    ni_years = sorted(fy["net_income"])[-3:]
    m["loss_years"] = sum(1 for y in ni_years if fy["net_income"][y] < 0)
    op_years = [fy["op_income"][y] for y in sorted(fy["op_income"])[-3:]]
    average = sum(op_years) / len(op_years) if op_years else None
    m["peak_warning"] = bool(
        cyclical
        and t["op_income"]
        and average is not None
        and t["op_income"] > 0
        and t["op_income"] > 1.8 * max(average, 0)
    )

    closes = [
        c
        for _, c in db.execute("SELECT date, close FROM price WHERE code=? ORDER BY date", (code,))
    ]
    m["price"] = closes[-1] if closes else None
    m["above_200d"] = closes[-1] > sum(closes[-200:]) / 200 if len(closes) >= 200 else None
    m["from_high"] = (closes[-1] / max(closes[-252:]) - 1) * 100 if closes else None
    m["return_6m"] = (closes[-1] / closes[-126] - 1) * 100 if len(closes) >= 126 else None

    opinions = [
        t for (t,) in db.execute("SELECT title FROM event WHERE code=? AND kind='audit'", (code,))
    ]
    bad_opinion = any(
        ("한정" in o.split("/")[-1] and "부적정" not in o) or "부적정" in o or "의견거절" in o
        for o in opinions
    )
    unreliable = db.execute(
        "SELECT COUNT(*) FROM event WHERE code=? AND title LIKE '8-K 4.02%' AND date >= date('now','-1 year')",
        (code,),
    ).fetchone()[0]
    m["audit_bad"] = bool(bad_opinion or unreliable)
    m["dcf"] = dcf_of(db, code, m)
    m.update(quality.company(db, code, m))
    market = db.execute("SELECT market FROM company WHERE code=?", (code,)).fetchone()[0]
    m["balance"] = balance.company(db, code, m, market)
    m["direction"] = direction.company(db, code, m)
    m["review"] = review.company(db, code, m)
    return m


def sum_before(quarters):
    """TTM ending one year before the latest TTM."""
    ends = sorted(quarters)
    return ttm({e: quarters[e] for e in ends[:-4]}) if len(ends) >= 8 else None


def gap(points, revenue):
    """Year-on-year growth of a balance item minus quarterly revenue growth (percentage points)."""
    if not points or not revenue:
        return None
    end = max(revenue)
    a, b = (
        growth(points.get(end), year_ago(points, end)),
        growth(revenue.get(end), year_ago(revenue, end)),
    )
    return None if a is None or b is None else a - b


def cautions(db, code, m):
    out = balance.cautions(m.get("balance") or {})
    if m["cash_conversion"] is not None and m["cash_conversion"] < 0.8:
        out.append(f"이익의 질: 영업현금흐름이 순이익의 {m['cash_conversion']:.1f}배")
    for key, label in (("receivable_gap", "매출채권"), ("inventory_gap", "재고")):
        if m[key] is not None and m[key] > 20:
            out.append(f"{label} 증가율이 매출 증가율보다 {m[key]:.0f}%p 높음")
    counts = dict(
        db.execute("SELECT kind, COUNT(*) FROM event WHERE code=? GROUP BY kind", (code,))
    )
    for kind, label in (
        ("correction", "정기보고서 정정"),
        ("dilution", "증자·주식연계채권 결정"),
        ("warning", "경고성 공시"),
        ("auditor_change", "감사인 변경"),
    ):
        if counts.get(kind):
            out.append(f"{label} {counts[kind]}건 (최근 3년 내)")
    if m["peak_warning"]:
        out.append("경기민감 이익 정점 가능성")
    elif db.execute("SELECT cyclical FROM company WHERE code=?", (code,)).fetchone()[0]:
        out.append("경기·원자재에 민감한 업종: 최근 증가가 가격 사이클일 수 있음")
    if m["ttm_op"] and m["ttm_ni"] and m["ttm_op"] > 0 and m["ttm_ni"] > m["ttm_op"] * 1.1:
        out.append("순이익이 영업이익보다 큼: 일회성·투자 이익이 섞여 PER이 낮아 보일 수 있음")
    if m["fcf"] is not None and m["fcf"] < 0:
        out.append("잉여현금흐름 마이너스 (설비투자가 영업현금흐름보다 큼)")
    if m["debt_ratio"] is not None and m["debt_ratio"] > 300:
        out.append(f"부채비율 {m['debt_ratio']:.0f}%")
    if m["equity"] is not None and m["equity"] <= 0:
        out.append("자본총계 마이너스")
    if counts.get("proxy"):
        out.append("영업이익 대신 세전이익 사용")
    failed = sum(1 for _, passed in verify(db, code) if not passed)
    if failed:
        out.append(f"검산 불일치 {failed}건: 정정·중단사업 재작성 가능성이 있어 판정 신뢰가 낮음")
    if m["current_ratio"] is not None and m["current_ratio"] < 100:
        out.append(f"유동비율 {m['current_ratio']:.0f}% (1년 안에 갚을 빚이 유동자산보다 큼)")
    return out


def main():
    if not DB.exists():
        print(f"no database: {DB} (run collect.py first)", file=sys.stderr)
        return 1
    db = sqlite3.connect(DB)
    db.executescript(
        "DROP TABLE IF EXISTS analysis; CREATE TABLE analysis(code TEXT PRIMARY KEY, class TEXT, reasons TEXT, cautions TEXT, metrics TEXT, checks TEXT);"
    )
    counts = {}
    for code, cyclical in db.execute("SELECT code, cyclical FROM company").fetchall():
        m = metrics(db, code, cyclical)
        label, reasons = classify(m)
        counts[label] = counts.get(label, 0) + 1
        db.execute(
            "INSERT INTO analysis VALUES(?,?,?,?,?,?)",
            (
                code,
                label,
                json.dumps(reasons, ensure_ascii=False),
                json.dumps(cautions(db, code, m), ensure_ascii=False),
                json.dumps(m),
                json.dumps(verify(db, code), ensure_ascii=False),
            ),
        )
    db.commit()
    quality.add_ranks(db)
    changes = tracking.record(db)
    print(f"판정·신호 기록 추가 {changes}건")
    print(f"주석 반영 재평가 기록 추가 {review.record(db)}건")
    print({LABELS[k]: v for k, v in counts.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
