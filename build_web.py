#!/usr/bin/env python3
"""Render finstat.db into static pages under reports/finance_web (served as /finance/).

Run: python3 build_web.py          rewrite only the company pages whose data or code changed
     python3 build_web.py --all    render every page again
"""

import hashlib
import json
import sqlite3
import sys
import urllib.parse
from bisect import bisect_right
from datetime import date
from html import escape
from pathlib import Path

import balance
import direction
import dividend
import dividend_web
import flow
import notes
import quality
import review
import search
import signals
import tracking
from analyze import DB, LABELS, series, year_ago

UNSUPPORTED = "지원 안 함"  # same text as collect.py writes into the problem table
from dcf import ASSUMPTIONS, IMPLIED_LIMITS

REPO = Path(__file__).resolve().parent
OUT = REPO / "reports" / "finance_web"
ORDER = ["BUY", "WATCH", "SELL", "AVOID", "HOLD", "NODATA"]
UNIVERSE = Path(__file__).parent / "universe.json"
# one page per group: (name in universe.json, file)
GROUPS = [
    ("KOSPI200", "kospi200.html"),
    ("KOSDAQ50", "kosdaq50.html"),
    ("S&P500", "sp500.html"),
    ("NASDAQ100", "nasdaq100.html"),
    ("관심", "picked.html"),
]
TITLES = {
    "BUY": "살 만한 후보",
    "WATCH": "눈여겨볼 종목",
    "SELL": "매도 검토 (보유 중이라면 다시 따져볼 종목)",
    "AVOID": "볼 필요가 적은 종목 (재무 위험)",
}

STYLE = """body{font:15px/1.6 sans-serif;max-width:none;margin:1.5em 0;padding:0 2cm;color:#222}
table{border-collapse:collapse;display:block;overflow-x:auto;margin:.5em 0}td,th{border:1px solid #ccc;padding:.2em .6em;white-space:nowrap}
td.n{text-align:right}td.w{white-space:normal;min-width:18em}th{background:#f4f4f4;cursor:pointer}.menu{display:flex;flex-wrap:wrap;gap:.6em;align-items:stretch;border-bottom:1px solid #8886;padding-bottom:.8em}
.menu div{display:flex;flex-direction:column;gap:2px;min-width:10em;border:1px solid #8886;border-radius:6px;padding:.4em .5em}
.menu b{font-size:12px;color:#888;border-bottom:1px solid #8884;margin-bottom:2px}.menu a{text-decoration:none;padding:.05em .4em;border-radius:4px;white-space:nowrap}
.menu a:hover{background:#8883}.menu a.here{background:var(--s1);color:#fff;font-weight:bold}
.BUY{background:#e5f5e5}.WATCH{background:#fff6da}.SELL{background:#ffe9dc}.AVOID{background:#fbdede}.note{color:#666;font-size:13px}
input,select{font:inherit;padding:.2em}summary{cursor:pointer;font-size:19px;font-weight:bold;margin:.6em 0}
:root{--s1:#257de0;--s2:#f47230;--s3:#00b894;--ref:#777}
.scroll{max-height:75vh;overflow:auto}.scroll table{display:table;overflow:visible}.scroll th{position:sticky;top:0}nav{line-height:1.7}svg text{font-size:11px}svg text.quote{paint-order:stroke;stroke:#fff;stroke-width:3px}@media(prefers-color-scheme:dark){:root{--s1:#338ced;--s2:#e76624;--s3:#00a888;--ref:#aaa}body{background:#181818;color:#ddd}th{background:#2a2a2a}
.BUY{background:#17351b}.WATCH{background:#3a3213}.SELL{background:#44281a}.AVOID{background:#451b1b}svg text{fill:#ddd}svg text.quote{stroke:#181818}.note{color:#999}a{color:#8ab4f8}}"""

SCRIPT = """<script>
const norm=p=>p.replace(/\\/$/,'/index.html');
document.querySelectorAll('.menu a').forEach(a=>{if(a.getAttribute('href')!=='/'&&norm(a.pathname)===norm(location.pathname))a.classList.add('here')});
document.querySelectorAll('table.sort th').forEach((th,i)=>th.onclick=()=>{
 const t=th.closest('table'),rows=[...t.rows].slice(1),dir=th.dataset.d=th.dataset.d==='1'?'-1':'1';
 const v=r=>{const c=r.cells[th.cellIndex],n=parseFloat(c.dataset.v??c.textContent.replace(/,/g,''));return isNaN(n)?c.textContent:n};
 rows.sort((a,b)=>{const x=v(a),y=v(b);if(typeof x!==typeof y)return typeof x==='number'?-1:1;return (x>y?1:x<y?-1:0)*dir});
 rows.forEach(r=>t.tBodies[0].appendChild(r))});
const f=()=>{const q=document.getElementById('q');if(!q)return;const k=document.getElementById('k').value;let n=0;
 [...document.getElementById('all').rows].slice(1).forEach(r=>{r.hidden=!(r.textContent.toLowerCase().includes(q.value.toLowerCase())&&(!k||r.dataset.k===k));n+=!r.hidden});
 document.getElementById('n').textContent=n};
['q','k'].forEach(i=>document.getElementById(i)?.addEventListener('input',f));
</script>"""


# 탭 아이콘: 막대 그래프와 오르는 선. 파일 없이 화면에 넣어 /finance/ 아래 어느 깊이에서도 보인다
ICON = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='7' fill='#1f4e8c'/>"
    "<path d='M6 20h4v7H6zM14 17h4v10h-4zM22 13h4v14h-4z' fill='#9cc3f0'/>"
    "<path d='M5 15l8-6 5 3 8-7' fill='none' stroke='#fff' stroke-width='2.6' stroke-linecap='round' stroke-linejoin='round'/></svg>"
)
ICON_LINK = f"<link rel=icon type='image/svg+xml' href=\"data:image/svg+xml,{urllib.parse.quote(ICON)}\">"


def menu_groups():
    """[(heading, [(name, file)])]: every page is shown at once, grouped by what it is for."""
    dividend_pages = [(name, file) for file, name in dividend_web.MENU if file != "foreign.html"]
    return [
        ("전체", [("Birkin 홈", "/"), ("요약", "index.html"), (search.TITLE, search.FILE)]),
        ("지수별 재무분석", list(GROUPS)),
        ("배당", dividend_pages),
        ("수급·점검", [("외국인 매매", "foreign.html"), ("주석 재평가", "review.html"), ("검산", "checks.html")]),
        ("도움말", [("지표 읽는 법", "guide.html"), ("기능과 참조 저장소", "features.html")]),
    ]


