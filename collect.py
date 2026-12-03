#!/usr/bin/env python3
"""market-data-hub -> finstat.db.

Downloads and caching live in ~/market-data-hub (override with MARKET_DATA_HUB_DIR for the code).
Run: uv run --no-project --with yfinance python collect.py
--refresh downloads again even when the hub's copy is recent.
"""

import argparse
import datetime as dt
import json
import os
import sqlite3
import sys
from pathlib import Path

import dividend
import flow

HUB_DIR = Path(os.environ.get("MARKET_DATA_HUB_DIR", Path.home() / "market-data-hub"))
sys.path.insert(0, str(HUB_DIR))
try:
    from market_data_hub import Hub, financials
    from market_data_hub.core import FILING_AGE, PRICE_AGE
except ImportError:
    print(
        f"market-data-hub not found in {HUB_DIR}; clone it there or set MARKET_DATA_HUB_DIR",
        file=sys.stderr,
    )
    raise SystemExit(2) from None

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DB = DATA / "finstat.db"
PROJECT = "financial-statement-analysis"
SCHEMA = """
CREATE TABLE IF NOT EXISTS company(code TEXT PRIMARY KEY, market TEXT, name TEXT, cyclical INTEGER, collected_at TEXT);
CREATE TABLE IF NOT EXISTS financial(code TEXT, period_type TEXT, period_end TEXT, metric TEXT, value REAL, source TEXT,
  PRIMARY KEY(code, period_type, period_end, metric));
CREATE TABLE IF NOT EXISTS price(code TEXT, date TEXT, close REAL, PRIMARY KEY(code, date));
CREATE TABLE IF NOT EXISTS close_raw(code TEXT, date TEXT, close REAL, PRIMARY KEY(code, date));
CREATE TABLE IF NOT EXISTS quote(code TEXT PRIMARY KEY, market_cap REAL, currency TEXT);
CREATE TABLE IF NOT EXISTS event(code TEXT, date TEXT, kind TEXT, title TEXT, url TEXT);
CREATE TABLE IF NOT EXISTS problem(code TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS report_seen(code TEXT PRIMARY KEY, key TEXT);
CREATE TABLE IF NOT EXISTS report_failed(code TEXT PRIMARY KEY, key TEXT, tries INTEGER);
"""
# Filings that change a company's page: periodic reports (and their corrections) plus what kr_kind/us_kind flag.
KR_REPORTS = ("사업보고서", "반기보고서", "분기보고서", "감사보고서")
US_REPORTS = ("10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A")
MAX_TRIES = 3  # a report that cannot be read (a filer without US-GAAP figures, for one) is not asked for forever
SETTLE_DAYS = 2  # the numbers can appear after the filing, so a report this fresh is processed again next time
UNIVERSE = Path(__file__).parent / "universe.json"
# a Korean company takes about 30 DART calls; it is started only with this many left, so none is cut off half way
DART_PER_COMPANY = 100


def kr_kind(title):
    if "정정" in title and any(k in title for k in KR_REPORTS):
        return "correction"
    if any(
        k in title
        for k in (
            "유상증자결정",
            "전환사채권발행결정",
            "신주인수권부사채권발행결정",
            "교환사채권발행결정",
        )
    ):
        return "dilution"
    if any(k in title for k in ("횡령", "배임", "불성실공시", "관리종목", "거래정지", "상장폐지")):
        return "warning"
    return None


def us_kind(form, items):
    """(kind, title) of an SEC filing that is shown as an event, else None."""
    if form in ("10-K/A", "10-Q/A"):
        return "correction", form
    if form.startswith("NT 10"):
        return "warning", f"{form} (보고서 제출 지연)"
    if form == "8-K" and "4.02" in items:
        return "warning", "8-K 4.02 과거 재무제표 신뢰 불가 통지"
    if form == "8-K" and "4.01" in items:
        return "auditor_change", "8-K 4.01 감사인 변경"
    return None


def kr_rows(rows):
    """[(date, receipt number)] of the DART filings that matter."""
    found = []
    for row in rows:
        title = row.get("report_nm", "").strip()
        if any(k in title for k in KR_REPORTS) or kr_kind(title):
            date = row["rcept_dt"]
            found.append((f"{date[:4]}-{date[4:6]}-{date[6:]}", row["rcept_no"]))
    return found


