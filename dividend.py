#!/usr/bin/env python3
"""Dividend safety, dividend stock selection, monitoring, entry timing and foreign investor streaks.

Run after analyze.py: python3 dividend.py. It adds "dividend" and "foreign" to every company's metrics and records
changes of the monitoring state in dividend_state. None of it changes the verdict (BUY, SELL, ...).
Thresholds are in dividend_rules.json; their meaning and origin in docs/dividend_basis.md.
"""

import json
import sqlite3
import sys
from bisect import bisect_right
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

import balance
import flow
from analyze import DB, series

ROOT = Path(__file__).resolve().parent
RULES = json.loads((ROOT / "dividend_rules.json").read_text(encoding="utf-8"))
# companies the user holds, one code per line; kept in data/ (not committed)
HOLDINGS = ROOT / "data" / "holdings.txt"
TABLES = """
CREATE TABLE IF NOT EXISTS dividend(code TEXT, date TEXT, amount REAL, PRIMARY KEY(code, date));
CREATE TABLE IF NOT EXISTS dividend_status(code TEXT PRIMARY KEY, ok INTEGER, fetched_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS sector(code TEXT PRIMARY KEY, sector TEXT);
CREATE TABLE IF NOT EXISTS dividend_state(code TEXT, recorded_at TEXT, state TEXT, reasons TEXT, PRIMARY KEY(code, recorded_at));
"""
PASS, CAUTION, FAIL, UNKNOWN, NA = "pass", "caution", "fail", "unknown", "na"
STATES = ["OK", "WARN", "REVIEW"]
# exchange notices filed as warnings that say nothing bad about the company: short halts around news, share changes, lifted cases
ROUTINE_NOTICES = ("중요내용공시", "무상증자", "액면", "주식분할", "주식병합", "미지정", "제외 결정")


def day(text):
    return date.fromisoformat(text)


# ---- the payments

def per_year(payments, as_of):
    """Usual number of payments a year: from the last three finished years, else the last twelve months."""
    counts = [n for n in (sum(d.year == year for d, _ in payments) for year in range(as_of.year - 3, as_of.year)) if n]
    if not counts:
        counts = [sum(as_of - d < timedelta(days=366) for d, _ in payments)]
    return max(1, min(12, round(median(counts))))


def split_special(payments, market):
    """(regular, special). A special is far above the recent payments, is not what this season usually pays, and the
    next payment does not stay there. A Korean company pays it together with the regular dividend, so only the part
    above what this season paid a year ago is special; in the US it is a payment of its own."""
    regular, special = [], []
    for index, (when, amount) in enumerate(payments):
        before = [a for _, a in regular[-8:]]
        if len(before) >= 2:
            annual = len(before) >= 3 and (regular[-1][0] - regular[-3][0]).days > 500
            multiple = RULES["special"]["annual_multiple" if annual else "multiple"]
            if amount >= multiple * median(before):
                seasons = sum(
                    any(abs((when - d).days - 365 * back) <= 100 and 0.6 <= a / amount <= 1.67 for d, a in payments[:index])
                    for back in (1, 2, 3)
                )
                following = payments[index + 1][1] if index + 1 < len(payments) else None
                # a Korean year-end dividend is large every year: one earlier year like it is enough to call it usual
                if seasons < (1 if market == "KR" else 2) and (following is None or following < 0.6 * amount):
                    usual = 0.0
                    if market == "KR":
                        year_ago = [(abs((when - d).days - 365), a) for d, a in regular if abs((when - d).days - 365) <= 60]
                        usual = min(year_ago)[1] if year_ago else before[-1]
                        regular.append((when, usual))
                    special.append((when, round(amount - usual, 6)))
                    continue
        regular.append((when, amount))
    return regular, special


def annual_rate(regular, market, as_of):
    """Regular dividend per share a year as of a day; 0 when nothing was paid for too long."""
    paid = [p for p in regular if p[0] <= as_of]
    if not paid:
        return 0.0
    count = per_year(paid, as_of)
    age = (as_of - paid[-1][0]).days
    if age > (200 if market == "US" and count >= 3 else 460):
        return 0.0
    if market == "US" and count >= 3:  # monthly or quarterly: the latest payment, as a forward rate
        return paid[-1][1] * (12 if count >= 10 else 4)
    return sum(a for _, a in paid[-count:])