def menu(depth=""):
    out = []
    for heading, links in menu_groups():
        items = "".join(f"<a href='{file if file.startswith('/') else depth + file}'>{escape(name)}</a>" for name, file in links)
        out.append(f"<div><b>{escape(heading)}</b>{items}</div>")
    return f"<nav class=menu>{''.join(out)}</nav>"


def page(title, body, depth=""):
    nav = menu(depth)
    return (
        f"<!doctype html><html lang=ko><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)}</title>{ICON_LINK}<style>{STYLE}</style>{nav}<h1>{escape(title)}</h1>{body}"
        "<p class=note>규칙에 따라 기계적으로 계산한 결과이며 투자 권유가 아닙니다. 매수·매도 전에 공시 원문을 확인하세요.</p>"
        + SCRIPT
    )


def table(head, rows, cls="", ident=""):
    return (
        f"<table class='{cls}' id='{ident}'><thead><tr>"
        + "".join(f"<th>{escape(h)}</th>" for h in head)
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )


def tr(cells, attrs=""):
    return f"<tr {attrs}>" + "".join(cells) + "</tr>"


def td(text, cls="", value=None):
    data = f" data-v='{value}'" if value is not None else ""
    return f"<td class='{cls}'{data}>{text}</td>"


def num(value, digits=1, suffix=""):
    return td("-", "n") if value is None else td(f"{value:,.{digits}f}{suffix}", "n", value)


def unit(market):
    return (1e8, "억원") if market == "KR" else (1e6, "백만달러")


def money(value, market):
    return td("-", "n") if value is None else td(f"{value / unit(market)[0]:,.0f}", "n", value)


def percent(a, b):
    return None if a is None or not b else a / b * 100


def change(now, before):
    return None if now is None or before is None or before <= 0 else (now / before - 1) * 100


def price_on(closes, day, max_gap=10):
    """Last (date, close) at or before day; None when the history has nothing within max_gap days."""
    index = bisect_right(closes, (day, float("inf"))) - 1
    if index < 0 or (date.fromisoformat(day) - date.fromisoformat(closes[index][0])).days > max_gap:
        return None
    return closes[index]


def price_text(value, market):
    return (
        td("-", "n")
        if value is None
        else td(f"{value:,.0f}" if market == "KR" else f"{value:,.2f}", "n", value)
    )


SERIES_COLORS = {
    "매출": "#9db9e8",
    "영업이익": "#2f6fdb",
    "순이익": "#38a169",
    "영업현금흐름": "#9f7aea",
}
PRICE_COLOR = "#e8590c"


def combo_chart(ends, series_by_name, prices, current, market):
    """Quarterly amounts as grouped bars (left axis) and the stock close as a line (right axis), sharing one zero line."""
    if not ends:
        return ""
    scale, unit_name = unit(market)
    values = [v for data in series_by_name.values() for e, v in data.items() if e in ends]
    quotes = [p for p in prices if p is not None] + ([current[1]] if current else [])
    if not values:
        return ""
    top, bottom = max(0, max(values)), min(0, min(values))
    span = top - bottom or 1
    plot, head, left, slot = 260, 20, 70, 90
    slots = len(ends) + (1 if current else 0)
    width = left * 2 + slot * slots
    zero = head + plot * top / span
    price_top = max(quotes) * 1.08 if quotes else 1

    def price_y(p):
        return zero - p / price_top * (zero - head)

    def amount_y(v):
        return zero - v / span * plot

    parts = []
    for i in range(5):
        v = bottom + span * i / 4
        parts.append(
            f"<line x1='{left}' x2='{width - left}' y1='{amount_y(v):.1f}' y2='{amount_y(v):.1f}' stroke='#888' stroke-opacity='.25'/>"
            f"<text x='{left - 6}' y='{amount_y(v) + 4:.1f}' text-anchor='end'>{v / scale:,.0f}</text>"
        )
        if quotes:
            p = price_top * i / 4
            label = f"{p:,.0f}" if market == "KR" or price_top >= 100 else f"{p:,.1f}"
            parts.append(
                f"<text x='{width - left + 6}' y='{price_y(p) + 4:.1f}' style='fill:{PRICE_COLOR}'>{label}</text>"
            )
    parts.append(
        f"<line x1='{left}' x2='{width - left}' y1='{zero:.1f}' y2='{zero:.1f}' stroke='#888'/>"
    )
    bar = (slot - 16) / len(series_by_name)
    for i, end in enumerate(ends):
        for j, (name, data) in enumerate(series_by_name.items()):
            v = data.get(end)
            if v is None:
                continue
            parts.append(
                f"<rect class='bar' x='{left + i * slot + 8 + j * bar:.1f}' y='{min(zero, amount_y(v)):.1f}' width='{bar - 1:.1f}' height='{abs(v) / span * plot:.1f}' fill='{SERIES_COLORS.get(name, '#999')}'>"
                f"<title>{end} {name}: {v / scale:,.0f} {unit_name}</title></rect>"
            )
        parts.append(
            f"<text x='{left + i * slot + slot / 2:.0f}' y='{head + plot + 18}' text-anchor='middle'>{end[2:7]}</text>"
        )
    points = [
        (i, end, p) for i, (end, p) in enumerate(zip(ends, prices, strict=True)) if p is not None
    ]
    if current:
        points.append((len(ends), f"현재 {current[0]}", current[1]))
        parts.append(
            f"<text x='{left + len(ends) * slot + slot / 2:.0f}' y='{head + plot + 18}' text-anchor='middle'>현재</text>"
        )
    if points:
        xy = [(left + i * slot + slot / 2, price_y(p), label, p) for i, label, p in points]
        parts.append(
            f"<polyline fill='none' stroke='{PRICE_COLOR}' stroke-width='2.5' points='{' '.join(f'{x:.1f},{y:.1f}' for x, y, _, _ in xy)}'/>"
        )
        for x, y, label, p in xy:
            text = f"{p:,.0f}" if market == "KR" else f"{p:,.2f}"
            parts.append(
                f"<circle cx='{x:.1f}' cy='{y:.1f}' r='4' fill='{PRICE_COLOR}'><title>{label} 종가: {text}</title></circle>"
                f"<text x='{x:.1f}' y='{y - 8:.1f}' text-anchor='middle' class='quote' style='fill:{PRICE_COLOR};font-weight:bold'>{text}</text>"
            )
    legend = "".join(
        f"<span style='color:{SERIES_COLORS.get(name, '#999')}'>■</span> {escape(name)}　"
        for name in series_by_name
    )
    legend += f"<span style='color:{PRICE_COLOR}'>●━</span> 주가(분기 말 종가)"
    money_label = f"왼쪽 축: 금액({unit_name})" + (
        f" · 오른쪽 축: 주가({'원' if market == 'KR' else '달러'})" if quotes else ""
    )
    return (
        f"<p>{legend}<br><span class=note>{money_label}. 두 축의 단위가 다르므로 선과 막대의 높이는 서로 비교하지 말고 방향만 보세요.</span></p>"
        f"<div style='overflow-x:auto'><svg viewBox='0 0 {width} {head + plot + 28}' width='{width}' style='max-width:100%;min-width:640px;height:auto'>{''.join(parts)}</svg></div>"
    )


