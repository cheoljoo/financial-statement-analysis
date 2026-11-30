#!/usr/bin/env bash
# 기업 재무 분석의 cron 실행: 새 보고서(DART·SEC)가 있을 때만 분석과 웹 화면을 다시 만든다.
# 키는 market-data-hub 가 env 파일에서 직접 읽는다.

set -euo pipefail
cd "$(dirname "$0")"

export PYTHONDONTWRITEBYTECODE=1
UV="${UV:-$HOME/.local/bin/uv}"   # cron 의 PATH 에는 uv 가 없다

# 이전 실행이 아직 끝나지 않았으면 이번은 건너뛴다
mkdir -p data
exec 9>data/cron.lock
flock -n 9 || { echo "$(date '+%F %T') 이전 실행 중이라 건너뜀"; exit 0; }

echo "$(date '+%F %T') 시작"

# 1. 공시 목록을 확인하고, 새 보고서가 있는 회사의 재무·공시를 다시 받는다 (있을 때는 전 회사 주가도 갱신)
"$UV" run --no-project --with yfinance python collect.py --changed-only

# 2. 바뀐 것이 있을 때만 분석과 화면 생성. 중간에 실패하면 표시 파일이 남아 다음 실행에서 다시 한다
if [ -e data/rebuild_needed ]; then
    python3 analyze.py
    python3 build_web.py
    rm data/rebuild_needed
fi

echo "$(date '+%F %T') 끝"