def us_rows(recent):
    """[(date, accession number)] of the SEC filings that matter."""
    rows = zip(
        recent["form"],
        recent["filingDate"],
        recent["items"],
        recent["accessionNumber"],
        strict=True,
    )
    return [
        (date, accession)
        for form, date, items, accession in rows
        if form in US_REPORTS or us_kind(form, items)
    ]


def kr_filings(hub, code):
    start = f"{dt.date.today().year - 3}0101"
    data = financials.dart_json(
        hub,
        "list.json",
        f"kr/{code}/list_1.json",
        dt.timedelta(0),
        corp_code=financials.kr_corp_code(hub, code),
        bgn_de=start,
        page_count=100,
        page_no=1,
    )
    return kr_rows(data.get("list", []))


def us_filings(hub, code):
    cik = financials.us_cik(hub, code)
    data = financials.sec_json(
        hub,
        f"https://data.sec.gov/submissions/CIK{cik}.json",
        f"us/{code}/submissions.json",
        dt.timedelta(0),
    )
    return us_rows(data["filings"]["recent"])


def changed_reports(db, hub, universe, today, only=None):
    """{code: key to remember, or None when it has to be looked at again} for companies with a report not processed yet."""
    seen = dict(db.execute("SELECT code, key FROM report_seen").fetchall())
    known = {code for (code,) in db.execute("SELECT code FROM company")}
    changed = {}
    for market in ("KR", "US"):
        for code, *_ in universe[market]:
            if only and code not in only:
                continue
            try:
                rows = (kr_filings if market == "KR" else us_filings)(hub, code)
            except Exception as error:  # not a change: the next run asks again
                print(f"{code} 공시 목록 확인 실패: {type(error).__name__}", file=sys.stderr)
                continue
            date, number = max(rows, default=("", ""))
            key = f"{date}/{number}"
            if code in known and seen.get(code) == key:
                continue
            changed[code] = (
                None if date and (today - dt.date.fromisoformat(date)).days < SETTLE_DAYS else key
            )
    return changed


def remember(db, code, key):
    if key is not None:
        db.execute("INSERT OR REPLACE INTO report_seen VALUES(?,?)", (code, key))


def failed(db, code, key):
    """Count a run that could not read this report; after MAX_TRIES stop treating it as new."""
    if key is None:
        return
    row = db.execute("SELECT key, tries FROM report_failed WHERE code=?", (code,)).fetchone()
    tries = row[1] + 1 if row and row[0] == key else 1
    db.execute("INSERT OR REPLACE INTO report_failed VALUES(?,?,?)", (code, key, tries))
    if tries >= MAX_TRIES:
        remember(db, code, key)


def collect_kr_events(db, hub, code, max_age):
    corp = financials.kr_corp_code(hub, code)

    def dart(endpoint, doc_key, **params):
        return financials.dart_json(hub, endpoint, doc_key, max_age, **params)

    start = f"{dt.date.today().year - 3}0101"
    page = 1
    while page <= 20:
        data = dart(
            "list.json",
            f"kr/{code}/list_{page}.json",
            corp_code=corp,
            bgn_de=start,
            page_count=100,
            page_no=page,
        )
        for row in data.get("list", []):
            title = row.get("report_nm", "").strip()
            kind = kr_kind(title)
            if kind:
                date = row["rcept_dt"]
                db.execute(
                    "INSERT INTO event VALUES(?,?,?,?,?)",
                    (
                        code,
                        f"{date[:4]}-{date[4:6]}-{date[6:]}",
                        kind,
                        title,
                        f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={row['rcept_no']}",
                    ),
                )
        if page >= data.get("total_page", 1):
            break
        page += 1
    for year in range(dt.date.today().year - 3, dt.date.today().year):
        data = dart(
            "accnutAdtorNmNdAdtOpinion.json",
            f"kr/{code}/audit_{year}.json",
            corp_code=corp,
            bsns_year=year,
            reprt_code="11011",
        )
        for row in data.get("list", [])[:3]:
            if "당기" in row.get("bsns_year", ""):
                db.execute(
                    "INSERT INTO event VALUES(?,?,?,?,?)",
                    (
                        code,
                        f"{year}-12-31",
                        "audit",
                        f"{row.get('adtor', '')} / {row.get('adt_opinion', '')}",
                        "",
                    ),
                )
                break
    since = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    data = dart("elestock.json", f"kr/{code}/insider.json", corp_code=corp)
    net, count = 0.0, 0
    for row in data.get("list", []):
        date = row.get("rcept_dt", "")
        change = financials.number(row.get("sp_stock_lmp_irds_cnt"))
        if date >= since and change:
            net += change
            count += 1
    if count:
        db.execute(
            "INSERT INTO event VALUES(?,?,?,?,?)",
            (
                code,
                dt.date.today().isoformat(),
                "insider",
                f"최근 1년 임원·주요주주 보고 {count}건, 보유 주식 순증감 {net:+,.0f}주 (장내 매매 외 사유 포함)",
                "",
            ),
        )


