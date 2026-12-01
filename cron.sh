#!/usr/bin/env bash
# 기업 재무 분석의 cron 실행: 새 보고서(DART·SEC)를 받고, 자료나 소스가 바뀌었을 때만 분석과 웹 화면을 다시 만든다.
# 키는 market-data-hub 가 env 파일에서 직접 읽는다.

set -euo pipefail

# 전체 실행을 제한 시간(기본 4시간) 안에서 한다. 넘으면 중단하고, 남은 것은 다음 실행에서 처리한다
# 끝나면(성공·실패·시간 초과 모두) 결과를 메일로 보낸다 (notify.py). NO_MAIL=1 이면 보내지 않는다
if [ -z "${FINSTAT_LIMITED:-}" ]; then
    root="$(cd "$(dirname "$0")" && pwd)"
    mkdir -p "$root/data"
    runlog="$root/data/run.$$.log"
    SECONDS=0
    set +e
    FINSTAT_LIMITED=1 timeout --kill-after=60 "${TIMEOUT:-4h}" /bin/bash "$0" "$@" 2>&1 | tee "$runlog"
    status=${PIPESTATUS[0]}
    set -e
    [ "$status" -ne 124 ] || echo "$(date '+%F %T') 제한 시간 ${TIMEOUT:-4h} 초과로 중단" | tee -a "$runlog"
    mv "$runlog" "$root/data/last_run.log"
    if [ -z "${NO_MAIL:-}" ]; then
        PYTHONDONTWRITEBYTECODE=1 timeout 300 python3 "$root/notify.py" --log "$root/data/last_run.log" \
            --status "$status" --seconds "$SECONDS" || echo "$(date '+%F %T') 결과 메일을 보내지 못함"
    fi
    exit "$status"
fi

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

# 2. 자료(finstat.db)나 분석·화면 소스가 마지막 생성보다 새로우면 다시 만든다. 중간에 실패하면 다음 실행에서 다시 한다
make --no-print-directory web LOCK=

# 3. "살 만한 후보" 중 최신 연간 보고서를 아직 읽지 않은 곳의 주석을 Gemini CLI(agy)로 읽고 화면에 반영한다.
#    사용량은 llm_usage 표에 남아 결과 메일에 실린다. 실패해도 위의 결과는 그대로다. NO_LLM=1 이면 건너뛴다
if [ -z "${NO_LLM:-}" ]; then
    python3 llm.py daily || echo "$(date '+%F %T') 주석 처리 실패 (다음 실행에서 다시)"
    make --no-print-directory web LOCK=
fi

echo "$(date '+%F %T') 끝"