def narrative(m, fy):
    """Plain-language reading of the numbers."""
    out = []
    years = sorted(fy["revenue"])[-3:]
    if len(years) >= 2:
        first, latest = years[0], years[-1]
        for key, label in (("revenue", "매출"), ("op_income", "영업이익")):
            a, b = fy[key].get(first), fy[key].get(latest)
            if a is None or b is None:
                continue
            if a <= 0 or b <= 0:
                word = (
                    "흑자로 돌아섰습니다"
                    if b > 0
                    else ("적자로 돌아섰습니다" if a > 0 else "계속 적자입니다")
                )
                out.append(f"{first[:4]}→{latest[:4]}년 {label}은 {word}.")
            else:
                out.append(f"{first[:4]}→{latest[:4]}년 {label}은 {change(b, a):+.0f}% 변했습니다.")
    if m["q_op_growth"] is not None:
        out.append(f"최근 분기 영업이익은 전년 같은 분기보다 {m['q_op_growth']:+.0f}%입니다.")
    if m["op_margin"] is not None:
        level = (
            "적자"
            if m["op_margin"] < 0
            else "낮은"
            if m["op_margin"] < 8
            else "보통"
            if m["op_margin"] < 20
            else "높은"
        )
        out.append(f"최근 4개 분기 영업이익률은 {m['op_margin']:.1f}%로 {level} 수준입니다.")
    if m["cash_conversion"] is not None:
        word = (
            "이익이 현금으로 잘 들어옵니다"
            if m["cash_conversion"] >= 0.8
            else "이익에 비해 현금이 덜 들어와 확인이 필요합니다"
        )
        out.append(f"영업현금흐름은 순이익의 {m['cash_conversion']:.1f}배로, {word}.")
    if m["debt_ratio"] is not None:
        word = (
            "낮아 여유가 있습니다"
            if m["debt_ratio"] <= 100
            else "관리 가능한 범위입니다"
            if m["debt_ratio"] <= 200
            else "높아 금리·불황에 약할 수 있습니다"
        )
        out.append(f"부채비율은 {m['debt_ratio']:.0f}%로 {word}.")
    if m["per"] is not None:
        out.append(
            f"현재 시가총액은 최근 4개 분기 순이익의 {m['per']:.1f}배(PER), 자본의 {m['pbr']:.1f}배(PBR)입니다."
            if m["pbr"]
            else f"PER은 {m['per']:.1f}배입니다."
        )
    if m["above_200d"] is not None:
        out.append(
            f"주가는 200일 평균 {'위' if m['above_200d'] else '아래'}이고, 1년 고점 대비 {m['from_high']:+.0f}%입니다."
        )
    return "<ul>" + "".join(f"<li>{escape(t)}</li>" for t in out) + "</ul>"


def dcf_section(m, market, price):
    """The DCF part of a company page. price: latest close or None."""
    d = m.get("dcf") or {"skip": "분석 결과에 DCF 가 없음"}
    title = "<h2>DCF (현금흐름할인) 분석</h2>"
    if "skip" in d:
        return title + f"<p>계산하지 않음: {escape(d['skip'])}.</p>"
    scale, name_of_unit = unit(market)
    per_share = ""
    if price:
        fair = price * (1 + d["upside"] / 100)
        text = f"{fair:,.0f}원" if market == "KR" else f"{fair:,.2f}달러"
        per_share = f" · 주당 환산 <b>{text}</b>"
    implied = (
        f"{IMPLIED_LIMITS[0]:.0f}~{IMPLIED_LIMITS[1]:.0f}% 범위 밖"
        if d["implied_growth"] is None
        else f"연 {d['implied_growth']:.1f}%"
    )
    body = (
        f"<p>추정 주주가치 <b>{d['value'] / scale:,.0f}</b> {name_of_unit} (시가총액 {m['market_cap'] / scale:,.0f}){per_share} · "
        f"현재 가격 대비 <b>{d['upside']:+.0f}%</b></p>"
        f"<p>지금 주가가 전제하는 성장률(역산 DCF): <b>{implied}</b> · 과거 3개년 매출 성장률: 연 {d['past_growth']:.1f}%</p>"
        f"<ul><li>기준 잉여현금흐름 {d['base_fcf'] / scale:,.0f} {name_of_unit}: 최근 3개 회계연도와 최근 4개 분기의 평균, 지배주주 몫 {d['owner_share'] * 100:.0f}%</li>"
        f"<li>성장률 {d['growth']:.1f}%로 5년, 이후 5년간 영구성장률 {d['terminal']:.1f}%까지 낮아짐</li>"
        f"<li>할인율(자기자본비용) {d['rate']:.1f}% · 가치 중 10년 이후 몫 {d['terminal_share']:.0f}%</li></ul>"
    )
    rows = [
        tr([td(f"할인율 {r:.1f}%")] + [num(v, 0, "%") for v in line])
        for r, line in zip(d["rates"], d["grid"], strict=True)
    ]
    body += "<p>가정을 바꿨을 때 현재 가격 대비</p>" + table(
        ["", *[f"영구성장 {t:.1f}%" for t in d["terminals"]]], rows
    )
    return (
        title
        + body
        + "<p class=note>가정은 시장별로 같게 고정한 값이며 회사별 위험을 반영하지 않습니다. 현금·차입금은 따로 더하거나 빼지 않습니다. "
        "리스료 상환(재무활동)은 빼지 못해 유통·항공·통신처럼 리스가 많은 회사는 높게 나올 수 있습니다. "
        "설비투자가 크게 늘었거나 선수금·금융 자회사로 현금흐름이 출렁이는 회사는 결과가 크게 어긋날 수 있습니다.</p>"
    )