def collect_us_events(db, hub, code, max_age):
    cik = financials.us_cik(hub, code)
    recent = financials.sec_json(
        hub,
        f"https://data.sec.gov/submissions/CIK{cik}.json",
        f"us/{code}/submissions.json",
        max_age,
    )["filings"]["recent"]
    start = f"{dt.date.today().year - 3}-01-01"
    for form, date, items, accession in zip(
        recent["form"],
        recent["filingDate"],
        recent["items"],
        recent["accessionNumber"],
        strict=True,
    ):
        if date < start:
            continue
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"
        found = us_kind(form, items)
        if found:
            db.execute("INSERT INTO event VALUES(?,?,?,?,?)", (code, date, found[0], found[1], url))


def report_stale(db, code, label, result):
    if result.stale:
        db.execute("INSERT INTO problem VALUES(?,?)", (code, f"{label} 갱신 실패, 이전 자료 사용"))


def collect_financials(db, hub, code, market, max_age):
    result = hub.financials(market, code, max_age=max_age)
    db.executemany(
        "INSERT OR REPLACE INTO financial VALUES(?,?,?,?,?,?)",
        [
            (code, r["period_type"], r["period_end"], r["metric"], r["value"], r["basis"])
            for r in result.rows
        ],
    )
    if result.note == "pretax_proxy":
        db.execute(
            "INSERT INTO event VALUES(?,?,?,?,?)",
            (
                code,
                dt.date.today().isoformat(),
                "proxy",
                "영업이익 항목이 없어 세전이익으로 대신함",
                "",
            ),
        )
    report_stale(db, code, "재무", result)


def reparse(db, hub, universe, only=None):
    """Replace each company's statement values with what the hub reads from the filings it already has."""
    count = 0
    for market in ("KR", "US"):
        for code, name, *_ in universe[market]:
            if only and code not in only:
                continue
            if not db.execute("SELECT 1 FROM financial WHERE code=?", (code,)).fetchone():
                continue
            try:
                rows = hub.reparse_financials(market, code).rows
            except Exception as error:  # the old values stay
                print(f"{code} {name}: {error if isinstance(error, RuntimeError) else type(error).__name__}", file=sys.stderr)
                continue
            db.execute("DELETE FROM financial WHERE code=?", (code,))
            db.executemany(
                "INSERT OR REPLACE INTO financial VALUES(?,?,?,?,?,?)",
                [(code, r["period_type"], r["period_end"], r["metric"], r["value"], r["basis"]) for r in rows],
            )
            db.commit()
            count += 1
    return count


DIVIDEND_AGE = dt.timedelta(days=3)
INVESTOR_DAYS = 120
GIVE_UP_AFTER = 20  # this many dividend downloads failing in a row: yahoo is refusing, ask again next run


UNSUPPORTED = "지원 안 함"


def unsupported_reason(text):
    """The hub says why in English; the page shows it in Korean."""
    if "other than USD" in text:
        return "USD 가 아닌 통화로 보고 (환율 변환 미지원)"
    if "ifrs-full" in text:
        return "IFRS 항목 이름 미지원 (us-gaap 만 읽음)"
    return text.split("unsupported:")[-1].strip()


