#!/usr/bin/env python3
"""Write universe.json: KOSPI200, KOSDAQ market-cap top 50, S&P500, NASDAQ100 without financial companies.

Run when index members change (about twice a year):
  uv run --no-project --with pandas --with lxml --with requests python make_universe.py
Sources: KOSPI200 from the list stock_index last read from KRX (this script never asks KRX), KOSDAQ and Korean
industries from Naver, S&P500 and NASDAQ100 industries from Wikipedia, NASDAQ100 members from nasdaq.com.
"""

import io
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
KOSPI200_CACHE = Path.home() / "code" / "me" / "stock_index" / "data" / "krx_cache" / "kospi200.json"
GROUPS = ("KOSPI200", "KOSDAQ50", "S&P500", "NASDAQ100")
EXTRA = "관심"  # picked by hand before, member of none of the indexes
KR_FINANCE = ("은행", "증권", "생명보험", "손해보험", "카드", "기타금융", "창업투자")
KR_CYCLICAL = (
    "화학",
    "철강",
    "비철",
    "조선",
    "반도체",
    "디스플레이",
    "자동차",
    "석유",
    "가스",
    "건설",
    "기계",
    "해운",
    "항공",
    "운송",
    "에너지",
    "전기장비",
    "전자장비",
    "광물",
)
US_CYCLICAL_SECTORS = ("Energy", "Materials", "Industrials", "Basic Materials")
US_CYCLICAL_WORDS = ("Semiconductor", "Automobile", "Auto Parts", "Auto Manufactur")


def build(old, kr, industry, us):
    """-> (universe, {group: number of financial companies left out}).

    kr: {group: {code: name}}, industry: {code: Korean industry name}, us: {group: {symbol: (name, sector, sub-industry)}}.
    """
    before = {row[0]: row for market in ("KR", "US") for row in old[market]}
    excluded = {group: 0 for group in GROUPS}
    out = {"KR": {}, "US": {}}

    def add(market, code, name, cyclical, group):
        row = out[market].get(code)
        if row:
            row[3].append(group)
            row[2] = max(row[2], int(cyclical))
        else:
            flag = before[code][2] if code in before else int(cyclical)
            out[market][code] = [code, name, flag, [group]]

    for group, members in kr.items():
        for code, name in members.items():
            kind = industry.get(code, "")
            if kind in KR_FINANCE:
                excluded[group] += 1
                continue
            add("KR", code, name, any(word in kind for word in KR_CYCLICAL), group)
    financial = {
        s
        for members in us.values()
        for s, (_, sector, _) in members.items()
        if sector.startswith("Financ")
    }
    for group, members in us.items():
        for symbol, (name, sector, sub) in members.items():
            if symbol in financial:
                excluded[group] += 1
                continue
            cyclical = sector in US_CYCLICAL_SECTORS or any(
                word in sub for word in US_CYCLICAL_WORDS
            )
            add(
                "US", symbol.replace(".", "-"), name, cyclical, group
            )  # BF.B is BF-B at the SEC and Yahoo
    for market in ("KR", "US"):
        for code, name, cyclical, *rest in old[market]:
            if code not in out[market] and (not rest or EXTRA in rest[0]):
                out[market][code] = [code, name, cyclical, [EXTRA]]
    return {market: list(rows.values()) for market, rows in out.items()}, excluded


def download_lists():
    import pandas as pd
    import requests

    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0 (finance-universe)"

    def get(url):
        time.sleep(0.3)
        response = session.get(url, timeout=30)
        response.raise_for_status()
        return response

    naver = "https://m.stock.naver.com/api/stocks"
    kr = {"KOSPI200": json.loads(KOSPI200_CACHE.read_text(encoding="utf-8"))["tickers"]}
    top = get(f"{naver}/marketValue/KOSDAQ?page=1&pageSize=80").json()["stocks"]
    kr["KOSDAQ50"] = {
        s["itemCode"]: s["stockName"] for s in [s for s in top if s["stockEndType"] == "stock"][:50]
    }

    industry = {}
    for group in get(f"{naver}/industry?page=1&pageSize=100").json()["groups"]:
        for page in range(1, 10):
            stocks = (
                get(f"{naver}/industry/{group['no']}?page={page}&pageSize=100")
                .json()
                .get("stocks", [])
            )
            industry.update({s["itemCode"]: group["name"] for s in stocks})
            if len(stocks) < 100:
                break

    def tables(url):
        return pd.read_html(io.StringIO(get(url).text))

    wiki = "https://en.wikipedia.org/wiki/"
    sp = next(t for t in tables(wiki + "List_of_S%26P_500_companies") if "GICS Sector" in t.columns)
    us = {
        "S&P500": {
            r["Symbol"]: (r["Security"], r["GICS Sector"], r["GICS Sub-Industry"])
            for _, r in sp.iterrows()
        }
    }

    kinds = {}
    for table in tables(wiki + "List_of_NASDAQ-100_companies"):
        columns = {str(c).split("[")[0]: c for c in table.columns}
        symbol = columns.get("Ticker") or columns.get("Symbol")
        sector = next((c for k, c in columns.items() if k.endswith(("Industry", "Sector"))), None)
        sub = next((c for k, c in columns.items() if "Subsector" in k or "Sub-Industry" in k), None)
        if symbol and sector:
            kinds.update(
                {
                    r[symbol]: (str(r[sector]), str(r[sub]) if sub else "")
                    for _, r in table.iterrows()
                }
            )
    members = get("https://api.nasdaq.com/api/quote/list-type/nasdaq100").json()["data"]["data"][
        "rows"
    ]
    us["NASDAQ100"] = {}
    for member in members:
        symbol = member["symbol"]
        known = us["S&P500"].get(symbol)
        name = (
            known[0]
            if known
            else re.split(
                r",? Inc\.| N\.V\.| plc| Common| Ordinary| American| Class| New York",
                member["companyName"],
            )[0]
        )
        us["NASDAQ100"][symbol] = known or (name, *kinds.get(symbol, ("", "")))
    return kr, industry, us


def main():
    path = HERE / "universe.json"
    kr, industry, us = download_lists()
    sizes = {group: len(members) for group, members in {**kr, **us}.items()}
    expected = {"KOSPI200": 190, "KOSDAQ50": 50, "S&P500": 495, "NASDAQ100": 95}
    short = {g: n for g, n in sizes.items() if n < expected[g]}
    if short or len(industry) < 2000:
        print(
            f"목록이 모자라 universe.json 을 바꾸지 않음: {short or ''} 업종 {len(industry)}",
            file=sys.stderr,
        )
        return 1
    universe, excluded = build(json.loads(path.read_text(encoding="utf-8")), kr, industry, us)
    lines = [
        f'  "{market}": [\n'
        + ",\n".join(
            "    " + json.dumps(r, ensure_ascii=False, separators=(",", ":"))
            for r in universe[market]
        )
        + "\n  ]"
        for market in ("KR", "US")
    ]
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
    print("지수 구성:", sizes)
    print("제외한 금융업:", excluded)
    print("대상:", {market: len(rows) for market, rows in universe.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
