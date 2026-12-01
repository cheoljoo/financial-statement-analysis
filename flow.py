#!/usr/bin/env python3
"""Foreign investor streaks, and which of them are worth a buy or sell review.

A streak alone did not tell what the price did next (docs/foreign_flow.md), so a review needs the flow conditions and
the state of the company together. dividend.py calls this for every Korean company; signals are kept in flow_signal.

python3 flow.py backtest   checks the flow conditions again against what market-data-hub has stored
"""

import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import signals

ROOT = Path(__file__).resolve().parent
RULES = json.loads((ROOT / "flow_rules.json").read_text(encoding="utf-8"))
TABLES = """
CREATE TABLE IF NOT EXISTS investor(code TEXT, date TEXT, foreign_net REAL, institution_net REAL, foreign_ratio REAL, traded REAL,
  usual REAL, PRIMARY KEY(code, date));
CREATE TABLE IF NOT EXISTS flow_signal(code TEXT, date TEXT, side TEXT, grade TEXT, close REAL, checks TEXT, rules TEXT,
  PRIMARY KEY(code, date, side));
"""
REVIEW, FLOW_ONLY = "review", "flow"  # all conditions / only the flow ones
SIDES = {1: "buy", -1: "sell"}


def usual_trading(traded):
    """{date: average trading value of the volume_base_days trading days before it}. traded: {date: value}."""
    days, count = sorted(traded), RULES["volume_base_days"]
    return {d: sum(traded[x] for x in days[i - count:i]) / count for i, d in enumerate(days) if i >= count}


def streak(rows):
    """The run of same-direction net buying that ends at the latest day.
    rows: [(date, foreign net, institution net, foreign ratio, trading value, usual trading value)] in date order."""
    rows = [r for r in rows if r[1] is not None]
    if not rows:
        return None
    sign = (rows[-1][1] > 0) - (rows[-1][1] < 0)
    run = []
    for row in reversed(rows):
        if not sign or (row[1] > 0) - (row[1] < 0) != sign:
            break
        run.append(row)
    ratios = [(r[0], r[3]) for r in rows if r[3] is not None]
    start = run[-1][0] if run else None
    before = [v for d, v in ratios if start and d < start]
    amount = sum(r[1] for r in run)
    traded = [r[4] for r in run]
    usual = run[-1][5] if run else None  # what was normal before the run started
    return {
        "date": rows[-1][0],
        "direction": sign,
        "days": len(run),
        "start": start,
        "amount": amount,
        "institution": sum(r[2] for r in run if r[2] is not None),
        # share of the money traded during the run that was the foreigners' net buying or selling
        "intensity": abs(amount) / sum(traded) * 100 if run and all(traded) else None,
        # trading value a day during the run against the days before it
        "volume": sum(traded) / len(traded) / usual if run and all(traded) and usual else None,
        "net20": sum(r[1] for r in rows[-20:]),
        "ratio": ratios[-1][1] if ratios else None,
        "ratio_change": ratios[-1][1] - before[-1] if ratios and before else None,
    }


def judge(found, closes, label, metrics):
    """Add "side", "grade" and "checks" to a streak. closes: dividend-adjusted closes in date order."""
    if not found:
        return found
    found.update(side=None, grade=None, checks=[], label=label)
    sign = found["direction"]
    if not sign or found["days"] < RULES["streak_days"]:
        return found
    buying = sign > 0
    days = RULES["ma_days"]
    average = sum(closes[-days:]) / days if len(closes) >= days else None
    intensity, volume = found["intensity"], found["volume"]
    needed = RULES["volume_ratio"][SIDES[sign]]
    flow = [
        ["강도", intensity is not None and intensity >= RULES["intensity_pct"],
         "-" if intensity is None else f"거래대금의 {intensity:.1f}% (기준 {RULES['intensity_pct']}%)"],
        ["거래 동반", volume is not None and volume >= needed,
         "-" if volume is None else f"거래대금이 평소의 {volume:.1f}배 (기준 {needed}배)"],
        ["기관 동행", found["institution"] * sign > 0, f"같은 기간 기관 {found['institution'] / 1e8:+,.0f}억원"],
        ["가격 추세", average is not None and (closes[-1] > average) == buying and closes[-1] != average,
         "-" if average is None else f"{days}일 평균 {'위' if closes[-1] > average else '아래'}"],
    ]
    if buying:
        company = [["기업 상태", label in RULES["buy_classes"], f"재무 판정 {label}"]]
    else:
        shown = [name for step, name, _, on in signals.signals(metrics) if on and step in RULES["sell_signal_steps"]]
        weak = label in RULES["sell_classes"] or bool(shown)
        company = [["기업 상태", weak, f"재무 판정 {label}" + (f", 매도 신호: {', '.join(shown)}" if shown else ", 매도 신호 없음")]]
    flow_met = all(ok for _, ok, _ in flow)
    grade = REVIEW if flow_met and company[0][1] else FLOW_ONLY if flow_met else None
    found.update(side=SIDES[sign], grade=grade, checks=flow + company)
    return found


