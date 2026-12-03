#!/usr/bin/env python3
"""Mail the result of a cron run through Gmail: status, summary, the machine it ran on, and the log.

Run: python3 notify.py --log data/last_run.log --status 0 --seconds 360 [--dry-run]

Address and password are not kept in this repository. They are read from MAIL_ENV_FILE (default
~/code/me/candle/.env, the file tax-news-digest also uses): GMAIL_SENDER, GMAIL_APP_PASSWORD or SMTP_PASSWORD,
and optionally FINSTAT_MAIL_TO (default: the sender) and FINSTAT_SITE_URL. Environment variables win.
"""

import argparse
import getpass
import json
import os
import platform
import re
import smtplib
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta
from email.message import EmailMessage
from html import escape
from pathlib import Path

import dividend
import llm

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "finstat.db"
KEYS = ("GMAIL_SENDER", "GMAIL_APP_PASSWORD", "SMTP_PASSWORD", "FINSTAT_MAIL_TO", "FINSTAT_SITE_URL")
TIMEOUT_STATUS = 124


def settings():
    """Only the keys above are taken from the env file; it holds many other secrets."""
    found = {}
    path = Path(os.environ.get("MAIL_ENV_FILE", Path.home() / "code/me/candle/.env"))
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*(?:export\s+)?(\w+)\s*=\s*(.*?)\s*$", line)
            if match and match[1] in KEYS:
                value = match[2]
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                    value = value[1:-1]
                found[match[1]] = value
    found.update({k: os.environ[k] for k in KEYS if os.environ.get(k)})
    return found


def command(*args):
    try:
        done = subprocess.run(args, check=False, capture_output=True, text=True, timeout=15, cwd=ROOT)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def system_info():
    """[(item, [lines])]"""
    addresses = []
    for line in command("ip", "-o", "addr", "show").splitlines():
        parts = line.split()
        if len(parts) > 3 and parts[1] != "lo" and parts[2] in ("inet", "inet6"):
            addresses.append(f"{parts[1]} {parts[3]}")
    remote = re.sub(r"^(\w+://)[^/@]*@", r"\1", command("git", "remote", "get-url", "origin"))
    changed = command("git", "status", "--porcelain").splitlines()
    return [
        ("시스템", [f"{socket.gethostname()} (FQDN {socket.getfqdn()})", platform.platform(),
                  f"Python {platform.python_version()} ({sys.executable})"]),
        ("IP 주소", addresses or ["확인 못함"]),
        ("작업 폴더", [str(ROOT)]),
        ("git", [f"브랜치 {command('git', 'rev-parse', '--abbrev-ref', 'HEAD')} · {command('git', 'log', '-1', '--format=%h %s')}",
                 f"원격 {remote or '없음'}", f"커밋하지 않은 변경 {len(changed)}개"]),
        ("실행 계정", [f"{getpass.getuser()} · uid {os.getuid()}"]),
        ("프로세스", [f"PID {os.getpid()} · {datetime.now().astimezone():%Y-%m-%d %H:%M:%S %Z}"]),
    ]


def stored_state():
    """[(item, [lines])] from finstat.db: companies, latest price dates and collection problems."""
    if not DB.exists():
        return []
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        companies = db.execute("SELECT market, COUNT(*) FROM company GROUP BY market").fetchall()
        dates = db.execute(
            "SELECT market, last, COUNT(*) FROM (SELECT c.market, MAX(p.date) AS last FROM close_raw p "
            "JOIN company c USING(code) GROUP BY c.code) GROUP BY market, last ORDER BY market, last DESC"
        ).fetchall()
        rows = db.execute("SELECT code, message FROM problem ORDER BY code").fetchall()
        problems = [r for r in rows if "지원 안 함" not in r[1]]
        skipped = [r for r in rows if "지원 안 함" in r[1]]
    except sqlite3.Error as error:
        return [("DB", [f"읽지 못함: {error}"])]
    finally:
        db.close()
    return [
        ("회사 수", [f"{market} {count}개" for market, count in companies]),
        ("주가 기준일", [f"{market} {day}: {count}개" for market, day, count in dates]),
        (f"수집 문제 {len(problems)}건", [f"{code} {message}" for code, message in problems[:30]] or ["없음"]),
        (f"지원하지 않는 형식 {len(skipped)}건 (분석 제외, 재시도 안 함)", [f"{code} {message}" for code, message in skipped[:30]] or ["없음"]),
    ]


def llm_state(since):
    """[(item, [lines])] about the footnote reading of the run that started at "since"."""
    if not DB.exists():
        return []
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT run_at, source, model, companies, failed, calls, input_tokens, cached_tokens, output_tokens, before, after, note "
            "FROM llm_usage ORDER BY run_at"
        ).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        db.close()
    if not rows:
        return [("LLM 사용", ["기록 없음"])]
    run_at, source, model, companies, failed, calls, read, cached, written, before, after, note = rows[-1]
    done, errors = json.loads(companies), json.loads(failed)
    fresh = datetime.fromisoformat(run_at).replace(tzinfo=None) >= since - timedelta(minutes=1)
    out = [
        ("모델", [f"{model} (Gemini CLI, agy)"]),
        ("실행", [f"{run_at[:19].replace('T', ' ')} ({'cron' if source == 'cron' else '직접 실행'})"
                + ("" if fresh else " · 이번 실행에서는 읽지 않음. 아래는 마지막 기록")]),
        ("처리", [f"{len(done)}곳, 호출 {calls}번" + (f" · {note}" if note else ""), *done]),
        ("토큰", [f"입력 {read:,} · 캐시 {cached:,} · 출력 {written:,}"]),
        ("남은 한도 (실행 전 → 후)", llm.describe(json.loads(before), json.loads(after))
         + ["같은 시간에 다른 곳에서 쓴 양도 함께 잡힘. 1% 미만의 사용은 0 으로 보일 수 있음"]),
    ]
    if errors:
        out.append((f"실패 {len(errors)}건", errors[:10]))
    return out