def history_section(db, code, market):
    """When the verdict and sell signals changed, as recorded from the start of the record."""
    rows = []
    for at, initial, rules_changed, label, shown, price_date, close in tracking.history(db, code):
        note = "기록 시작 (그 전부터였을 수 있음)" if initial else "판정 규칙이 바뀐 때" if rules_changed else ""
        rows.append(
            tr([
                td(at[:10]),
                td(LABELS.get(label, "대상에서 빠짐")),
                td(escape(", ".join(json.loads(shown))) or "없음", "w"),
                td(price_date or "-"),
                price_text(close, market),
                td(note),
            ])
        )
    if not rows:
        return ""
    return "<h2>판정·신호 기록</h2>" + table(["기록일", "판정", "나타난 매도 신호", "주가 기준일", "주가", "비고"], rows) + (
        "<p class=note>판정이나 매도 신호가 바뀐 날만 남깁니다. 분석을 실행한 날 기준이므로 실제 변화보다 늦을 수 있습니다.</p>"
    )


def company_page(db, row):
    code, market, name = row["code"], row["market"], row["name"]
    m, reasons, warns = (
        json.loads(row["metrics"]),
        json.loads(row["reasons"]),
        json.loads(row["cautions"]),
    )
    keys = (
        "revenue",
        "op_income",
        "net_income",
        "assets",
        "liabilities",
        "equity",
        "equity_total",
        "ocf",
        "capex",
    )
    fy = {k: series(db, code, "FY", k) for k in keys}
    q = {k: series(db, code, "Q", k) for k in keys}
    scale, name_of_unit = unit(market)
    body = (
        f"<p class='{row['class']}'><b>{LABELS[row['class']]}</b> — {escape('; '.join(reasons))}</p>"
        + (f"<p><b>주의:</b> {escape('; '.join(warns))}</p>" if warns else "")
        + review.headline(m)
        + f"<h2>해석</h2>{narrative(m, fy)}"
    )
    converted = db.execute("SELECT source FROM financial WHERE code=? AND source LIKE '%→USD' LIMIT 1", (code,)).fetchone()
    if m.get("annual_basis") or converted:
        remarks = []
        if m.get("annual_basis"):
            remarks.append("분기 재무제표가 없어(20-F·40-F 제출 회사) 최근 회계연도 값으로 4분기 합을 대신했습니다. 최신 분기 실적은 반영되지 않습니다")
        if converted:
            remarks.append(f"재무제표는 {escape(converted['source'].split(', ')[-1].replace('→USD', ''))}로 보고하며, 기간 평균 환율(재무상태는 기말 환율)로 달러로 바꾼 값입니다")
        body = f"<p class=note><b>연간 기준·환산:</b> {'. '.join(remarks)}.</p>" + body

    closes = [
        (r["date"], r["close"])
        for r in db.execute("SELECT date, close FROM close_raw WHERE code=? ORDER BY date", (code,))
    ]
    current = closes[-1] if closes else None
    currency = "원" if market == "KR" else "달러"

    def close_at(day):
        found = price_on(closes, day)
        return found[1] if found else None

    if current:
        price = f"{current[1]:,.0f}" if market == "KR" else f"{current[1]:,.2f}"
        body = (
            f"<p style='font-size:20px'>현재가 <b>{price}</b> {currency} <span class=note>({current[0]} 기준. 수집 시점 값이며 장중이면 종가가 아닙니다)</span></p>"
            + body
        )

    years = sorted(fy["revenue"] or fy["assets"])[-3:]
    rows = []
    for key, label in (
        ("revenue", "매출"),
        ("op_income", "영업이익"),
        ("net_income", "순이익"),
        ("assets", "자산"),
        ("liabilities", "부채"),
        ("equity", "자본"),
        ("ocf", "영업현금흐름"),
        ("capex", "설비투자"),
    ):
        rows.append(tr([td(label)] + [money(fy[key].get(y), market) for y in years]))
    rows.append(
        tr(
            [td("영업이익률 %")]
            + [num(percent(fy["op_income"].get(y), fy["revenue"].get(y))) for y in years]
        )
    )
    rows.append(
        tr(
            [td("부채비율 %")]
            + [num(percent(fy["liabilities"].get(y), fy["equity"].get(y)), 0) for y in years]
        )
    )
    rows.append(
        tr(
            [td("잉여현금흐름")]
            + [
                money(
                    None
                    if y not in fy["ocf"] or y not in fy["capex"]
                    else fy["ocf"][y] - abs(fy["capex"][y]),
                    market,
                )
                for y in years
            ]
        )
    )
    rows = [row.replace("</tr>", td("", "n") + "</tr>") for row in rows]
    now_cell = price_text(current[1] if current else None, market)
    rows.insert(
        0,
        tr(
            [
                td(f"<b>주가({currency})</b>"),
                *[price_text(close_at(y), market) for y in years],
                now_cell,
            ]
        ),
    )
    body += f"<h2>최근 3개 회계연도 ({name_of_unit})</h2>" + table(
        ["항목", *[f"{y[:4]} ({y[5:]})" for y in years], "현재"], rows
    )

    ends = sorted(q["revenue"] or q["op_income"])[-9:]
    rows = []
    for end in ends:
        revenue, op = q["revenue"].get(end), q["op_income"].get(end)
        rows.append(
            tr(
                [
                    td(end),
                    price_text(close_at(end), market),
                    money(revenue, market),
                    num(change(revenue, year_ago(q["revenue"], end))),
                    money(op, market),
                    num(change(op, year_ago(q["op_income"], end))),
                    num(percent(op, revenue)),
                    money(q["net_income"].get(end), market),
                    money(q["ocf"].get(end), market),
                ]
            )
        )
    if current:
        rows.append(
            tr(
                [td(f"<b>현재 ({current[0]})</b>"), price_text(current[1], market)]
                + [td("", "n")] * 7
            )
        )
    body += f"<h2>분기 ({name_of_unit})</h2>" + table(
        [
            "분기 말",
            f"주가({currency})",
            "매출",
            "전년비 %",
            "영업이익",
            "전년비 %",
            "이익률 %",
            "순이익",
            "영업현금흐름",
        ],
        rows,
    )
    amounts = {
        "매출": q["revenue"],
        "영업이익": q["op_income"],
        "순이익": q["net_income"],
        "영업현금흐름": q["ocf"],
    }
    body += "<h2>분기 실적과 주가</h2>" + combo_chart(
        ends, amounts, [close_at(e) for e in ends], current, market
    )
    body += (
        "<p class=note>주가는 분기 말(휴장일이면 직전 거래일) 종가이며 주식 분할은 반영하고 배당은 반영하지 않은 값입니다. "
        "실적 발표는 분기 말보다 1~3개월 뒤이므로, 그 날의 주가에는 해당 실적이 아직 알려지기 전입니다.</p>"
    )

    body += signals.section(m, market, current[1] if current else None)
    body += history_section(db, code, market)
    body += direction.section(db, code, m, market)
    body += balance.section(m.get("balance"), market)
    body += dcf_section(m, market, current[1] if current else None)
    body += dividend_web.company_section(m, market) + dividend_web.foreign_section(m)
    body += review.section(db, code, m, market)
    body += notes.section(db, code)
    body += quality.section(m, bool(row["cyclical"]))

    events = db.execute(
        "SELECT date, kind, title, url FROM event WHERE code=? ORDER BY date DESC LIMIT 60", (code,)
    ).fetchall()
    names = {
        "audit": "감사의견",
        "correction": "정정",
        "dilution": "증자·채권",
        "warning": "경고",
        "auditor_change": "감사인 변경",
        "insider": "내부자 보고",
        "proxy": "대체 항목",
    }
    rows = [
        tr(
            [
                td(e["date"]),
                td(names.get(e["kind"], e["kind"])),
                td(
                    f"<a href='{escape(e['url'])}'>{escape(e['title'])}</a>"
                    if e["url"].startswith("https://")
                    else escape(e["title"]),
                    "w",
                ),
            ]
        )
        for e in events
    ]
    body += "<h2>공시 점검</h2>" + (
        table(["날짜", "종류", "내용"], rows)
        if rows
        else "<p>최근 3년 내 해당 공시가 없습니다.</p>"
    )
    sources = sorted(
        {s for (s,) in db.execute("SELECT DISTINCT source FROM financial WHERE code=?", (code,))}
    )
    body += f"<p class=note>재무: {escape(', '.join(sources))} · 주가·시가총액: Yahoo Finance(yfinance, 비공식) · 이 화면을 만든 자료의 수집일 {escape(row['collected_at'])}</p>"
    return page(f"{name} ({code})", body, depth="../")


