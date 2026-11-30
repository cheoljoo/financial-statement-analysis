# financial-statement-analysis

DART와 SEC EDGAR의 재무제표를 수집해 주요 재무비율을 계산하고 국내외 기업을 비교 분석하는 프로젝트입니다.

## 사용

자료 수집·캐시는 비공개 프로젝트 `~/market-data-hub` 가 담당합니다(없으면 `collect.py` 가 실행되지 않습니다). 키는 hub 가 env 파일에서 직접 읽습니다.

주가만 갱신: `uv run --no-project --with yfinance python ./collect.py --price-only` 후 `analyze.py`, `build_web.py`. 화면의 주가는 `close_raw`(실제 종가, 분할 반영), 추세 지표는 `price`(배당 조정)를 씁니다.

Korean (DART) and US (SEC EDGAR) company financials -> SQLite (`data/finance.db`) -> static pages (`reports/finance_web`).

```bash
source ~/.config/trading-skills/keys.env   # DART_API_KEY, EDGAR_IDENTITY
./update.sh --refresh       # without --refresh cached API responses are reused
python3 -m unittest discover -s tests
```

## cron

`./cron.sh` (매일 06:00) 는 DART·SEC 공시 목록을 확인해 새 보고서가 있는 회사만 재무·공시를 다시 받습니다. 그때는 전 회사 주가도 갱신하고 화면을 다시 만듭니다. 새 보고서가 없으면 아무것도 바꾸지 않으므로 **화면의 주가는 마지막으로 처리한 날의 것**입니다. 시장 폭·상승 비율 보고서는 `update.sh` 만 갱신합니다. 처리한 보고서는 `finance.db` 의 `report_seen` 에 기록하며, 접수 2일 이내 보고서는 수치가 늦게 올라올 수 있어 다음 날 한 번 더 처리합니다. 로그: `data/cron.log`.

DART 하루 한도(hub 가 셈, 기본 18,000회)가 100회 미만으로 남으면 그 뒤의 한국 회사는 이전 자료를 그대로 두고 다음 실행에서 처리합니다. 미국(SEC)은 계속 처리합니다.

## DCF

`dcf.py` 가 회사마다 잉여현금흐름(영업현금흐름 − 설비투자)을 자기자본비용으로 할인해 추정 주주가치, 현재 가격 대비 괴리, 내재성장률(역산 DCF), 민감도 표를 계산합니다. 가정(할인율·영구성장률)은 `dcf.py` 의 `ASSUMPTIONS` 에서 시장별로 정합니다. 현금·차입금과 리스료 상환은 반영하지 않으며, DCF 결과는 판정(살 만한 후보 등)에 쓰지 않습니다.

## 추가 분석

`quality.py`: 듀폰 분해, 발생액 비율, 매출채권·재고 일수, 당좌비율, 영업이익률 변화, 분기 성장 가속, PEG, 정상화 PER(3년 평균이익), 시장 안 순위, 상대강도, 추세 조건 7개. `claude-trading-skills` 의 방식을 참조해 새로 작성했으며 판정에는 쓰지 않습니다.

## 대상 종목

KOSPI200, 코스닥 시가총액 상위 50(`KOSDAQ50`), S&P500, NASDAQ100 (금융업 제외)과 전부터 고른 `관심` 종목. 구성이 바뀌면 `make_universe.py` 를 실행해 `universe.json` 을 다시 만듭니다(KRX 는 부르지 않음). 화면은 지수별 페이지로 나뉩니다. 읽지 못하는 보고서는 3번까지만 다시 시도합니다.

Edit `universe.json` to change the companies (`[code, name, cyclical, [groups]]`). Financial companies are not supported.
Prices come from Yahoo Finance through yfinance (unofficial). Data files are not committed.

웹: `reports/finance_web` 을 개인 웹 서버가 `/finance/` 로 보여 줍니다. 조사 기록: `docs/`.

## License

[Apache License 2.0](LICENSE)
