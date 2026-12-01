# financial-statement-analysis

DART와 SEC EDGAR의 재무제표를 수집해 주요 재무비율을 계산하고 국내외 기업을 비교 분석하는 프로젝트입니다.

## 사용

자료 수집·캐시는 비공개 프로젝트 `~/market-data-hub` 가 담당합니다(없으면 `collect.py` 가 실행되지 않습니다). 키는 hub 가 env 파일에서 직접 읽습니다.

주가만 갱신: `uv run --no-project --with yfinance python ./collect.py --price-only` 후 `analyze.py`, `build_web.py`. 화면의 주가는 `close_raw`(실제 종가, 분할 반영), 추세 지표는 `price`(배당 조정)를 씁니다.

Korean (DART) and US (SEC EDGAR) company financials -> SQLite (`data/finstat.db`) -> static pages (`reports/finance_web`).

```bash
source ~/.config/trading-skills/keys.env   # DART_API_KEY, EDGAR_IDENTITY
./update.sh --refresh       # without --refresh cached API responses are reused
python3 -m unittest discover -s tests
```

## Makefile

`make` 를 실행하면 대상과 설명이 나옵니다.

| 명령 | 하는 일 |
|---|---|
| `make web` | 바뀐 것이 있을 때만 분석하고, 달라진 회사 화면만 생성 |
| `make rebuild` | 모든 화면을 다시 생성 |
| `make changed` | 새 보고서가 있는 회사만 수집 |
| `make collect` / `make refresh` | 전 회사 수집 / 새로 내려받기 |
| `make price` | 주가·시가총액만 |
| `make reparse` | 저장된 공시를 다시 해석 |
| `make update` / `make daily` | update.sh / cron.sh |
| `make test` | 테스트 |

DB: 외부 원자료는 `market-data-hub` 의 `hub.db`, 이 프로젝트의 자료와 계산 결과는 `data/finstat.db`.

회사 화면은 `finstat.db` 의 `page` 표에 입력 자료와 소스(`build_web.py`, `analyze.py`, `dcf.py`, `quality.py`, `balance.py`, `direction.py`, `signals.py`, `tracking.py`, `notes.py`, `review.py`, `dividend.py`, `dividend_web.py`, `dividend_rules.json`, `flow.py`, `flow_rules.json`)의 지문을 저장해 두고, 같으면 다시 만들지 않습니다. 소스를 고치면 모든 회사 화면을 다시 만듭니다. 주가가 갱신되면 주가가 달라진 회사의 화면은 다시 만듭니다.

## 결과 메일

`cron.sh` 는 끝날 때마다(성공·실패·시간 초과·건너뜀) `notify.py` 로 Gmail 을 보냅니다. 본문은 실행 결과, 자료 상태(회사 수, 주가 기준일, 수집 문제), 실행 환경(호스트, IP, git, 계정)이고 로그를 첨부합니다. 주소와 비밀번호는 저장소에 두지 않고 `MAIL_ENV_FILE`(기본 `~/code/me/candle/.env`)의 `GMAIL_SENDER`, `GMAIL_APP_PASSWORD` 를 읽습니다. 받는 사람은 `FINSTAT_MAIL_TO`(없으면 보내는 주소), 보내지 않으려면 `NO_MAIL=1`. 마지막 결과 다시 보내기: `make mail`.

## cron

`./cron.sh` (매일 06:00) 는 DART·SEC 공시 목록을 확인해 새 보고서가 있는 회사만 재무·공시를 다시 받습니다. 그때는 전 회사 주가도 갱신합니다. 분석과 화면은 자료나 분석·화면 소스가 바뀌었을 때만 다시 만들며, 전체 실행은 4시간(`TIMEOUT`)에서 중단합니다. 새 보고서가 없으면 자료는 바꾸지 않으므로 **화면의 주가는 마지막으로 처리한 날의 것**입니다. 시장 폭·상승 비율 보고서는 `update.sh` 만 갱신합니다. 처리한 보고서는 `finstat.db` 의 `report_seen` 에 기록하며, 접수 2일 이내 보고서는 수치가 늦게 올라올 수 있어 다음 날 한 번 더 처리합니다. 로그: `data/cron.log`.

DART 하루 한도(hub 가 셈, 기본 18,000회)가 100회 미만으로 남으면 그 뒤의 한국 회사는 이전 자료를 그대로 두고 다음 실행에서 처리합니다. 미국(SEC)은 계속 처리합니다.

## DCF

`dcf.py` 가 회사마다 잉여현금흐름(영업현금흐름 − 설비투자)을 자기자본비용으로 할인해 추정 주주가치, 현재 가격 대비 괴리, 내재성장률(역산 DCF), 민감도 표를 계산합니다. 가정(할인율·영구성장률)은 `dcf.py` 의 `ASSUMPTIONS` 에서 시장별로 정합니다. 현금·차입금과 리스료 상환은 반영하지 않으며, DCF 결과는 판정(살 만한 후보 등)에 쓰지 않습니다.

## 추가 분석

