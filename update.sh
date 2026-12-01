#!/usr/bin/env bash
# Collect -> analyze -> render. Data comes from ~/market-data-hub, which reads its own keys.
# Usage: ./update.sh [--refresh]
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1

# the "US market" box of the first page comes from two tools of claude-trading-skills; skipped when it is not there
SKILLS="${SKILLS_DIR:-$HOME/code/me/claude-trading-skills}/skills"
mkdir -p reports
if [ -d "$SKILLS" ]; then
    uv run --no-project --with requests python "$SKILLS/market-breadth-analyzer/scripts/market_breadth_analyzer.py" --output-dir "$PWD/reports" >/dev/null
    uv run --no-project --with requests python "$SKILLS/uptrend-analyzer/scripts/uptrend_analyzer.py" --output-dir "$PWD/reports" >/dev/null
fi

uv run --no-project --with yfinance python collect.py "$@"
make --no-print-directory web   # 바뀐 것이 있을 때만 분석·화면 생성 (make update 에서는 LOCK= 가 넘어온다)