def market_state():
    out = []
    for pattern, label in (
        ("market_breadth_2*.json", "Market Breadth"),
        ("uptrend_analysis_*.json", "Uptrend"),
    ):
        files = sorted((REPO / "reports").glob(pattern))
        if not files:
            continue
        composite = json.loads(files[-1].read_text(encoding="utf-8")).get("composite", {})
        out.append(
            f"<li>{label}: <b>{composite.get('composite_score', '-')}</b>/100 — {escape(str(composite.get('zone', '-')))} <span class=note>({files[-1].stem[-17:-7]})</span></li>"
        )
    return (
        "<h2>미국 시장 상황 (100이 가장 건강)</h2><ul>"
        + "".join(out)
        + "</ul><p class=note>점수가 낮으면 후보가 있어도 한 번에 사지 않는 것이 이 저장소 도구의 권장입니다. 한국 시장은 반영하지 않았습니다.</p>"
        if out
        else ""
    )


def company_link(r):
    return f"<a href='c/{escape(r['code'])}.html'>{escape(r['name'])}</a>"


def sections(rows):
    """BUY is shown; the other lists are folded so the page stays short."""
    body = ""
    for key, title in TITLES.items():
        chosen = [r for r in rows if r["class"] == key]
        items = [
            tr(
                [
                    td(company_link(r)),
                    td(escape("; ".join(json.loads(r["reasons"]))), "w"),
                    td(escape("; ".join(json.loads(r["cautions"]))) or "-", "w"),
                ],
                f"class='{key}'",
            )
            for r in chosen
        ]
        inside = (
            f"<div class=scroll>{table(['종목', '근거', '반대 근거·주의'], items)}</div>"
            if items
            else "<p>해당 없음</p>"
        )
        body += f"<details{' open' if key == 'BUY' else ''}><summary>{title} ({len(chosen)})</summary>{inside}</details>"
    return body


def comparison(rows):
    options = "".join(f"<option value='{k}'>{LABELS[k]}</option>" for k in ORDER)
    items = []
    for r in sorted(rows, key=lambda r: ORDER.index(r["class"])):
        m = json.loads(r["metrics"])
        items.append(
            tr(
                [
                    td(company_link(r)),
                    td(escape(r["code"])),
                    td(LABELS[r["class"]], r["class"], ORDER.index(r["class"])),
                    *[
                        num(m[k])
                        for k in ("rev_growth", "op_growth", "q_op_growth", "op_margin", "roe")
                    ],
                    num(m["debt_ratio"], 0),
                    num(m["cash_conversion"], 2),
                    num(m["per"]),
                    num(m["pbr"], 2),
                    num(m["fcf_yield"]),
                    num(m.get("dcf", {}).get("upside"), 0),
                    num(m.get("dcf", {}).get("implied_growth")),
                    num(m.get("rs_rank"), 0),
                    num(sum(ok for _, ok in m["trend"]) if m.get("trend") else None, 0),
                    num(m.get("normalized_per")),
                    num(m["from_high"], 0),
                    num(m["return_6m"], 0),
                    td(m["latest_quarter"] or "-"),
                ],
                f"data-k='{r['class']}'",
            )
        )
    head = [
        "종목",
        "코드",
        "판정",
        "매출성장%",
        "영업이익성장%",
        "최근분기%",
        "영업이익률%",
        "ROE%",
        "부채비율%",
        "현금/순익",
        "PER",
        "PBR",
        "FCF수익률%",
        "DCF 괴리%",
        "내재성장률%",
        "상대강도",
        "추세조건(7)",
        "정상화PER",
        "고점대비%",
        "6개월%",
        "최근 분기",
    ]
    return (
        "<h2>전체 비교</h2><p><input id=q placeholder='종목 이름·코드 검색'> "
        f"<select id=k><option value=''>전체 판정</option>{options}</select> <span id=n>{len(rows)}</span>개 <span class=note>제목을 누르면 정렬</span></p>"
        f"<div class=scroll>{table(head, items, 'sort', 'all')}</div>"
    )


def group_pages(rows, groups):
    """{file name: html} for every group that has companies."""
    out = {}
    for name, filename in GROUPS:
        chosen = [r for r in rows if name in groups.get(r["code"], [])]
        if chosen:
            body = (
                f"<p>{len(chosen)}개 (금융업 제외). 생성일 {date.today()}</p>"
                + sections(chosen)
                + comparison(chosen)
            )
            out[filename] = page(f"{name} 재무 분석", body)
    return out