def dividend_state(since):
    """[(item, [lines])] about dividend monitoring changes recorded in the run that started at "since"."""
    if not DB.exists():
        return []
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT s.recorded_at, s.code, c.name, s.state, s.reasons FROM dividend_state s JOIN company c USING(code) "
            "WHERE s.recorded_at > (SELECT MIN(recorded_at) FROM dividend_state WHERE code=s.code) ORDER BY s.state, s.code"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        db.close()
    held = set(dividend.holdings())
    names = {"REVIEW": "재검토", "WARN": "주의", "OK": "정상"}
    found = [r for r in rows if datetime.fromisoformat(r[0]).replace(tzinfo=None) >= since - timedelta(minutes=1)]
    found.sort(key=lambda r: (r[1] not in held, ["REVIEW", "WARN", "OK"].index(r[3])))
    lines = [
        f"{'[보유] ' if code in held else ''}{name} ({code}) → {names[state]}: {'; '.join(json.loads(reasons)) or '-'}"
        for _, code, name, state, reasons in found
    ]
    more = [f"... 외 {len(lines) - 30}건 (화면의 배당 감시 참고)"] if len(lines) > 30 else []
    return [(f"상태 변화 {len(lines)}건", lines[:30] + more or ["없음"])]


def summary(log):
    """The lines of the run log that say what happened."""
    out = []
    for line in log.splitlines():
        if " 새 보고서: " in line:
            names = line.split(": ", 1)[1].split(", ")
            more = " ..." if len(names) > 10 else ""
            out.append(f"새 보고서가 있는 회사 {len(names)}곳: {', '.join(names[:10])}{more}")
        elif re.search(r"새 보고서 없음|회사 화면 \d|바뀐 것이 없어|DART|건너뜀|초과|^\{'|Error:|^Traceback|\*\*\*", line):
            out.append(line[:300])
    return out[-30:]


def result_of(status, log):
    if status == TIMEOUT_STATUS:
        return "시간 초과"
    if status:
        return f"실패 (exit {status})"
    return "건너뜀" if "이전 실행 중이라 건너뜀" in log else "성공"


def table(items):
    rows = "".join(
        f"<tr><th style='text-align:left;vertical-align:top;white-space:nowrap'>{escape(name)}</th>"
        f"<td>{'<br>'.join(escape(line) for line in lines)}</td></tr>"
        for name, lines in items
    )
    return f"<table border=1 cellpadding=4 style='border-collapse:collapse'>{rows}</table>"


def message(status, seconds, log, config):
    result = result_of(status, log)
    finished = datetime.now()
    run = [
        ("결과", [result]),
        ("시작", [f"{finished - timedelta(seconds=seconds):%Y-%m-%d %H:%M:%S}"]),
        ("끝", [f"{finished:%Y-%m-%d %H:%M:%S} ({seconds / 60:.1f}분)"]),
        ("요약", summary(log) or ["-"]),
    ]
    if config.get("FINSTAT_SITE_URL"):
        run.append(("화면", [config["FINSTAT_SITE_URL"]]))
    sections = [
        ("실행 결과", run), ("주석 처리 (LLM 사용량)", llm_state(finished - timedelta(seconds=seconds))),
        ("배당 감시", dividend_state(finished - timedelta(seconds=seconds))),
        ("자료 상태", stored_state()), ("실행 환경", system_info()),
    ]
    mail = EmailMessage()
    mail["Subject"] = f"[financial-statement-analysis] {finished:%Y-%m-%d} {result} ({socket.gethostname()})"
    mail["From"] = config.get("GMAIL_SENDER", "")
    mail["To"] = config.get("FINSTAT_MAIL_TO") or config.get("GMAIL_SENDER", "")
    mail.set_content("\n".join(
        f"[{title}]\n" + "\n".join(f"{name}: {' / '.join(lines)}" for name, lines in items) for title, items in sections
    ))
    mail.add_alternative(
        "<meta charset=utf-8>" + "".join(f"<h3>{title}</h3>{table(items)}" for title, items in sections if items), subtype="html"
    )
    mail.add_attachment(log.encode("utf-8"), maintype="text", subtype="plain", filename="run.log")
    return mail


def send(mail, config):
    password = config.get("SMTP_PASSWORD") or config.get("GMAIL_APP_PASSWORD")
    if not (config.get("GMAIL_SENDER") and password):
        raise OSError("GMAIL_SENDER 와 GMAIL_APP_PASSWORD(또는 SMTP_PASSWORD) 가 없음")
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=60) as server:
        server.starttls()
        server.login(config["GMAIL_SENDER"], password)
        server.send_message(mail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=ROOT / "data" / "last_run.log")
    parser.add_argument("--status", type=int, default=0)
    parser.add_argument("--seconds", type=float, default=0)
    parser.add_argument("--dry-run", action="store_true", help="print the mail instead of sending it")
    args = parser.parse_args()
    log = args.log.read_text(encoding="utf-8", errors="replace") if args.log.exists() else ""
    config = settings()
    mail = message(args.status, args.seconds, log, config)
    if args.dry_run:
        print(f"Subject: {mail['Subject']}\n")
        print(mail.get_body(preferencelist=("plain",)).get_content())
        return 0
    try:
        send(mail, config)
    except (OSError, smtplib.SMTPException) as error:
        print(f"메일 발송 실패: {error}", file=sys.stderr)
        return 1
    print(f"메일 발송: {mail['Subject']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