def fiscal_year(when, market, payments):
    """The year a payment belongs to. Many Korean companies moved the year-end ex-date from December to spring: the
    first spring payment after a year without a December one is that year's final dividend."""
    if market == "KR" and when.month <= 4 and not any(d.year == when.year and d < when for d, _ in payments):
        december = {d.year for d, _ in payments if d.month == 12}
        if when.year - 1 not in december and any(year < when.year - 1 for year in december):
            return when.year - 1
    return when.year


def yearly(regular, market, as_of):
    """{finished year: regular dividend per share}; years after the first payment without one are 0."""
    last = as_of.year - (2 if market == "KR" and as_of.month <= 4 else 1)
    found = {}
    for when, amount in regular:
        year = fiscal_year(when, market, regular)
        found[year] = found.get(year, 0.0) + amount
    if not found:
        return {}
    return {year: round(found.get(year, 0.0), 6) for year in range(min(found), last + 1)}


def current_cut(regular, market, as_of):
    """Text when the latest payment is below the one it should be compared with."""
    if len(regular) < 2:
        return None
    latest_day, latest = regular[-1]
    count = per_year(regular, as_of)
    if market == "US" and count >= 3:
        earlier = [a for d, a in regular[:-1] if (latest_day - d).days <= 370]
        base = max(earlier, default=None)
    else:  # interim and year-end differ: compare with the same season a year ago
        same = [(abs((latest_day - d).days - 365), a) for d, a in regular[:-1] if 270 <= (latest_day - d).days <= 460]
        base = min(same)[1] if same else None
    if base and latest < base * (1 - RULES["cut_tolerance"]):
        return f"최근 배당 {latest:,.6g} 이 비교 대상 {base:,.6g} 보다 {(1 - latest / base) * 100:.0f}% 적음 ({latest_day})"
    return None


def cagr(values, end, years):
    first, last = values.get(end - years), values.get(end)
    if not first or not last or first <= 0 or last <= 0:
        return None
    return ((last / first) ** (1 / years) - 1) * 100


def cuts(by_year, paid_totals, market):
    """[(year, how)] of yearly drops in the recent years. how is "cut" or "check" when the cash paid did not fall."""
    found = []
    years = sorted(by_year)[-RULES["history_years"] - 1:]
    for before, year in zip(years, years[1:]):
        if by_year[before] <= 0 or by_year[year] >= by_year[before] * (1 - RULES["cut_tolerance"]):
            continue
        how = "cut"
        if market == "KR":  # per-share history has gaps; ask the cash flow statements as well
            pairs = [(paid_totals.get(y - 1), paid_totals.get(y)) for y in (year, year + 1)]
            known = [(a, b) for a, b in pairs if a and b is not None]
            if known and all(b >= a * (1 - RULES["cut_tolerance"]) for a, b in known):
                how = "check"
        found.append((year, how))
    return found


# ---- price

def month_ends(closes, as_of, months):
    """The last close of each of the finished months before as_of."""
    found = {}
    for when, close in closes:
        if (when.year, when.month) < (as_of.year, as_of.month):
            found[(when.year, when.month)] = (when, close)
    return [found[k] for k in sorted(found)[-months:]]


def average_yield(regular, market, closes, as_of):
    """(5-year average yield %, number of months), the average is None when the history is too short."""
    values = []
    for when, close in month_ends(closes, as_of, RULES["timing"]["months"]):
        rate = annual_rate(regular, market, when)
        if rate > 0 and close > 0:
            values.append(rate / close * 100)
    if len(values) < RULES["timing"]["min_months"]:
        return None, len(values)
    return sum(values) / len(values), len(values)


def rsi(closes, period=14):
    if len(closes) <= period:
        return None
    changes = [b - a for a, b in zip(closes, closes[1:])]
    gain = sum(max(c, 0) for c in changes[:period]) / period
    loss = sum(max(-c, 0) for c in changes[:period]) / period
    for c in changes[period:]:
        gain = (gain * (period - 1) + max(c, 0)) / period
        loss = (loss * (period - 1) + max(-c, 0)) / period
    if loss == 0:
        return 100.0 if gain else None
    return 100 - 100 / (1 + gain / loss)


# ---- safety

def ratio(paid, base):
    return None if paid is None or base is None or base <= 0 else paid / base * 100