def index_page(db, rows, groups):
    """Counts per group with a link to each; the companies are on the group pages."""
    body = (
        f"<p>대상: 한국 {sum(r['market'] == 'KR' for r in rows)}개, 미국 {sum(r['market'] == 'US' for r in rows)}개 (금융업 제외). "
        f"KOSDAQ50 은 코스닥 시가총액 상위 50개입니다. 생성일 {date.today()}</p>"
    )
    items = []
    for name, filename in GROUPS:
        chosen = [r for r in rows if name in groups.get(r["code"], [])]
        if chosen:
            counts = [num(sum(r["class"] == key for r in chosen), 0) for key in ORDER]
            items.append(
                tr([td(f"<a href='{filename}'>{escape(name)}</a>"), num(len(chosen), 0), *counts])
            )
    body += (
        "<h2>지수별 보기</h2>"
        + table(["지수", "회사 수", *[LABELS[k] for k in ORDER]], items)
        + "<p class=note>한 회사가 두 지수에 함께 있을 수 있습니다.</p>"
    )
    body += market_state()
    problems = db.execute("SELECT code, message FROM problem").fetchall()
    skipped = [p for p in problems if UNSUPPORTED in p["message"]]
    problems = [p for p in problems if UNSUPPORTED not in p["message"]]
    if problems:
        body += (
            f"<details><summary>수집 문제 ({len(problems)})</summary><ul>"
            + "".join(f"<li>{escape(p['code'])}: {escape(p['message'])}</li>" for p in problems)
            + "</ul></details>"
        )
    if skipped:
        body += (
            f"<details><summary>재무를 받지 못하는 회사 ({len(skipped)}) — 지원하지 않는 형식이라 분석에서 빠집니다</summary><ul>"
            + "".join(f"<li>{escape(p['code'])}: {escape(p['message'])}</li>" for p in skipped)
            + "</ul></details>"
        )
    return page("기업 재무 분석", body)


def load_groups():
    universe = json.loads(UNIVERSE.read_text(encoding="utf-8"))
    return {
        row[0]: row[3] if len(row) > 3 else ["관심"]
        for market in ("KR", "US")
        for row in universe[market]
    }


GUIDE = [
    (
        "매출 성장률",
        "최근 4개 분기 매출 ÷ 그 전 4개 분기",
        "회사가 커지고 있는가",
        "5% 이상이면 성장으로 봄. 인수합병·환율로도 늘 수 있음",
    ),
    (
        "영업이익 성장률",
        "최근 4개 분기와 최근 분기를 전년과 비교",
        "본업의 이익 방향",
        "20% 넘게 줄면 경고. 전년이 적자면 계산하지 않음",
    ),
    (
        "영업이익률",
        "영업이익 ÷ 매출",
        "가격 결정력과 비용 구조",
        "8% 이상을 기본선으로 봄. 업종마다 정상 수준이 다름",
    ),
    (
        "ROE",
        "지배주주 순이익 ÷ 지배주주 자본",
        "주주 돈으로 얼마를 버는가",
        "12% 이상 양호. 빚이 많거나 자사주를 많이 사면 부풀려짐",
    ),
    (
        "부채비율",
        "부채 ÷ 자본",
        "재무 안전성",
        "200% 이하 기본선. 조선·항공은 선수금 때문에 높을 수 있음",
    ),
    ("유동비율", "유동자산 ÷ 유동부채", "1년 안의 지급 능력", "100% 미만이면 주의"),
    (
        "현금/순이익 (이익의 질)",
        "영업현금흐름 ÷ 순이익",
        "장부 이익이 실제 현금인가",
        "0.8 미만이면 매출채권·재고·평가이익을 확인",
    ),
    (
        "잉여현금흐름(FCF)",
        "영업현금흐름 − 설비투자",
        "배당·상환에 쓸 수 있는 현금",
        "투자 확대기에는 마이너스일 수 있음",
    ),
    (
        "FCF 수익률",
        "FCF ÷ 시가총액",
        "지금 가격 대비 현금 창출",
        "높을수록 싸지만 일시적 투자 축소 여부 확인",
    ),
    (
        "DCF 괴리",
        "DCF 추정 주주가치 ÷ 시가총액 − 1",
        "미래 잉여현금흐름의 현재 가치와 지금 가격의 차이",
        f"플러스면 추정 가치가 가격보다 높음. 할인율·영구성장률은 한국 {ASSUMPTIONS['KR'][0]:.0f}%·{ASSUMPTIONS['KR'][1]}%, 미국 {ASSUMPTIONS['US'][0]:.0f}%·{ASSUMPTIONS['US'][1]}%로 고정. 가정에 매우 민감하며 판정에는 쓰지 않음",
    ),
    (
        "내재성장률 (역산 DCF)",
        "DCF 가치가 시가총액과 같아지는 초기 성장률",
        "지금 주가가 기대하는 성장",
        "과거 성장률보다 훨씬 높으면 기대가 크게 반영된 가격",
    ),
    (
        "PER",
        "시가총액 ÷ 최근 4개 분기 순이익",
        "이익 대비 가격",
        "20배 이하를 부담 낮음으로 봄. 경기민감주는 이익 정점에서 PER이 가장 낮아 보임",
    ),
    (
        "PBR",
        "시가총액 ÷ 지배주주 자본",
        "순자산 대비 가격",
        "1배 미만은 싸거나, 수익성이 낮다는 뜻",
    ),
    (
        "매출채권·재고 격차",
        "항목 증가율 − 분기 매출 증가율",
        "밀어내기·재고 누적 징후",
        "20%p 넘으면 주의",
    ),
    (
        "200일 평균, 고점 대비",
        "현재가와 200거래일 평균",
        "시장이 보내는 추세 신호",
        "재무가 좋아도 하락 추세면 기다림",
    ),
]

RULES = [
    (
        "제외(위험)",
        "감사의견 비적정·재무제표 신뢰 불가 / 자본 0 이하이면서 손실·현금 유출 / 3년 중 2년 이상 순손실 + 영업현금흐름 마이너스 / 부채비율 300% 초과 + 영업적자",
    ),
    (
        "매도 검토",
        "영업이익 20% 넘게 감소 + 주가 200일 평균 아래 / 영업적자 + 하락 추세 / PER 60배 초과 + 매출 성장 5% 미만",
    ),
    (
        "살 만한 후보",
        "ROE≥12%, 영업이익률≥8%, 현금/순익≥0.8, 부채비율≤200%, 매출 성장≥5%와 최근 분기 영업이익 증가, PER≤20(이익 성장 25% 이상이면 ≤30), 200일 평균 위",
    ),
    (
        "눈여겨볼 종목",
        "수익성은 좋지만 가격·부채·추세 중 하나가 부족 / 경기민감 이익 정점 가능성 / 현금 전환이 약함 / 이익이 빠르게 회복 중",
    ),
    ("중립", "위 조건에 해당하지 않음"),
]