def collect_extra(db, hub, universe, only=None):
    """Dividend history (downloaded by the hub), foreign investor flows and the sector (both already in the hub)."""
    columns = [row[1] for row in db.execute("PRAGMA table_info(investor)")]
    if columns and "usual" not in columns:  # the table is rebuilt from the hub below
        db.execute("DROP TABLE investor")
    db.executescript(dividend.TABLES + flow.TABLES)
    since = (dt.date.today() - dt.timedelta(days=INVESTOR_DAYS)).isoformat()
    baseline = (dt.date.today() - dt.timedelta(days=INVESTOR_DAYS + 60)).isoformat()  # trading value before the first flow
    failures = 0
    for market in ("KR", "US"):
        for code, *_ in universe[market]:
            if only and code not in only:
                continue
            if failures < GIVE_UP_AFTER:
                try:
                    result = hub.dividends(market, code, max_age=DIVIDEND_AGE)
                    db.execute("DELETE FROM dividend WHERE code=?", (code,))
                    db.executemany("INSERT INTO dividend VALUES(?,?,?)", [(code, r["date"], r["amount"]) for r in result.rows if "amount" in r])
                    db.execute("INSERT OR REPLACE INTO dividend_status VALUES(?,?,?,?)",
                               (code, int(not result.stale), result.fetched_at, "갱신 실패, 이전 자료" if result.stale else ""))
                    failures = failures + 1 if result.stale else 0
                except Exception as error:  # what was read before stays
                    failures += 1
                    db.execute("INSERT OR REPLACE INTO dividend_status VALUES(?,0,NULL,?)", (code, type(error).__name__))
                    print(f"{code} 배당 이력 수집 실패: {type(error).__name__}", file=sys.stderr)
            if market == "KR":
                flows = hub.get("stock_index", f"investor:KR:{code}", start=since)
                ownership = hub.get("stock_index", f"foreign_ownership:KR:{code}", start=since)
                bars = hub.get("yahoo", f"KR:{code}", start=baseline)
                if flows and max(flows) not in bars:  # the trading value of the latest day is needed too
                    try:
                        hub.price("KR", code)
                        bars = hub.get("yahoo", f"KR:{code}", start=baseline)
                    except Exception as error:  # the strength of that streak stays unknown
                        print(f"{code} 거래대금용 주가 수집 실패: {type(error).__name__}", file=sys.stderr)
                db.execute("DELETE FROM investor WHERE code=?", (code,))
                traded = {d: v["close"] * v["volume"] for d, v in bars.items() if v.get("close") and v.get("volume")}
                usual = flow.usual_trading(traded)
                db.executemany("INSERT INTO investor VALUES(?,?,?,?,?,?,?)", [
                    (code, d, v.get("foreign"), v.get("institution"), ownership.get(d, {}).get("foreign_ratio"),
                     traded.get(d), usual.get(d)) for d, v in flows.items()])
            else:
                found = hub.con.execute("SELECT sector FROM security WHERE market='US' AND code=? AND sector<>'' LIMIT 1", (code,)).fetchone()
                if found:
                    db.execute("INSERT OR REPLACE INTO sector VALUES(?,?)", (code, found[0]))
            db.commit()
    if failures >= GIVE_UP_AFTER:
        print("배당 이력 수집을 중단함: 연속 실패 (다음 실행에서 다시)", file=sys.stderr)


