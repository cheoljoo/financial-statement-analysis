# 한·미 기업 공시·분석 오픈소스 검토 (2026-11-30)

## 0. 전체 요약

| 저장소 | 시장 | 유형 | 가져올 만한 것 | 효과 | 라이선스 | 필요한 것 | 판정 |
|---|---|---|---|---|---|---|---|
| [edgartools](https://github.com/dgunning/edgartools) | 미국 | 라이브러리 + MCP | 분기 재무, TTM, 내부자·13F, MCP | SEC 파싱을 직접 만들지 않아도 됨 | MIT | `EDGAR_IDENTITY`, Python 3.11+ | **도입 1순위** |
| [korean-dart-mcp](https://github.com/chrisryugj/korean-dart-mcp) | 한국 | MCP 서버 | 공시 검색·원문, 재무, 이상 징후, 내부자 | Claude에게 말로 DART 조회 | MIT | `DART_API_KEY`, Node 20.19+ | **도입 1순위** |
| [dart-fss](https://github.com/josw123/dart-fss) | 한국 | 라이브러리 | 여러 해·분기 재무 병합, 누적/3개월 선택 | 과거 시계열 일괄 수집 | MIT | `DART_API_KEY`, Python 3.10+ | 필요할 때 |
| [OpenDartReader](https://github.com/FinanceData/OpenDartReader) | 한국 | 라이브러리 + CLI | 공시 목록, 첨부파일, 단순 조회 | 짧은 스크립트·cron에 적합 | MIT | `DART_API_KEY`, Python 3.13+ | 필요할 때 |
| [dartlab](https://github.com/eddmpython/dartlab) | 한·미 (일본 코드 일부) | 플랫폼 + MCP | 한·미 같은 형식 비교, 이익의 질·가치평가 | 비교·스캔을 바로 사용 | Apache-2.0 | Python 3.12+ | **별도 환경에서 평가** |
| [dexter-with-korea](https://github.com/0xSHKWON/dexter-with-korea) | 한국 중심 | 에이전트 앱 | 한국 특화 분석 절차(SKILL.md) | 분석 체크리스트 확보 | MIT | LLM key 등 | 절차만 참고 |
| [ai-equity-research-agent](https://github.com/hsh2578/ai-equity-research-agent) | 한·미 | Claude Code 리포트 생성 | 숫자 검증 방식, 분기 계산 주의점 | 틀린 숫자 감소 | **없음** | DART, KIS | 아이디어만 |
| [custom-stock-analyst](https://github.com/Haweee47/custom-stock-analyst) | 한·미·일·중 | Streamlit 서비스 | 리포트 숫자 대조 방식, 호출 상한 | 환각·비용 통제 | **없음** | DART, Gemini | 아이디어만 |
| [FinRobot](https://github.com/AI4Finance-Foundation/FinRobot) | 미국 중심 | 대형 플랫폼 | 리포트 구성, 결과 검증 설계 | 참고 사례 | Apache-2.0 (상표 정책 별도) | FMP, LLM key 등 | 도입 비권장 |

**한 줄 결론:** 데이터는 `edgartools`(미국) + DART(한국)로 받고, 분석 절차는 가지고 있는 `stock_skills`에 **분기 기능과 숫자 검증**을 더하는 것이 가장 효과가 큽니다.

> 확인 범위: 저장소를 내려받아 파일 구조, README, 일부 소스를 읽었습니다. **설치·실행은 하지 않았습니다.** "효과"와 "판정"은 이를 근거로 한 의견입니다.

## 1. 지금 가진 것

| 항목 | 상태 |
|---|---|
| DART key | 삼성전자 분기 조회 확인 |
| SEC 접속 | AAPL companyfacts 조회 확인 |
| FMP 무료 key | AAPL 분기 재무 확인, 종목 제한 있음 |
| `stock_skills` | 한·미 종합 리포트 스킬과 `kr_dart_fetch.py`, `us_edgar_fetch.py` 보유 |
| 웹 게시 | `webserver`의 `/trading/` |

**빈틈:** `kr_dart_fetch.py`의 재무 수집은 사업보고서(연간)만 요청하고, `extract_financials.py`는 `10-K`만 골라냅니다. 즉 **분기 재무 추이가 빠져 있습니다.**

## 2. 저장소별 분석

### 2.1 edgartools (미국)
- 확인한 구성: `edgar/ttm`(최근 4분기 합산), `edgar/xbrl`, `edgar/standardization`, `edgar/thirteenf`, `edgar/ownership`, `edgar/ai/mcp`, `edgar/ai/skills`.
- MCP 도구: `edgar_company`, `edgar_compare`, `edgar_trends`, `edgar_filing`, `edgar_read`, `edgar_notes`, `edgar_ownership`, `edgar_search`, `edgar_text_search`, `edgar_screen`, `edgar_monitor` 등.
- README 기준: `income_statement(period="quarterly")`는 4분기를 10-K에서 계산해 줍니다.
- **장점:** 직접 계산해야 하는 4분기, 계정 이름 차이를 처리합니다.
- **주의:** 의존성이 많습니다. 표준화 결과는 원문 값과 대조하세요.

### 2.2 korean-dart-mcp (한국)
- 도구: `search_disclosures`, `download_document`(원문→마크다운), `get_financials`, `get_xbrl`, `get_shareholders`, `insider_signal`(내부자 매매 묶음), `disclosure_anomaly`(정정공시·감사인 교체·감사의견·자본 스트레스 점수), `buffett_quality_snapshot`(ROE·부채·성장률 비교) 등. README 기준 15개 도구.
- 고유번호를 `~/.korean-dart-mcp/`에 SQLite로 캐시합니다.
- **장점:** 코드 없이 "최근 정정공시 보여줘" 같은 질문이 가능합니다.
- **주의:** 대량 시계열 수집·백테스트에는 라이브러리가 낫습니다. 점수는 참고 지표입니다.

### 2.3 dart-fss (한국)
- 구성: `dart_fss/api/finance`(단일·다중·전체 계정, XBRL), `api/shareholder`, `api/issue`(증자·합병 등 주요사항), `fs`(재무제표 추출).
- README 기준: 연간/반기/분기, 연결/별도, 누적/3개월 선택, 여러 보고서를 하나의 표로 병합, 2012년 이후 XBRL.
- **주의:** 의존성이 무겁고(`arelle`, `pandas`), DART 웹 접속에 `fake-useragent`를 사용합니다. OpenAPI만으로 충분하면 필요 없습니다.

### 2.4 OpenDartReader (한국)
- 메서드: `list`, `finstate`, `finstate_all`, `finstate_xml`, `report`, `event`, `major_shareholders`, `document`, `attach_files` 등. `dart` CLI 제공.
- **장점:** 작고 읽기 쉽습니다.
- **주의:** 분기 3개월 값 계산, 누적 처리는 직접 해야 합니다.

### 2.5 dartlab (한·미)
- 구성: `providers/dart`, `providers/edgar`, `analysis/financial`(이익의 질, 안정성, 배분, 가치평가), `scan`, `credit`, `macro`, `mcp`.
- README 기준: API key 없이 HuggingFace의 사전 구축 데이터를 내려받아 캐시합니다.
- **장점:** 한·미를 같은 `Company` 형식으로 다루고 전 종목 스캔이 가능합니다.
- **주의:** 데이터가 **제3자가 가공한 사본**이라 원문 대조와 최신성 확인이 필요합니다. 규모가 크고(파이썬 파일 3,000개 이상) 빠르게 바뀝니다.

### 2.6 dexter-with-korea (한국 중심 에이전트)
- TypeScript 앱. `tools/finance-kr`에 재무, 내부자, 대량보유, 외국인 지분, 공매도, 국민연금, 금리 도구가 있습니다.
- `skills`: `kr-earnings-quality`, `kr-sotp-holdco`(지주사), `kr-spinoff`(분할), `kr-shareholder-return`(주주환원), `kr-relative-valuation`, `dcf`.
- 미국 데이터 도구는 `api.financialdatasets.ai`와 별도 key를 사용합니다.
- **가져올 것:** SKILL.md의 분석 절차. 예: 영업현금흐름÷순이익, 지배·비지배 순이익 괴리, 연결·별도 비교.
- **주의:** 절차가 앱 전용 도구 이름을 부르므로 수집 부분은 바꿔야 합니다. MIT 고지를 남기세요.

### 2.7 ai-equity-research-agent (한·미 리포트)
- `/research` 명령, 역할별 서브에이전트(강세·약세·비평), `verify_numbers.py`, `verify_facts.py`, `preflight_check.py`, `dart_quarterly.py`, `sec_edgar.py`, `dcf_calculator.py`, `nav_calculator.py`.
- `dart_quarterly.py` 설명: 작성자가 분기 영업이익을 잘못 쓴 사례와 4분기 역산·합계 검산 방식을 기록해 두었습니다.
- **가져올 것:** "작성 후 원본과 숫자 대조", "작성자와 분리된 비평" 방식.
- **주의:** **라이선스가 없어 코드를 복사하지 말고 방식만 참고**하세요. 일부 스크립트는 작성자 PC 경로를 참조합니다(README). `.claude/hooks`가 있으므로 Claude Code로 열기 전에 내용을 읽으세요.

### 2.8 custom-stock-analyst (4개국 리포트 서비스)
- `analysis/verify.py`: 리포트의 금액·비율을 원본에서 나올 수 있는 값과 대조하고 없는 숫자를 "출처 미확인"으로 표시합니다(허용 오차 금액 1.5%, 비율 0.15%p).
- `analysis/usage_limit.py`: 하루 LLM 생성 건수 제한.
- 해외 데이터는 네이버 API라 공시 원문이 없고 일부 지표를 계산할 수 없습니다.
- **가져올 것:** 숫자 대조 아이디어. 라이선스가 없으므로 직접 구현합니다.

### 2.9 FinRobot (미국 중심)
- `finrobot_equity`(V1 웹앱), `finrobot_desktop`(V2), `finrobot_autogen`.
- README 기준: FMP, Finnhub, yfinance, SEC EDGAR 등 다중 데이터 공급자와 분석 절차 모음.
- **판정:** 현재 목적에는 크고 설정할 key가 많습니다. 샘플 리포트의 구성만 참고하세요.

## 3. 무엇을 어디에 도입할까

| 순서 | 가져올 기능 | 출처 | 넣을 곳 | 좋아지는 점 | 작업량(추정) |
|---|---|---|---|---|---|
| 1 | 분기 재무 8개 분기 + 4분기 계산 + 합계 검산 | DART OpenAPI (방식 참고: ai-equity) | `stock_skills/kr_dart_fetch.py` | 최근 실적 방향이 보임 | 작음 |
| 2 | 미국 분기 값 (10-Q 포함, 4분기 계산) | SEC companyfacts 직접 또는 edgartools | `stock_skills/extract_financials.py` | 한·미 같은 기준 비교 | 작음~중간 |
| 3 | 리포트 숫자 자동 대조 | custom-stock-analyst, ai-equity (아이디어) | `stock_skills` 리포트 마지막 단계 | 조/억 오독, 기간 착오 발견 | 중간 |
| 4 | DART 대화형 조회 | korean-dart-mcp | Claude Code MCP | 공시 원문·정정공시 확인 | 설정만 |
| 5 | SEC 대화형 조회 | edgartools MCP | Claude Code MCP | 10-K 항목, 내부자 거래 확인 | 설정만 |
| 6 | 한국 특화 점검 절차 | dexter-with-korea skills | `~/.claude/skills`의 새 스킬 | 이익의 질·지주사·분할 점검 | 중간 |
| 7 | 전 종목 스캔 | dartlab | 별도 venv | 후보 발굴 | 평가 후 결정 |

`claude-trading-skills`는 다른 사람의 저장소 clone이므로 **직접 고치지 않는 것**을 권합니다. 업데이트를 받을 때 충돌합니다. 추가 기능은 `stock_skills`에 두세요.

## 4. 활용 방법

### 4.1 분기 실적 점검 (가장 먼저)
1. 관심 종목 목록을 정합니다.
2. 한국은 DART, 미국은 SEC에서 최근 8개 분기를 받습니다.
3. 전년 동기 대비 매출·영업이익·영업이익률을 계산합니다.
4. `/trading/`에 표로 올립니다.
5. 공시 마감 시기에 맞춰 cron으로 갱신합니다.

### 4.2 한 종목 심층 분석
`stock_skills` 종합 리포트 → MCP로 정정공시·내부자 거래 확인 → 숫자 대조 → 게시.

### 4.3 시장 상황과 결합
`claude-trading-skills`의 시장 점검(Market Breadth, Uptrend)으로 **살 때인지** 보고, 공시 분석으로 **무엇을** 볼지 정합니다.

### 4.4 설치 예시 (README 기준, 실행해 보지 않음)

```bash
source ~/.config/trading-skills/keys.env
# 미국
claude mcp add edgartools -e EDGAR_IDENTITY="$EDGAR_IDENTITY" -- uvx --from "edgartools[ai]" edgartools-mcp
# 한국: 설치·설정 방법은 korean-dart-mcp README 를 따르세요.
```

`claude mcp add`의 `-e` 값은 설정 파일에 저장됩니다. 저장소 안의 설정 파일을 commit하지 마세요.

## 5. 데이터 주의점

- **DART:** `thstrm_amount`는 해당 분기 3개월, `thstrm_add_amount`는 누적입니다. 사업보고서는 연간 값입니다. 4분기 = 연간 − 3분기 누적.
- **SEC:** 4분기 10-Q는 없습니다. 연간에서 앞 3개 분기를 뺍니다. 회사 회계연도가 달력과 다를 수 있습니다(AAPL은 9월 결산).
- 연결과 별도를 섞지 않습니다.
- 백테스트에는 분기 말일이 아니라 공시일을 씁니다.
- 정정공시로 과거 값이 바뀔 수 있습니다.

## 6. 검산 기준값 (2026-11-30 직접 조회)

새 도구를 도입하면 아래 값과 맞는지 먼저 확인하세요.

| 회사 | 기간 | 매출 | 영업이익 |
|---|---|---|---|
| 삼성전자(연결) | 2025 연간 | 333,605,938 백만원 | 43,601,051 백만원 |
| 삼성전자(연결) | 2026 Q1 | 133,873,444 백만원 | 57,232,797 백만원 |
| 삼성전자(연결) | 2026 Q2 | 171,499,470 백만원 | 89,492,412 백만원 |
| 삼성전자(연결) | 2026 Q3 | 195,253,209 백만원 | 107,440,482 백만원 |
| AAPL | 2025-12-27 종료 분기 | $143,756M | $50,852M |
| AAPL | 2026-03-28 종료 분기 | $111,184M | $35,885M |
| AAPL | 2026-06-27 종료 분기 | $109,417M | $35,695M |

## 7. 도입 전 보안 점검

- 외부 코드는 별도 venv에서, 필요한 key만 환경변수로 주고 실행합니다.
- 이 프로젝트에 필요 없는 비밀값이 있는 환경에서 실행하지 않습니다.
- 실계좌 key를 넣지 않습니다.
- 버전을 고정하고 업데이트 때 변경 내용을 확인합니다.