`quality.py`: 듀폰 분해, 발생액 비율, 매출채권·재고 일수, 당좌비율, 영업이익률 변화, 분기 성장 가속, PEG, 정상화 PER(3년 평균이익), 시장 안 순위, 상대강도, 추세 조건 7개. `claude-trading-skills` 의 방식을 참조해 새로 작성했으며 판정에는 쓰지 않습니다.

## 빚과 현금, 추세, 매도 신호

- `balance.py`: 순차입금, EV/영업이익, 이자보상배율, ROIC, 매출총이익률·판관비율, 연도별 비율, 현금흐름 유형, 배당·자사주.
- `direction.py`: 수익성 추세(8개 분기), 이익 서프라이즈, 12-1개월 수익률, 그래프. 근거는 `docs/trend_analysis.md`.
- `signals.py`: 매도 신호(점검·경계·매도 검토)와 가격 기준선. 예상주가는 계산하지 않습니다.

- `tracking.py`: 판정과 매도 신호가 바뀐 시점을 `verdict_history` 에 쌓습니다 (2026-12-01 부터, 지우지 않음). 근거와 검증 방법은 `docs/analysis_basis.md`.

- `notes.py`: 주석을 LLM 으로 읽고 원문에서 확인된 것만 회사 화면 "주석 점검"에 보여 줍니다. `make notes C="161890 AAPL"`. LLM 사용 한도를 씁니다.

- `llm.py`: 주석을 읽는 `notes.py`·`review.py` 는 Gemini CLI(`agy`)를 씁니다(모델 `gemini-4-hydrogen-medium`, `FINSTAT_LLM_MODEL`). cron 은 "살 만한 후보" 중 최신 연간 보고서를 아직 읽지 않은 곳만 하루 5곳(`FINSTAT_LLM_LIMIT`)까지 읽고, `agy` 5시간 한도가 20% 미만이면 멈춥니다. 읽은 보고서는 모델을 바꿔도 다시 읽지 않습니다(`--force` 제외). agy·claude 의 5시간·7일 남은 비율(실행 전·후), 모델, 토큰은 `llm_usage` 표에 남고 결과 메일에 실립니다. `make llm`, `make usage`, 끄려면 `NO_LLM=1`.
- `review.py`: 주석의 숫자(감가상각비, 1년 내 만기, 영업권, 신종자본증권, 희석 주식, 보증, 피소, 일회성 손익)로 다시 계산해 "유지·주의·재검토·판단 불가"를 판정 옆에 보여 줍니다. 판정은 바꾸지 않고 `review_history` 에 따로 기록합니다. `make review C="007340"` 또는 `C=--buy`. LLM 사용 한도를 씁니다.

필요한 항목은 `market-data-hub` 가 저장해 둔 공시에서 읽습니다. 읽는 항목이 늘면 `make reparse` (내려받기 없음). 순차입금은 장기 투자증권을 빼지 않으며, 차입금 계정을 알 수 없는 회사는 비워 둡니다.

## 배당과 외국인 매매

`analyze.py` 다음에 `dividend.py` 가 회사마다 계산하고, 화면은 따로 있습니다. 기준은 [docs/dividend_basis.md](docs/dividend_basis.md) 와 `dividend_rules.json`. BUY·SELL 판정은 바꾸지 않습니다.

| 화면 | 내용 |
|---|---|
| `dividend_safety.html` | 배당성향·이자보상배율·감소 이력으로 본 안전성 |
| `dividend_stocks.html` | Kanchi 방식의 배당주 선별과 참고 목록 |
| `dividend_watch.html` | 보유 중 다시 따져볼 곳(정상·주의·재검토)과 상태 변화. 보유 종목은 `data/holdings.txt` |
| `dividend_timing.html` | 수익률이 5년 평균보다 0.5%p 이상 높은 곳 |
| `foreign.html` | 외국인 연속 매매와 매수·매도 검토 (강도·거래량·기관·추세·기업 상태, [docs/foreign_flow.md](docs/foreign_flow.md)) |
| `search.html` | 선택 상자 31개로 거르는 종목 검색. 값마다 설명이 있고 고른 상태가 주소에 남음 |

주당 배당 이력은 market-data-hub 가 받아 보관합니다 (`yahoo_dividend`).

## 대상 종목

KOSPI200, 코스닥 시가총액 상위 50(`KOSDAQ50`), S&P500, NASDAQ100 (금융업 제외)과 전부터 고른 `관심` 종목. 구성이 바뀌면 `make_universe.py` 를 실행해 `universe.json` 을 다시 만듭니다(KRX 는 부르지 않음). 화면은 지수별 페이지로 나뉩니다. 읽지 못하는 보고서는 3번까지만 다시 시도합니다.

Edit `universe.json` to change the companies (`[code, name, cyclical, [groups]]`). Financial companies are not supported.
Prices come from Yahoo Finance through yfinance (unofficial). Data files are not committed.

웹: `reports/finance_web` 을 개인 웹 서버가 `/finance/` 로 보여 줍니다. 조사 기록: `docs/`.

## License

[Apache License 2.0](LICENSE)