def collect_price(db, hub, code, market, max_age):
    result = hub.price(market, code, max_age=max_age)
    # price: dividend-adjusted, for trend metrics; close_raw: the traded close (split-adjusted only), for display
    for table, field in (("price", "adj_close"), ("close_raw", "close")):
        db.executemany(
            f"INSERT OR REPLACE INTO {table} VALUES(?,?,?)",
            [(code, r["date"], r[field]) for r in result.rows if r.get(field) is not None],
        )
    cap = next((r["market_cap"] for r in reversed(result.rows) if r.get("market_cap")), None)
    db.execute("INSERT OR REPLACE INTO quote VALUES(?,?,?)", (code, cap, result.unit))
    report_stale(db, code, "주가", result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", action="store_true", help="download again even if the hub copy is recent"
    )
    parser.add_argument("--only", nargs="*", help="collect these codes only")
    parser.add_argument(
        "--price-only", action="store_true", help="update prices and market caps only"
    )
    parser.add_argument(
        "--changed-only",
        action="store_true",
        help="process only when a company has a new report; then update everyone's price",
    )
    parser.add_argument(
        "--reparse",
        action="store_true",
        help="read the stored filings again after market-data-hub takes more items from them (no download)",
    )
    args = parser.parse_args()
    universe = json.loads(UNIVERSE.read_text(encoding="utf-8"))
    if args.reparse:
        db = sqlite3.connect(DB)
        count = reparse(db, Hub(PROJECT), universe, args.only)
        print(f"다시 해석한 회사 {count}곳")
        return 0
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB)
    db.executescript(SCHEMA)
    hub = Hub(PROJECT)
    zero = dt.timedelta(0)
    price_age, filing_age = (zero, zero) if args.refresh else (PRICE_AGE, FILING_AGE)
    collect_extra(db, hub, universe, args.only)
    changed = None
    if args.changed_only:
        changed = changed_reports(db, hub, universe, dt.date.today(), args.only)
        if not changed:
            print(f"{dt.date.today()} 새 보고서 없음")
            return 0
        print(f"{dt.date.today()} 새 보고서: {', '.join(changed)}")
    if not args.only:  # companies that left the universe leave the page
        wanted = {row[0] for market in ("KR", "US") for row in universe[market]}
        for (code,) in db.execute("SELECT code FROM company").fetchall():
            if code not in wanted:
                for table in (
                    "company",
                    "financial",
                    "price",
                    "close_raw",
                    "quote",
                    "event",
                    "problem",
                    "report_seen",
                    "dividend",
                    "dividend_status",
                    "investor",
                    "sector",
                ):
                    db.execute(f"DELETE FROM {table} WHERE code=?", (code,))
        db.commit()
    postponed = []  # Korean companies left for the next run because of DART's daily limit
    for market in ("KR", "US"):
        for code, name, cyclical, *_ in universe[market]:
            if args.only and code not in args.only:
                continue
            # with --changed-only a company without a new report gets today's price and nothing else, so the page stays consistent
            price_only = args.price_only or (changed is not None and code not in changed)
            age = zero if changed is not None and not price_only else filing_age
            if (
                market == "KR"
                and not price_only
                and financials.dart_remaining(hub) < DART_PER_COMPANY
            ):
                postponed.append(code)
                if not db.execute("SELECT 1 FROM company WHERE code=?", (code,)).fetchone():
                    continue  # nothing stored yet: it appears once it has been read
                price_only = True
            tables = (
                ("price", "close_raw", "quote")
                if price_only
                else ("financial", "price", "close_raw", "quote", "event", "problem")
            )
            for table in tables:
                db.execute(f"DELETE FROM {table} WHERE code=?", (code,))
            db.execute(
                "INSERT OR REPLACE INTO company VALUES(?,?,?,?,?)",
                (code, market, name, cyclical, dt.date.today().isoformat()),
            )
            events = collect_kr_events if market == "KR" else collect_us_events
            steps = (
                []
                if price_only
                else [
                    ("재무", lambda c=code, m=market, a=age: collect_financials(db, hub, c, m, a)),
                    ("공시", lambda c=code, e=events, a=age: e(db, hub, c, a)),
                ]
            )
            steps.append(("주가", lambda c=code, m=market: collect_price(db, hub, c, m, price_age)))
            if price_only:
                db.execute("DELETE FROM problem WHERE code=? AND message LIKE '주가%'", (code,))
            for label, step in steps:
                try:
                    step()
                except (
                    Exception
                ) as error:  # one company must not stop the run; the problem is shown on the web
                    message = f"{label} 수집 실패: {error if isinstance(error, RuntimeError) else type(error).__name__}"
                    if "unsupported:" in str(error):  # a known limit, not worth retrying every day
                        message = f"{label} {UNSUPPORTED}: {unsupported_reason(str(error))}"
                    db.execute("INSERT INTO problem VALUES(?,?)", (code, message))
                    print(f"{code} {message}", file=sys.stderr)
            if market == "KR" and not price_only and not financials.dart_remaining(hub):
                db.rollback()  # ran out in the middle (DART status 020, or another project): keep what was there before
                postponed.append(code)
                continue
            # a report is done only when it was read without any problem; otherwise the next run tries again
            if changed and code in changed and code not in postponed:
                if db.execute("SELECT 1 FROM problem WHERE code=? AND message NOT LIKE ?", (code, f"%{UNSUPPORTED}%")).fetchone():
                    failed(db, code, changed[code])
                else:
                    remember(db, code, changed[code])
            db.commit()
            count = db.execute("SELECT COUNT(*) FROM financial WHERE code=?", (code,)).fetchone()[0]
            print(f"{market} {code} {name}: {count} values", flush=True)
    if postponed:
        more = " ..." if len(postponed) > 10 else ""
        print(
            f"DART 하루 한도 때문에 {len(postponed)}개 회사는 다음 실행에서 처리: {', '.join(postponed[:10])}{more}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