def graded(value, limits, higher_is_better=False):
    if higher_is_better:
        return PASS if value >= limits["pass"] else CAUTION if value >= limits["fail"] else FAIL
    return PASS if value <= limits["pass"] else CAUTION if value <= limits["fail"] else FAIL


def statements(values, market):
    """{fiscal year end: figures used for dividend safety}"""
    out = {}
    for end in sorted(set(values["ocf"]) | set(values["net_income"])):
        paid, ocf, capex = values["dividends_paid"].get(end), values["ocf"].get(end), values["capex"].get(end)
        interest, operating = values["interest"].get(end), values["op_income"].get(end)
        out[end] = {
            "paid": None if paid is None else abs(paid),
            "net_income": values["net_income"].get(end),
            "fcf": None if ocf is None or capex is None else ocf - abs(capex),
            "revenue": values["revenue"].get(end),
            "margin": None if operating is None or not values["revenue"].get(end) else operating / values["revenue"][end] * 100,
            "coverage": None if operating is None or not interest else operating / abs(interest),
            "net_debt": balance.net_debt(values, end, market),
            "debt": values["debt"].get(end),
        }
    return out


def trend(figures, key):
    """(status, text) of whether a figure grew over the recent fiscal years."""
    known = [(end, f[key]) for end, f in sorted(figures.items())[-RULES["history_years"]:] if f[key] is not None]
    if len(known) < 4:
        return UNKNOWN, f"자료 {len(known)}년"
    (first_end, first), (end, last) = known[0], known[-1]
    span = int(end[:4]) - int(first_end[:4])
    if first > 0 and last > 0 and span:
        rate = ((last / first) ** (1 / span) - 1) * 100
        return (PASS if rate > 0 else FAIL), f"{first_end[:4]}→{end[:4]} 연 {rate:+.1f}%"
    return (PASS if last > first else FAIL), f"{first_end[:4]}→{end[:4]} {'늘어남' if last > first else '줄어듦'} (적자 포함)"


def rising(figures):
    periods = RULES["net_debt_rising_periods"]
    known = [f["net_debt"] for _, f in sorted(figures.items())][-periods - 1:]
    if len(known) <= periods or any(v is None for v in known):
        return None
    return known[-1] > 0 and all(b > a for a, b in zip(known, known[1:]))


def safety_checks(figures, kind, cut_years, years_known, now_cut, last_year):
    """{name: [status, text]}; kind is "reit", "utility" or ""."""
    end = max(figures, default=None)
    f = figures.get(end) or {}
    paid, out = f.get("paid"), {}
    for name, base, label in (("payout_ni", f.get("net_income"), "순이익"), ("payout_fcf", f.get("fcf"), "잉여현금흐름")):
        if kind == "reit":
            out[name] = [NA, "리츠·부동산은 FFO 로 봐야 해 판단하지 않음"]
        elif name == "payout_fcf" and kind == "utility" and base is not None and base <= 0:
            out[name] = [NA, "규제 유틸리티는 설비투자로 잉여현금흐름이 음수일 수 있음"]
        elif not paid or base is None:
            out[name] = [UNKNOWN, "공시에서 배당 지급액을 찾지 못함" if not paid else f"{label} 없음"]
        elif base <= 0:
            out[name] = [FAIL, f"{label}이 0 이하인데 배당 지급"]
        else:
            value = paid / base * 100
            out[name] = [graded(value, RULES[name]), f"{value:.0f}% ({end[:4]})"]
    coverage = f.get("coverage")
    if coverage is not None:
        out["coverage"] = [graded(coverage, RULES["coverage"], higher_is_better=True), f"{coverage:.1f}배"]
    elif f.get("debt") == 0:
        out["coverage"] = [PASS, "차입금 없음"]
    else:
        out["coverage"] = [UNKNOWN, "이자 항목 없음"]
    hard = [y for y, how in cut_years if how == "cut"]
    soft = [str(y) for y, how in cut_years if how == "check"]
    if now_cut or (hard and max(hard) >= last_year):
        out["cut"] = [FAIL, now_cut or f"{max(hard)}년 주당 배당 감소 (직전 회계연도)"]
    elif hard:
        out["cut"] = [CAUTION, f"{', '.join(map(str, hard))}년 주당 배당 감소 이력"]
    elif soft:
        out["cut"] = [CAUTION, f"{', '.join(soft)}년 주당 배당은 줄었으나 지급 총액은 유지 (확인 필요)"]
    elif years_known < RULES["history_years"]:
        out["cut"] = [UNKNOWN, f"연속 배당 {years_known}년"]
    else:
        out["cut"] = [PASS, f"최근 {RULES['history_years']}년 감소 없음"]
    up = rising(figures)
    out["net_debt"] = [UNKNOWN, "자료 부족"] if up is None else [CAUTION, f"순차입금 {RULES['net_debt_rising_periods']}년 연속 증가"] if up else [PASS, "계속 늘지는 않음"]
    return out