FEATURES = [
    ("주석 점검 (LLM, 일부 회사)", "-", "사업보고서·10-K 의 감사보고서와 주석을 읽고, 원문에서 확인된 인용만 표시"),
    ("순차입금·현금흐름 유형·ROIC", "-", "저장된 공시의 차입금·현금·투자·재무 현금흐름으로 계산"),
    ("추세와 방향 (그래프)", "논문 (docs/trend_analysis.md)", "수익성 8개 분기 추세, 이익 서프라이즈, 12-1개월 수익률, 이동평균·회귀선"),
    ("매도 신호 점검", "-", "점검·경계·매도 검토 3단계의 고정 규칙과 가격 기준선"),
    (
        "DCF와 역산 DCF",
        "dexter-with-korea, ai-equity-research-agent",
        "영업현금흐름 − 설비투자를 자기자본비용으로 할인. 민감도 표와 내재성장률",
    ),
    (
        "3개년 연간·분기 재무 수집",
        "dart-fss, OpenDartReader, edgartools",
        "DART 전체 재무제표 API, SEC companyfacts를 직접 호출",
    ),
    (
        "4분기 역산, 누적/3개월 구분",
        "ai-equity-research-agent, edgartools",
        "4분기 = 연간 − 3분기 누적. 52/53주 회계연도의 16주 분기 처리",
    ),
    ("최근 4개 분기 합(TTM)", "edgartools", "성장률·PER 계산의 기준"),
    (
        "숫자 검산",
        "custom-stock-analyst, ai-equity-research-agent",
        "분기 합 = 연간, 자산 = 부채 + 자본",
    ),
    (
        "공시 이상 징후",
        "korean-dart-mcp (disclosure_anomaly)",
        "정정, 감사의견, 증자·주식연계채권, 경고 공시. 미국은 10-K/A, NT, 8-K 4.01·4.02",
    ),
    (
        "내부자 보고 요약",
        "korean-dart-mcp (insider_signal)",
        "한국만. 보고 건수와 순증감 (장내 매매 외 사유 포함)",
    ),
    (
        "퀄리티 점검(ROE·부채·성장)",
        "korean-dart-mcp (buffett_quality_snapshot)",
        "판정 규칙의 수익성·안전성 조건",
    ),
    ("이익의 질", "dexter-with-korea (kr-earnings-quality)", "현금/순이익, 매출채권·재고 격차"),
    ("전 종목 비교·거르기 표", "dartlab (scan)", "요약 화면의 정렬·검색"),
    ("배당 안전성·배당주 선별·매수 시점", "claude-trading-skills (kanchi-dividend-sop, value·pullback screener)", "기준을 참조해 hub 의 배당 이력과 공시로 계산"),
    ("배당 감시 (정상·주의·재검토)", "claude-trading-skills (kanchi-dividend-review-monitor)", "삭감, 지급 여력, 빚, 경고 공시, 구조적 약화"),
    ("외국인 연속 매매", "hs (foreign_investor_tracker)", "순매수·순매도가 3거래일 이상 이어지는 종목, 거래량·기관·추세·기업 상태를 더한 검토 목록"),
    ("종목 검색", "-", "선택 상자로 재무·가격·배당·수급 조건을 함께 거름"),
]

NOT_DONE = [
    "대화형 공시 조회 MCP (korean-dart-mcp, edgartools)",
    "지주사 SOTP·물적분할 점검 (dexter-with-korea, ai-equity-research-agent)",
    "공시 원문(사업보고서 본문) 분석, 미국 내부자 거래(Form 4)",
    "업종 안에서의 상대 비교, 금융업(은행·보험·증권)",
    "애널리스트 형식 장문 리포트 (FinRobot)",
]


GUIDE.extend(quality.GUIDE)
GUIDE.extend(balance.GUIDE)
GUIDE.extend(direction.GUIDE)
GUIDE.extend(signals.GUIDE)
GUIDE.extend(dividend_web.GUIDE)


# a change in any of these renders every company page again
CODE_FILES = ("build_web.py", "analyze.py", "dcf.py", "quality.py", "balance.py", "direction.py", "signals.py", "tracking.py", "notes.py", "review.py",
              "dividend.py", "dividend_web.py", "dividend_rules.json", "flow.py", "flow_rules.json")
# what company_page reads besides the company and analysis row
PAGE_QUERIES = (
    "SELECT * FROM financial WHERE code=? ORDER BY period_type, period_end, metric",
    "SELECT date, close FROM close_raw WHERE code=? ORDER BY date",
    "SELECT date, close FROM price WHERE code=? ORDER BY date",
    "SELECT date, kind, title, url FROM event WHERE code=? ORDER BY date, kind, title, url",
    "SELECT * FROM verdict_history WHERE code=? ORDER BY recorded_at",
    "SELECT * FROM note_run WHERE code=? ORDER BY analyzed_at, report_id, prompt",
    "SELECT * FROM note_finding WHERE code=? ORDER BY report_id, prompt, seq",
    "SELECT * FROM fact_run WHERE code=? ORDER BY analyzed_at, report_id, prompt",
    "SELECT * FROM fact WHERE code=? ORDER BY report_id, prompt, seq",
)


def code_hash():
    return hashlib.sha256(b"".join((REPO / name).read_bytes() for name in CODE_FILES)).hexdigest()


def page_hash(db, row, code_version):
    """Fingerprint of everything a company page is made from.

    collected_at is left out: it changes on every collection even when nothing else does.
    """
    digest = hashlib.sha256(code_version.encode())
    digest.update(repr([(k, row[k]) for k in row.keys() if k != "collected_at"]).encode())  # noqa: SIM118
    for query in PAGE_QUERIES:
        digest.update(repr([tuple(r) for r in db.execute(query, (row["code"],))]).encode())
    return digest.hexdigest()


def write_page(path, html):
    """Replace the file in one step (the web server reads it), and only when the content differs."""
    if path.exists() and path.read_text(encoding="utf-8") == html:
        return False
    new = path.with_name(path.name + ".new")
    new.write_text(html, encoding="utf-8")
    new.replace(path)
    return True


