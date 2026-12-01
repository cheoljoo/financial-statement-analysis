#!/usr/bin/env python3
"""Read footnotes with the Gemini CLI (agy), measure how much of the usage limits that takes, and do it from cron.

Run: python3 llm.py daily [--limit N]      companies with the BUY verdict whose latest annual report was not read yet
     python3 llm.py read 005930 [...]      these companies (a report already read is not read again)
     python3 llm.py usage                  what is left of the limits now (no LLM call)

The report is public text from outside, so agy runs in an empty folder with commands, files and URLs denied, and a reply
that used any tool is thrown away. One message of agy is cut at about 190 KB, so a long report goes in several turns.
"""

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

DB = Path(__file__).resolve().parent / "data" / "finstat.db"
BIN = Path.home() / ".local" / "bin"  # cron has a short PATH
AGY = os.environ.get("AGY_BIN", str(BIN / "agy"))
CLAUDE = os.environ.get("CLAUDE_BIN", str(BIN / "claude"))
MODEL = os.environ.get("FINSTAT_LLM_MODEL", "gemini-4-hydrogen-medium")
CHUNK = 150_000  # bytes of one message
DAILY_LIMIT = int(os.environ.get("FINSTAT_LLM_LIMIT", "5"))
KEEP_FREE = 20  # % of the five hour limit that cron leaves for the user
DENY = {"permissions": {"deny": ["command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)", "unsandboxed(*)"]}}
TABLE = """
CREATE TABLE IF NOT EXISTS llm_usage(run_at TEXT PRIMARY KEY, source TEXT, model TEXT, companies TEXT, failed TEXT, calls INTEGER,
  input_tokens INTEGER, cached_tokens INTEGER, output_tokens INTEGER, before TEXT, after TEXT, note TEXT);
"""
used = []  # token counts of the calls of this process


def chunks(text, size=CHUNK):
    """The text in pieces of at most size bytes, cut at line ends where possible."""
    out, piece, length = [], [], 0
    for line in text.splitlines(keepends=True):
        while len(line.encode()) > size:
            head = line.encode()[:size].decode("utf-8", "ignore")
            line = line[len(head):]
            out, piece, length = out + ["".join(piece)] * bool(piece) + [head], [], 0
        if length + len(line.encode()) > size:
            out.append("".join(piece))
            piece, length = [], 0
        piece.append(line)
        length += len(line.encode())
    return out + ["".join(piece)] * bool(piece)


def messages(system, asked, text):
    guard = f"{system}\n도구를 하나도 호출하지 마세요(명령, 파일, 검색 금지). 필요한 자료는 메시지에 모두 있습니다.\n"
    parts = chunks(text)
    if len(parts) == 1:
        return [f"{guard}\n{asked}\n\n<원문>\n{parts[0]}\n</원문>"]
    held = [f"{guard}원문을 {len(parts)}번에 나눠 보냅니다. 아직 답하지 말고 '받음'이라고만 하세요.\n<원문 {i}/{len(parts)}>\n{p}\n</원문>" for i, p in enumerate(parts, 1)]
    return [*held, f"{guard}원문을 모두 보냈습니다. 원문 1~{len(parts)} 전체를 보고 답하세요.\n\n{asked}"]


def reply_of(output, key, turns):
    """(answer list, reply) from the stream of agy; raises when the answer cannot be trusted."""
    events = []
    for line in output.splitlines():
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    tools = {e["step_update"]["tool_info"].get("name") for e in events if e.get("step_update", {}).get("tool_info")} - {"finish"}
    if tools:
        raise RuntimeError(f"agy 가 도구를 쓰려 해 버림: {', '.join(sorted(str(t) for t in tools))}")
    results = [e["result"] for e in events if e.get("event") == "result"]
    if len(results) < turns or results[-1].get("status") != "SUCCESS":
        raise RuntimeError(f"agy 실패: {str(results[-1].get('error') if results else output[-200:])[:200]}")
    last = results[-1]
    if re.search(r"<truncated \d+ bytes>|blocked by Gemini's filters", output):
        raise RuntimeError("agy 가 입력을 잘랐거나 답을 막음")
    answer = last.get("structured_output") or {}
    if not answer.get(key):
        raise RuntimeError("agy 의 답이 비었음")
    usage = last.get("usage", {})
    return answer[key], {
        "usage": {
            "input_tokens": usage.get("input_tokens", 0),
            "cache_read_input_tokens": usage.get("cache_read_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
        },
        "total_cost_usd": None,
    }


def ask(text, model, system, schema, asked, key):
    sent = messages(system, asked, text)
    command = [
        AGY, "--model", model, "--input-format", "stream-json", "--output-format", "stream-json", "--json-schema", json.dumps(schema),
        "--disable-slash-commands", "--sandbox", "--settings", json.dumps(DENY), "--print-timeout", "15m",
    ]
    stdin = "".join(json.dumps({"event": "user", "message": {"role": "user", "content": m}}, ensure_ascii=False) + "\n" for m in sent)
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=1200, cwd=folder, check=False)
    answer, reply = reply_of(done.stdout, key, len(sent))
    reply["modelUsage"] = {model: {}}
    used.append(reply["usage"])
    return answer, reply


# ---- usage limits