def record(db, code, found, close, rules):
    """Keep every signal on its day, so that what prices did afterwards can be measured later."""
    if not found or not found.get("grade"):
        return False
    done = db.execute(
        "INSERT OR IGNORE INTO flow_signal VALUES(?,?,?,?,?,?,?)",
        (code, found["date"], found["side"], found["grade"], close, json.dumps(found["checks"], ensure_ascii=False), rules))
    return bool(done.rowcount)


def rules_version():
    return json.dumps({k: v for k, v in RULES.items() if not k.startswith("_")}, ensure_ascii=False, sort_keys=True)


# ---- checking the flow conditions on stored history

def backtest():
    """Excess return over the average of all stocks after the first day the flow conditions hold, entering at the next
    close. The company condition is left out: past verdicts cannot be rebuilt without looking ahead."""
    from collect import Hub, PROJECT, UNIVERSE

    hub = Hub(PROJECT)
    data = {}
    for code, *_ in json.loads(UNIVERSE.read_text(encoding="utf-8"))["KR"]:
        flows = hub.get("stock_index", f"investor:KR:{code}")
        prices = {d: v for d, v in hub.get("yahoo", f"KR:{code}", start="2025-06-01").items() if "adj_close" in v and "close" in v}
        if len(flows) >= 20:
            data[code] = (sorted(prices), prices, flows)
    horizons = (5, 10, 20)
    market = {h: defaultdict(list) for h in horizons}
    for days, prices, _ in data.values():
        for i, d in enumerate(days):
            for h in horizons:
                if i + 1 + h < len(days):
                    market[h][d].append(prices[days[i + 1 + h]]["adj_close"] / prices[days[i + 1]]["adj_close"] - 1)
    market = {h: {d: sum(v) / len(v) for d, v in found.items()} for h, found in market.items()}
    names = ["3일 연속", "+강도", "+거래 동반", "+기관 동행", "+가격 추세 (수급 조건 전부)", "(참고) 연속 + 거래 동반만"]
    results = {(side, name): [] for side in ("buy", "sell") for name in names}
    for days, prices, flows in data.values():
        rows, previous = [], {}
        usual = usual_trading({d: prices[d]["close"] * prices[d].get("volume", 0) for d in days})
        for i, d in enumerate(days):
            if d not in flows or "foreign" not in flows[d]:
                continue
            v = flows[d]
            rows.append((d, v["foreign"], v.get("institution"), None, prices[d]["close"] * prices[d].get("volume", 0), usual.get(d)))
            found = judge(streak(rows[-60:]), [prices[x]["adj_close"] for x in days[max(0, i - 120):i + 1]], "", {})
            if not found["side"]:
                continue
            ok = [c[1] for c in found["checks"][:4]]
            wanted = [ok[:0], ok[:1], ok[:2], ok[:3], ok[:4], ok[1:2]]
            for conditions, name in zip(wanted, names):
                if all(conditions):
                    key = (found["side"], name)
                    if previous.get(key) != i - 1:  # only the first day of a run
                        after = {h: prices[days[i + 1 + h]]["adj_close"] / prices[days[i + 1]]["adj_close"] - 1 - market[h][d]
                                 for h in horizons if i + 1 + h < len(days)}
                        results[key].append((d, after))
                    previous[key] = i
    dates = sorted(d for found in results.values() for d, _ in found)
    print(f"{len(data)}종목, 신호 기간 {dates[0]} ~ {dates[-1]}. 전체 평균 대비 초과수익 % (신호 다음 날 종가에 진입)")
    for (side, name), found in results.items():
        parts = []
        for h in horizons:
            by_day = defaultdict(list)
            for d, after in found:
                if h in after:
                    by_day[d].append(after[h])
            values = [x for v in by_day.values() for x in v]
            if len(values) < 20:
                parts.append(f"{h}일 n={len(values)}")
                continue
            daily = [sum(v) / len(v) for v in by_day.values()]
            # overlapping windows are not independent: count about one observation per h days
            t = statistics.mean(daily) / (statistics.stdev(daily) / math.sqrt(max(2, len(daily) / h)))
            parts.append(f"{h}일 {statistics.mean(values) * 100:+.2f} (중앙 {statistics.median(values) * 100:+.2f}, "
                         f"이긴 비율 {sum(x > 0 for x in values) / len(values):.0%}, n={len(values)}, t={t:.1f})")
        print(f"{'순매수' if side == 'buy' else '순매도'} {name}: " + " | ".join(parts))
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["backtest"]:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(backtest())