def build_companies(db, rows, everything=False):
    """Render the company pages that are missing or out of date; returns how many."""
    db.execute("CREATE TABLE IF NOT EXISTS page(code TEXT PRIMARY KEY, hash TEXT)")
    db.executescript(notes.TABLES + review.TABLES)
    folder = OUT / "c"
    folder.mkdir(parents=True, exist_ok=True)
    built = dict(db.execute("SELECT code, hash FROM page").fetchall())
    version, rendered = code_hash(), 0
    for row in rows:
        path = folder / f"{row['code']}.html"
        found = page_hash(db, row, version)
        if not everything and built.get(row["code"]) == found and path.exists():
            continue
        write_page(path, company_page(db, row))
        db.execute("INSERT OR REPLACE INTO page VALUES(?,?)", (row["code"], found))
        rendered += 1
    wanted = {row["code"] for row in rows}
    for path in folder.glob("*.html"):
        if path.stem not in wanted:
            path.unlink()
            db.execute("DELETE FROM page WHERE code=?", (path.stem,))
    db.commit()
    return rendered


def dividend_page_bodies(db, rows):
    companies = []
    for row in rows:
        m = json.loads(row["metrics"])
        last = db.execute("SELECT close FROM close_raw WHERE code=? ORDER BY date DESC LIMIT 1", (row["code"],)).fetchone()
        companies.append({"code": row["code"], "name": row["name"], "market": row["market"], "d": m.get("dividend"), "f": m.get("foreign"),
                          "m": m, "price": last and last[0]})
    db.executescript(dividend.TABLES + flow.TABLES)
    # the first record of a company is where it started, not a change
    changes = db.execute(
        "SELECT recorded_at, code, state, reasons FROM dividend_state s WHERE recorded_at > "
        "(SELECT MIN(recorded_at) FROM dividend_state WHERE code=s.code) ORDER BY recorded_at DESC, code LIMIT 100").fetchall()
    seen = db.execute("SELECT date, code, side, close FROM flow_signal WHERE grade=? ORDER BY date DESC, code LIMIT 100", (flow.REVIEW,))
    return dividend_web.pages(companies, [(w, c, s, json.loads(r)) for w, c, s, r in changes], [tuple(r) for r in seen])


def search_body(rows, groups):
    companies = [{"code": r["code"], "name": r["name"], "market": r["market"], "class": r["class"], "cyclical": bool(r["cyclical"]),
                  "groups": groups.get(r["code"], []), "m": json.loads(r["metrics"])} for r in rows]
    latest = max((c["m"]["foreign"]["date"] for c in companies if c["m"].get("foreign")), default=None)
    for c in companies:
        c["latest_flow"] = latest
    return search.body(companies)


def main(argv=None):
    everything = "--all" in (sys.argv[1:] if argv is None else argv)
    if not DB.exists():
        print(f"no database: {DB} (run collect.py and analyze.py first)", file=sys.stderr)
        return 1
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM company JOIN analysis USING(code)").fetchall()
    rendered = build_companies(db, rows, everything)
    groups = load_groups()
    write_page(OUT / "index.html", index_page(db, rows, groups))
    write_page(OUT / search.FILE, page(search.TITLE, search_body(rows, groups)))
    pages = group_pages(rows, groups)
    for filename, html in pages.items():
        write_page(OUT / filename, html)
    for _, filename in GROUPS:
        if filename not in pages:
            (OUT / filename).unlink(missing_ok=True)

    guide = "<h2>지표</h2>" + table(
        ["지표", "계산", "무엇을 알려주나", "해석과 함정"],
        [
            tr([td(escape(a)), td(escape(b), "w"), td(escape(c), "w"), td(escape(d), "w")])
            for a, b, c, d in GUIDE
        ],
    )
    guide += "<h2>판정 규칙 (위에서부터 적용)</h2>" + table(
        ["판정", "조건"], [tr([td(escape(a)), td(escape(b), "w")]) for a, b in RULES]
    )
    guide += "<h2>읽는 순서</h2><ol><li>위험 신호(감사의견, 적자, 현금 유출)부터 확인</li><li>3년 추세: 매출과 영업이익의 방향</li><li>최근 분기: 방향이 바뀌었는가</li><li>이익의 질: 현금이 따라오는가</li><li>마지막에 가격(PER·PBR)과 주가 추세</li></ol><p class=note>기준값은 단순화한 것이며 과거 데이터로 검증(백테스트)하지 않았습니다.</p>"
    write_page(OUT / "guide.html", page("지표 읽는 법", guide))
    write_page(OUT / "review.html", page("주석 반영 재평가", review.summary(db)))
    for filename, (title, body) in dividend_page_bodies(db, rows).items():
        write_page(OUT / filename, page(title, body))

    features = (
        "<p>저장소의 <b>방식과 아이디어를 참조해 새로 작성</b>했습니다. 해당 저장소의 코드를 복사하거나 설치해 쓰지 않았습니다.</p>"
        + table(
            ["기능", "참조 저장소", "구현 내용"],
            [tr([td(escape(a)), td(escape(b), "w"), td(escape(c), "w")]) for a, b, c in FEATURES],
        )
        + "<h2>아직 없는 기능</h2><ul>"
        + "".join(f"<li>{escape(t)}</li>" for t in NOT_DONE)
        + "</ul>"
    )
    write_page(OUT / "features.html", page("기능과 참조 저장소", features))

    total, failed = 0, []
    for row in rows:
        checks = json.loads(row["checks"])
        total += len(checks)
        failed += [
            tr(
                [
                    td(f"<a href='c/{escape(row['code'])}.html'>{escape(row['name'])}</a>"),
                    td(escape(label), "w"),
                ]
            )
            for label, ok in checks
            if not ok
        ]
    body = f"<p>검산 {total}건 중 불일치 <b>{len(failed)}</b>건. 불일치는 대개 이후 보고서에서 과거 값을 다시 작성(정정, 중단사업 분리)한 경우로 보이지만 개별 확인은 하지 않았습니다. 검산은 매출·영업이익의 분기 합과 재무상태표 등식만 봅니다. 현금흐름·설비투자 등은 검산하지 않으므로 중요한 숫자는 원문과 대조하세요.</p>"
    body += table(["종목", "불일치 항목"], failed)
    write_page(OUT / "checks.html", page("검산", body))
    print(f"회사 화면 {len(rows)}개 중 {rendered}개 생성, {len(rows) - rendered}개는 변화 없음 -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