def agy_left(output):
    """{"5h": % left, "7d": % left} of the Gemini models from "agy -p=/usage"."""
    found = {}
    for line in output.splitlines():
        cells = line.split("\t")
        if len(cells) >= 3 and cells[0].startswith("Gemini"):
            found["7d" if cells[1].startswith("Weekly") else "5h"] = int(cells[2].rstrip("%"))
    return found


def claude_left(output):
    """The same from "claude -p /usage", which says how much is used."""
    found = {}
    for key, label in (("5h", r"Current session"), ("7d", r"Current week \(all models\)")):
        match = re.search(label + r": (\d+)% used", output)
        if match:
            found[key] = 100 - int(match[1])
    return found


def left():
    """What is left of both limits; an empty entry when it cannot be read. Neither command calls a model."""
    out = {}
    for name, command, parse in (("agy", [AGY, "-p=/usage"], agy_left), ("claude", [CLAUDE, "-p", "/usage"], claude_left)):
        try:
            with tempfile.TemporaryDirectory() as folder:
                done = subprocess.run(command, capture_output=True, text=True, timeout=90, cwd=folder, check=False, stdin=subprocess.DEVNULL)
            out[name] = parse(done.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            out[name] = {}
    return out


def describe(before, after):
    """Lines such as "agy 5h: 97% -> 95% 남음 (2%p 사용)"."""
    lines = []
    for name in ("agy", "claude"):
        for window, label in (("5h", "5시간"), ("7d", "7일")):
            a, b = before.get(name, {}).get(window), after.get(name, {}).get(window)
            if a is None or b is None:
                lines.append(f"{name} {label}: 읽지 못함")
            else:
                spent = f"{a - b}%p 사용" if a >= b else "그 사이 한도가 다시 채워짐"
                lines.append(f"{name} {label}: {a}% → {b}% 남음 ({spent})")
    return lines


# ---- reading


def read(db, codes, source, limit=None, force=False):
    """Read the footnotes of companies whose latest annual report was not read yet; record what it took."""
    import notes
    import review
    from market_data_hub import Hub

    hub = Hub(notes.PROJECT)
    db.executescript(notes.TABLES + review.TABLES + TABLE)
    start = len(used)
    before = left()
    done, failed, calls, note = [], [], 0, ""
    for code in codes:
        row = db.execute("SELECT market, name FROM company WHERE code=?", (code,)).fetchone()
        if not row:
            failed.append(f"{code}: 대상에 없는 코드")
            continue
        try:
            report_id, report, url, text, cut = notes.fetch(hub, code, row[0])
            want_notes = force or not notes.already(db, code, report_id)
            want_facts = force or not review.already(db, code, report_id)
            if not (want_notes or want_facts):
                continue
            if limit is not None and len(done) + len(failed) >= limit:
                note = f"하루 상한 {limit}곳에 닿아 나머지는 다음에"
                break
            remaining = left()["agy"].get("5h") if source == "cron" else None
            if remaining is not None and remaining < KEEP_FREE:
                note = f"agy 5시간 한도가 {remaining}% 남아 중단"
                break
            if want_notes:
                notes.read_one(db, code, MODEL, report_id, report, url, text, cut)
                calls += 1
            if want_facts:
                review.read_one(db, code, row[0], MODEL, report_id, report, url, text, cut)
                calls += 1
            done.append(f"{code} {row[1]}")
            print(f"{code} {row[1]}: 읽음 ({report})", flush=True)
        except Exception as error:  # one company must not stop the others
            why = str(error) if isinstance(error, RuntimeError) else f"{type(error).__name__}: {error}"
            failed.append(f"{code}: {why[:150]}")
            print(f"{code} 실패: {why[:200]}", file=sys.stderr, flush=True)
    after = left()
    mine = used[start:]
    db.execute(
        "INSERT OR REPLACE INTO llm_usage VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (dt.datetime.now().astimezone().isoformat(timespec="seconds"), source, MODEL, json.dumps(done, ensure_ascii=False),
         json.dumps(failed, ensure_ascii=False), calls, sum(u["input_tokens"] for u in mine), sum(u["cache_read_input_tokens"] for u in mine),
         sum(u["output_tokens"] for u in mine), json.dumps(before), json.dumps(after), note),
    )
    db.commit()
    print(f"주석 처리 {len(done)}곳, 실패 {len(failed)}곳, 모델 {MODEL} {note}")
    print("\n".join(describe(before, after)))
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["daily", "read", "usage"])
    parser.add_argument("codes", nargs="*")
    parser.add_argument("--limit", type=int, default=DAILY_LIMIT)
    parser.add_argument("--force", action="store_true", help="with read: read a report again")
    args = parser.parse_args(argv)
    if args.command == "usage":
        now = left()
        print(f"모델 {MODEL}")
        for name, windows in now.items():
            print(name, ", ".join(f"{k} {v}% 남음" for k, v in windows.items()) or "읽지 못함")
        return 0
    db = sqlite3.connect(DB, timeout=60)
    if args.command == "read":
        return read(db, args.codes, "manual", force=args.force)
    codes = [c for (c,) in db.execute("SELECT code FROM analysis WHERE class='BUY' ORDER BY code")]
    return read(db, codes, "cron", args.limit)


if __name__ == "__main__":
    # notes and review import this module by name: keep one copy so that the token counts add up
    sys.modules.setdefault("llm", sys.modules[__name__])
    sys.exit(main())