def safety_label(checks, kind):
    states = [s for s, _ in checks.values()]
    if FAIL in states:
        return "위험"
    if kind == "reit":  # the payout tests that matter cannot be made, so it is neither safe nor merely cautious
        return "업종 확인"
    if CAUTION in states:
        return "주의"
    if any(checks[k][0] == UNKNOWN for k in ("payout_ni", "payout_fcf", "coverage", "cut")):
        return "확인 불가"
    return "안전"


def selection(rate_yield, safety, growth):
    """Dividend stock result for a company; None when the yield does not reach the floor."""
    if rate_yield is None or rate_yield < RULES["yield"]["min"]:
        return None
    if rate_yield >= RULES["yield"]["trap"]:
        return "함정 의심"
    states = [s for s, _ in growth.values()]
    if safety == "위험" or FAIL in states:
        return "미달"
    if safety in ("확인 불가", "업종 확인") or UNKNOWN in states:
        return "확인 불가"
    return "통과" if safety == "안전" else "조건부"


# ---- monitoring (never sells; asks a person to look)

def monitor(figures, kind, now_cut, stopped, freeze, events, audit_bad, div_cagr3, as_of):
    """(state, [reasons])"""
    found = []  # (level, text)
    if stopped:
        found.append((2, "배당이 끊김: 예정 시기가 지나도록 지급 없음"))
    elif now_cut:
        found.append((2, "배당 삭감: " + now_cut))
    elif freeze:
        found.append((1, freeze))
    ends = sorted(figures)
    for name, key, label in (("payout_fcf", "fcf", "잉여현금흐름"), ("payout_ni", "net_income", "순이익")):
        if kind == "reit" or (kind == "utility" and key == "fcf"):
            continue
        over = []
        for end in ends[-2:]:
            f = figures[end]
            over.append(bool(f["paid"]) and f[key] is not None and (f[key] <= 0 or f["paid"] > f[key]))
        if over and over[-1]:
            twice = len(over) == 2 and over[0]
            found.append((2 if twice else 1, f"지급 여력: 배당이 {label}보다 많음 ({'2년 연속' if twice else ends[-1][:4]})"))
    f = figures[ends[-1]] if ends else {}
    weak = f.get("coverage") is not None and f["coverage"] < RULES["coverage"]["fail"]
    up = bool(rising(figures))
    if weak or up:
        parts = ([f"이자보상배율 {f['coverage']:.1f}배"] if weak else []) + (["순차입금 연속 증가"] if up else [])
        found.append((2 if weak and up else 1, "빚 부담: " + ", ".join(parts)))
    since = (as_of - timedelta(days=365)).isoformat()
    kinds = {k for when, k, _ in events if when >= since}
    titles = [t for when, k, t in events if when >= since and k == "warning" and not any(word in t for word in ROUTINE_NOTICES)]
    if titles or audit_bad:
        found.append((2, "경고 공시: " + (titles[-1] if titles else "감사의견 비적정 등")))
    soft = [name for k, name in (("correction", "정정 공시"), ("auditor_change", "감사인 변경")) if k in kinds]
    if soft:
        found.append((1, "최근 1년 " + ", ".join(soft)))
    declines = []
    status, _ = trend(figures, "revenue")
    if status == FAIL:
        declines.append("매출 감소")
    margins = [figures[e]["margin"] for e in ends[-3:] if figures[e]["margin"] is not None]
    if len(margins) == 3 and margins[0] - margins[-1] > 2 and margins[1] > margins[-1]:
        declines.append("영업이익률 하락")
    if div_cagr3 is not None and div_cagr3 <= 0:
        declines.append("배당 성장 정체")
    if len(declines) >= 2:
        found.append((2 if len(declines) >= 3 else 1, "구조적 약화: " + ", ".join(declines)))
    level = max((l for l, _ in found), default=0)
    return STATES[level], [text for _, text in sorted(found, key=lambda x: -x[0])]


