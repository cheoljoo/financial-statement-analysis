"""Keep when each verdict and sell signal appeared, so that they can later be checked against what prices did.

verdict_history gets a row when a company's verdict or set of showing sell signals changes (and once at the start).
verdict_run gets a row for every analysis, so that gaps in the record can be seen. Neither table is ever rebuilt.
How to read them for an evaluation: docs/analysis_basis.md.
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path

import signals

# a change in these changes what a verdict or signal means
RULE_FILES = ("analyze.py", "signals.py", "balance.py", "direction.py")
GONE = "GONE"  # left the universe
SCHEMA = """
CREATE TABLE IF NOT EXISTS verdict_history(code TEXT, recorded_at TEXT, initial INTEGER, rules_changed INTEGER, class TEXT,
  signals TEXT, reasons TEXT, cautions TEXT, price_date TEXT, close REAL, adj_close REAL, market_cap REAL, metrics TEXT, rules TEXT,
  PRIMARY KEY(code, recorded_at));
CREATE TABLE IF NOT EXISTS verdict_run(run_at TEXT PRIMARY KEY, rules TEXT, companies INTEGER, changes INTEGER, price_dates TEXT);
"""
KEPT = (
    "latest_quarter", "per", "pbr", "roe", "op_margin", "rev_growth", "op_growth", "q_op_growth", "debt_ratio",
    "cash_conversion", "above_200d", "from_high", "rs_rank",
)


def rules_version():
    folder = Path(__file__).parent
    return hashlib.sha256(b"".join((folder / name).read_bytes() for name in RULE_FILES)).hexdigest()[:12]


def kept(m):
    out = {k: m.get(k) for k in KEPT}
    out["dcf_upside"] = (m.get("dcf") or {}).get("upside")
    out["ev_op"] = (m.get("balance") or {}).get("ev_op")
    trend = m.get("direction") or {}
    out["momentum"] = (trend.get("price") or {}).get("momentum")
    out["profit_direction"] = (trend.get("profitability") or {}).get("direction")
    return out


def last_close(db, table, code):
    return db.execute(f"SELECT date, close FROM {table} WHERE code=? ORDER BY date DESC LIMIT 1", (code,)).fetchone() or (None, None)


def record(db, now=None, rules=None):
    """Add what changed since the last record; returns how many rows."""
    db.executescript(SCHEMA)
    now = now or datetime.now().astimezone().isoformat(timespec="seconds")
    rules = rules or rules_version()
    before = db.execute("SELECT rules FROM verdict_run ORDER BY run_at DESC LIMIT 1").fetchone()
    rules_changed = int(bool(before) and before[0] != rules)
    last = {
        code: (label, shown)
        for code, label, shown, _ in db.execute("SELECT code, class, signals, MAX(recorded_at) FROM verdict_history GROUP BY code")
    }
    changes, seen = 0, set()
    for code, label, reasons, cautions, metrics in db.execute("SELECT code, class, reasons, cautions, metrics FROM analysis").fetchall():
        seen.add(code)
        m = json.loads(metrics)
        shown = json.dumps([f"{step}: {name}" for step, name, _, on in signals.signals(m) if on], ensure_ascii=False)
        if last.get(code) == (label, shown):
            continue
        price_date, close = last_close(db, "close_raw", code)
        db.execute(
            "INSERT OR REPLACE INTO verdict_history VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (code, now, int(code not in last), rules_changed, label, shown, reasons, cautions, price_date, close,
             last_close(db, "price", code)[1], m.get("market_cap"), json.dumps(kept(m)), rules),
        )
        changes += 1
    for code in set(last) - seen:
        if last[code][0] != GONE:
            db.execute(
                "INSERT OR REPLACE INTO verdict_history(code, recorded_at, initial, rules_changed, class, signals, rules) VALUES(?,?,0,?,?,'[]',?)",
                (code, now, rules_changed, GONE, rules),
            )
            changes += 1
    dates = db.execute(
        "SELECT market, MAX(date) FROM close_raw JOIN company USING(code) GROUP BY market ORDER BY market"
    ).fetchall()
    db.execute("INSERT OR REPLACE INTO verdict_run VALUES(?,?,?,?,?)", (now, rules, len(seen), changes, json.dumps(dict(dates))))
    db.commit()
    return changes


def history(db, code, limit=15):
    return db.execute(
        "SELECT recorded_at, initial, rules_changed, class, signals, price_date, close FROM verdict_history "
        "WHERE code=? ORDER BY recorded_at DESC LIMIT ?",
        (code, limit),
    ).fetchall()
