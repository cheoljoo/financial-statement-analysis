# 추세와 방향성: 근거와 이 프로젝트의 적용 (2026-12-01 조사)

"추세가 중요하다"는 말을 **무엇의 추세인가**로 나눠 확인했다. 아래 연구 결과는 대부분 미국 등 과거 자료의 평균적인 관계이며, 개별 종목의 앞날을 맞히는 것이 아니다.

## 사업(이익·수익성)의 추세

| 연구 | 확인한 내용 | 확인 수준 |
|---|---|---|
| [Novy-Marx, Fundamentally, Momentum is Fundamental Momentum (NBER w20984)](https://www.nber.org/papers/w20984) | 이익 모멘텀이 주가 모멘텀의 성과를 설명한다. 과거 주가만으로는 따로 예측력이 없다 | 초록 확인 |
| Akbas, Jiang, Koch, The Trend in Firm Profitability and the Cross-Section of Stock Returns (The Accounting Review, 2017) | 매출총이익률(÷자산)의 8개 분기 추세는 수준·이익 모멘텀과 별개의 예측 정보가 있다 | 2차 요약만 확인 ([Alpha Architect](https://alphaarchitect.com/2015/01/predict-stock-returns-using-the-trend-of-profitability/)) |
| [Novy-Marx, The Gross Profitability Premium (NBER w15940)](https://www.nber.org/papers/w15940) | 매출총이익 ÷ 자산이 높은 회사의 평균 수익률이 높다 | 초록 확인 |
| [Chan, Karceski, Lakonishok, The Level and Persistence of Growth Rates (NBER w8282)](https://www.nber.org/papers/w8282) | **장기 이익 성장은 우연 이상으로 이어지지 않는다.** 높은 성장이 오래간다고 본 가치평가는 근거가 약하다 | 초록 확인 |

## 주가의 추세

| 연구 | 확인한 내용 | 확인 수준 |
|---|---|---|
| [Jegadeesh, Titman (NBER w7159)](https://www.nber.org/papers/w7159) | 3~12개월 상승 종목이 더 오르는 모멘텀이 1990년대에도 이어졌고, 4~5년 뒤에는 되돌림이 있다 | 초록 확인 |
| [Moskowitz, Ooi, Pedersen, Time Series Momentum (JFE 2012)](https://econpapers.repec.org/RePEc:eee:jfinec:v:104:y:2012:i:2:p:228-250) | 선물 58종에서 1~12개월 수익의 지속. 개별 주식 연구는 아니다 | 초록 확인 |
| [Huang 외, Time series momentum: Is it there? (JFE 2020)](https://econpapers.repec.org/RePEc:eee:jfinec:v:135:y:2020:i:3:p:774-794) | **반론:** 자산별로 보면 위 현상의 증거가 약하다 | 초록 확인 |
| [Daniel, Moskowitz, Momentum Crashes (NBER w20439)](https://www.nber.org/papers/w20439) | 모멘텀은 급락 뒤 변동성이 큰 반등장에서 크게, 연달아 손실이 난다 | 초록 확인 |
| [Sullivan, Timmermann, White (LSE)](https://econpapers.repec.org/RePEc:ehl:lserod:119144) | 이동평균 등 기술적 규칙은 많이 시험해 고른 편향을 걷어내면 이후 기간에서 우위가 확인되지 않는 경우가 있다 | 초록과 검색 요약 |
| 한국 시장 ([예: Emerging Markets Finance and Trade 2022](https://econpapers.repec.org/RePEc:mes:emfitr:v:58:y:2022:i:11:p:3177-3190)) | 전체 상장 종목에서는 모멘텀이 약하거나 없고, 대형주·특정 기간에서 보고된다 | 검색 요약만 |

차트에 손으로 긋는 "추세선"의 예측력을 보인 학술 근거는 이번 검색에서 찾지 못했다.

## 적용

| 화면 항목 | 계산 | 쓰는 법 |
|---|---|---|
| 수익성 추세 | 분기 매출총이익 ÷ 자산 8개 분기 기울기, 분기별 계절 효과 제거, 오차의 2배를 넘을 때만 상승·하락 | 가장 먼저 본다 (Akbas 와 같은 방향, 식은 단순화) |
| 이익 서프라이즈 | 전년 동기 대비 순이익 증감 ÷ 최근 8번 증감의 표준편차 | 이익 모멘텀 |
| 12-1개월 수익률 | 최근 한 달을 뺀 1년 수익률 | 가격 모멘텀, 한국은 약하게 본다 |
| 이동평균·1년 회귀선·R² | 최근 2년 주가 | 방향을 눈으로 보는 용도, 매매 근거 아님 |

추세 항목은 판정(살 만한 후보 등)을 바꾸지 않는다. 이 프로젝트의 자료로 백테스트하지 않았다.
