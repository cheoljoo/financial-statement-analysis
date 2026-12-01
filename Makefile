# 기업 재무 분석. 설명은 `make` 또는 `make help`.
#
# 자료의 흐름
#   ~/market-data-hub (data/hub.db)  외부에서 받은 원자료. hub 가 관리한다
#     -> collect.py   -> data/finstat.db   이 프로젝트의 DB (재무, 주가, 공시)
#     -> analyze.py   -> data/finstat.db   계산한 지표와 판정 (전 회사를 다시 계산, 내려받기 없음)
#     -> build_web.py -> reports/finance_web  화면

SHELL := /bin/bash
export PYTHONDONTWRITEBYTECODE := 1
UV ?= $(HOME)/.local/bin/uv
# 오래 걸리는 작업의 제한 시간
TIMEOUT ?= 4h
export TIMEOUT
# cron 과 동시에 DB 를 쓰지 않게 하는 잠금. cron.sh 는 이미 잠갔으므로 LOCK= 로 비워 부른다
LOCK ?= flock -n -E 75 data/cron.lock

DB := data/finstat.db
STAMP := data/web.stamp
# 이 중 하나라도 STAMP 보다 새로우면 분석과 화면 생성을 다시 한다
INPUTS := $(DB) analyze.py dcf.py quality.py balance.py direction.py signals.py tracking.py notes.py review.py dividend.py dividend_web.py dividend_rules.json flow.py flow_rules.json search.py build_web.py universe.json $(wildcard data/holdings.txt) $(wildcard reports/*.json)
COLLECT = $(LOCK) timeout --kill-after=60 $(TIMEOUT) $(UV) run --no-project --with yfinance python collect.py
WEB = $(MAKE) --no-print-directory web

.DEFAULT_GOAL := help
.PHONY: help web rebuild changed collect refresh price reparse notes review llm usage flow-test update daily mail test lockdir

help:  ## 이 설명을 보여 줍니다
	@echo "사용법: make <대상>"
	@echo
	@grep -E '^[a-z-]+:.*## ' $(firstword $(MAKEFILE_LIST)) | awk -F':.*## ' '{printf "  make %-9s %s\n", $$1, $$2}'
	@echo
	@echo "어떤 때 무엇을:"
	@echo "  분석·화면 소스(analyze, dcf, quality, balance, direction, signals, tracking, build_web)를 고쳤다 -> make web  (전 회사 화면이 다시 만들어짐)"
	@echo "  market-data-hub 가 공시에서 읽는 항목을 늘렸다            -> make reparse"
	@echo "  수집 항목(collect.py)을 늘렸다                             -> make refresh"
	@echo "  새 공시만 반영하고 싶다                                   -> make changed"
	@echo
	@echo "제한 시간은 TIMEOUT=4h (예: make refresh TIMEOUT=6h)"

web: lockdir  ## 바뀐 것이 있을 때만 분석하고, 달라진 회사 화면만 다시 만듭니다 (내려받기 없음)
	@if $(MAKE) -q --no-print-directory $(STAMP); then echo "바뀐 것이 없어 화면을 그대로 둡니다"; \
	else $(LOCK) $(MAKE) --no-print-directory $(STAMP); fi

$(STAMP): $(INPUTS)
	python3 analyze.py
	python3 dividend.py
	python3 build_web.py
	@touch $@

$(DB):
	@echo "$(DB) 가 없습니다. 먼저 make collect 를 실행하세요" >&2; exit 1

rebuild: lockdir  ## 변화가 없어도 모든 화면을 처음부터 다시 만듭니다 (내려받기 없음)
	$(LOCK) sh -c 'python3 analyze.py && python3 dividend.py && python3 build_web.py --all && touch $(STAMP)'

changed: lockdir  ## 새 보고서가 있는 회사만 받고 화면에 반영합니다
	$(COLLECT) --changed-only
	@$(WEB)

collect: lockdir  ## 전 회사를 수집합니다 (hub 에 최근 자료가 있으면 재사용)
	$(COLLECT)
	@$(WEB)

refresh: lockdir  ## 전 회사를 새로 내려받습니다 (오래 걸리고 DART 하루 한도를 씀)
	$(COLLECT) --refresh
	@$(WEB)

reparse: lockdir  ## 저장된 공시를 다시 해석합니다 (hub 가 읽는 항목을 늘렸을 때, 내려받기 없음)
	$(COLLECT) --reparse
	@$(WEB)

notes:  ## 주석을 LLM 으로 읽습니다 (LLM 한도 사용): make notes C="161890 AAPL"
	@test -n "$(C)" || { echo '예: make notes C="161890 AAPL"'; exit 2; }
	timeout --kill-after=60 $(TIMEOUT) python3 notes.py $(C)

review:  ## 주석의 숫자로 다시 평가합니다 (LLM 한도 사용): make review C="007340" 또는 C=--buy
	@test -n "$(C)" || { echo '예: make review C="007340 AAPL"  또는  make review C=--buy'; exit 2; }
	timeout --kill-after=60 $(TIMEOUT) python3 review.py $(C)
	@$(WEB)

llm:  ## cron 이 하는 주석 처리를 지금 실행합니다 (agy 한도 사용). 특정 회사: make llm C="005930"
	$(LOCK) timeout --kill-after=60 $(TIMEOUT) python3 llm.py $(if $(C),read $(C),daily)
	@$(WEB)

flow-test:  ## 외국인 수급 조건이 과거에 맞았는지 다시 확인합니다 (hub 의 저장분만 사용)
	@$(UV) run --no-project --with yfinance python flow.py backtest

usage:  ## agy 와 claude 의 남은 사용 한도를 봅니다
	@python3 llm.py usage

price: lockdir  ## 주가와 시가총액만 갱신합니다
	$(COLLECT) --price-only
	@$(WEB)

update: lockdir  ## 미국 시장 상황 보고서까지 포함한 전체 실행 (update.sh)
	$(LOCK) timeout --kill-after=60 $(TIMEOUT) env LOCK= ./update.sh

daily:  ## cron 이 매일 하는 일을 지금 실행합니다 (cron.sh)
	./cron.sh

mail:  ## 마지막 cron 실행 결과를 메일로 다시 보냅니다 (notify.py)
	python3 notify.py

test:  ## 단위 테스트
	python3 -m unittest discover -s tests

lockdir:
	@mkdir -p data reports