def freeze_text(regular, market, as_of):
    """A quarterly or monthly payer that used to raise and has not for more than a year."""
    if market != "US" or per_year(regular, as_of) < 3 or len(regular) < 12:
        return None
    latest_day, latest = regular[-1]
    old = [a for d, a in regular if (latest_day - d).days >= 410]
    if len(old) >= 5 and abs(latest - old[-1]) <= latest * 0.005 and old[-1] > old[-5] * 1.005:
        return f"1년 넘게 배당 동결 (회당 {latest:,.6g})"
    return None


def evaluate(market, payments, figures, closes, kind, events, audit_bad, per=None, pbr=None, fetched=True):
    """Everything dividend-related of one company. payments and closes are [(date, value)] in date order."""
    if not closes:
        return None
    as_of = closes[-1][0]
    price = closes[-1][1]
    payments = [(d, a) for d, a in payments if d <= as_of and a > 0]
    end = max(figures, default=None)
    filed = bool(end and figures[end]["paid"])
    recent = bool(payments) and (as_of - payments[-1][0]).days <= 730
    if not recent:
        status = "unknown" if not fetched or (filed and not payments) else "none"
        return {"status": status, "filed": filed, "as_of": as_of.isoformat()}
    regular, special = split_special(payments, market)
    rate = annual_rate(regular, market, as_of)
    by_year = yearly(regular, market, as_of)
    totals = {int(e[:4]): f["paid"] for e, f in figures.items() if f["paid"] is not None}
    cut_years = cuts(by_year, totals, market)
    now_cut = current_cut(regular, market, as_of)
    stopped = rate == 0
    last_year = max(by_year, default=as_of.year - 1)
    div_cagr3, div_cagr5 = cagr(by_year, last_year, 3), cagr(by_year, last_year, 5)
    streak_years = 0  # finished years in a row with a dividend
    while by_year.get(last_year - streak_years, 0) > 0:
        streak_years += 1
    checks = safety_checks(
        figures, kind, cut_years, streak_years, now_cut or ("배당이 끊김" if stopped else None), last_year)
    safety = safety_label(checks, kind)
    # the Kanchi selection asks for no decrease at all in the five years, which is stricter than the safety view
    dropped = [str(y) for y, how in cut_years if how == "cut"]
    if now_cut or stopped or dropped:
        kept = [FAIL, f"{', '.join(dropped)}년 감소" if dropped else "최근 지급 감소·중단"]
    else:  # a drop the cash flow statements do not confirm, or a short history, is left open
        kept = [UNKNOWN if checks["cut"][0] != PASS else PASS, checks["cut"][1]]
    growth = {"revenue": list(trend(figures, "revenue")), "earnings": list(trend(figures, "net_income")), "dividend": kept}
    rate_yield = rate / price * 100 if price else None
    average, months = average_yield(regular, market, closes, as_of)
    alpha = RULES["timing"]["alpha_pp"]
    gap = None if average is None or rate_yield is None else rate_yield - average
    state, reasons = monitor(figures, kind, now_cut, stopped, freeze_text(regular, market, as_of), events, audit_bad, div_cagr3, as_of)
    f = figures.get(end) or {}
    return {
        "status": "paying",
        "as_of": as_of.isoformat(),
        "stale": not fetched,
        "price": price,
        "kind": kind,
        "rate": rate,
        "yield": rate_yield,
        "per_year": per_year(regular, as_of),
        "last_date": payments[-1][0].isoformat(),
        "last_amount": payments[-1][1],
        "recent": [[d.isoformat(), a, next((x for s, x in special if s == d), 0)] for d, a in payments[-8:]],
        "special_year": sum(a for d, a in special if (as_of - d).days <= 365),
        "by_year": {str(y): by_year[y] for y in sorted(by_year)[-6:]},
        "cuts": cut_years,
        "streak_years": streak_years,
        "cagr3": div_cagr3,
        "cagr5": div_cagr5,
        "figures": {e[:4]: figures[e] for e in sorted(figures)[-RULES["history_years"]:]},
        "payout_ni": ratio(f.get("paid"), f.get("net_income")),
        "payout_fcf": ratio(f.get("paid"), f.get("fcf")),
        "coverage": f.get("coverage"),
        "checks": checks,
        "safety": safety,
        "growth": growth,
        "selection": selection(rate_yield, safety, growth),
        "average_yield": average,
        "average_months": months,
        "yield_gap": gap,
        "timing": gap is not None and gap >= alpha,
        "target_price": None if average is None or not rate else rate / ((average + alpha) / 100),
        "state": state,
        "state_reasons": reasons,
        "rsi": rsi([c for _, c in closes[-250:]]),
        "per": per,
        "pbr": pbr,
    }


# ---- the database

def kind_of(sector):
    return "reit" if sector == "Real Estate" else "utility" if sector == "Utilities" else ""


def company_values(db, code):
    return {item: series(db, code, "FY", item) for item in (*balance.ITEMS, "capex")}


def holdings():
    if not HOLDINGS.is_file():
        return []
    lines = (line.split("#")[0].strip() for line in HOLDINGS.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line]


def stale_flow(db, when):
    newest = db.execute("SELECT MAX(date) FROM investor").fetchone()[0]
    return when != newest


def compute(db, code, market, metrics):
    payments = [(day(d), a) for d, a in db.execute("SELECT date, amount FROM dividend WHERE code=? ORDER BY date", (code,))]
    status = db.execute("SELECT ok FROM dividend_status WHERE code=?", (code,)).fetchone()
    closes = [(day(d), c) for d, c in db.execute("SELECT date, close FROM close_raw WHERE code=? ORDER BY date", (code,))]
    sector = db.execute("SELECT sector FROM sector WHERE code=?", (code,)).fetchone()
    events = db.execute("SELECT date, kind, title FROM event WHERE code=? ORDER BY date", (code,)).fetchall()
    return evaluate(
        market, payments, statements(company_values(db, code), market), closes, kind_of(sector and sector[0]), events,
        metrics.get("audit_bad"), metrics.get("per"), metrics.get("pbr"), fetched=bool(status and status[0]),
    )


def record(db, code, found, now):
    """Add a row when the monitoring state or its reasons change. Returns whether one was added."""
    if not found or found.get("status") != "paying":
        return False
    reasons = json.dumps(found["state_reasons"], ensure_ascii=False)
    last = db.execute("SELECT state, reasons FROM dividend_state WHERE code=? ORDER BY recorded_at DESC LIMIT 1", (code,)).fetchone()
    # amounts inside a reason move every day; only a change of state or of which reasons apply is news
    names = lambda text: [r.split(":")[0] for r in json.loads(text)]
    if last and last[0] == found["state"] and names(last[1]) == names(reasons):
        return False
    db.execute("INSERT OR REPLACE INTO dividend_state VALUES(?,?,?,?)", (code, now, found["state"], reasons))
    return True


def apply(db, now=None):
    db.executescript(TABLES + flow.TABLES)
    now = now or datetime.now().astimezone().isoformat(timespec="seconds")
    changes, paying = 0, 0
    rules = flow.rules_version()
    rows = db.execute("SELECT code, market, metrics, class FROM company JOIN analysis USING(code)").fetchall()
    for code, market, text, label in rows:
        m = json.loads(text)
        m["dividend"] = compute(db, code, market, m)
        m["foreign"] = None
        if market == "KR":
            found = flow.streak(db.execute(
                "SELECT date, foreign_net, institution_net, foreign_ratio, traded, usual FROM investor WHERE code=? ORDER BY date", (code,)).fetchall())
            closes = [c for (c,) in db.execute("SELECT close FROM price WHERE code=? ORDER BY date", (code,))]
            m["foreign"] = flow.judge(found, closes, label, m)
            last = found and db.execute(
                "SELECT close FROM close_raw WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1", (code, found["date"])).fetchone()
            # a streak that stopped being updated is not today's signal
            if found and last and not stale_flow(db, found["date"]):
                flow.record(db, code, m["foreign"], last[0], rules)
        changes += record(db, code, m["dividend"], now)
        paying += bool(m["dividend"] and m["dividend"]["status"] == "paying")
        db.execute("UPDATE analysis SET metrics=? WHERE code=?", (json.dumps(m, ensure_ascii=False), code))
    db.commit()
    return len(rows), paying, changes


def main():
    if not DB.exists():
        print(f"no database: {DB} (run collect.py and analyze.py first)", file=sys.stderr)
        return 1
    count, paying, changes = apply(sqlite3.connect(DB))
    print(f"배당·수급 분석 {count}곳 (최근 2년 배당 {paying}곳, 감시 상태 변화 {changes}건)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
