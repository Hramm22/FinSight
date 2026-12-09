# FinSight 1.0 — 기술 고도화 및 트러블슈팅

> 기준: 기능 개발 커밋 `ed0b1d7` · 2026-12-09 문서화\
> [프로젝트 소개](../README.md) · [시스템 아키텍처](ARCHITECTURE.md)

## 1. 고도화 목표

초기 FinSight는 뉴스와 시장 데이터를 수집하고 LLM을 통해 브리핑을 작성하는 기능 구현에 집중했다. 이후에는 기능 수를 늘리는 대신 입력과 출력의 신뢰성, Agent 실행 제어, 장애 대응, 저장 및 조회의 일관성을 개선했다. 이 문서는 최종 소스에서 확인한 구현과 개발 중 확보한 검증 기록을 연결한다. 개선 전 설명은 개발 과정의 문제를 요약한 것이며, 모든 과거 버전의 소스를 다시 실행하여 비교한 결과는 아니다.

| 문제 | 핵심 해결책 | 검증 대상 |
|---|---|---|
| 근거 없는 LLM 분석 | 출력 계약과 Guardrail | 허용 범위, 근거, 종료 상태 |
| 불필요한 Agent 실행 | 규칙 우선 Supervisor | 실행 한도, 허용 경로 |
| 반복적인 외부 수집 | 요청 단위 재사용, 제한된 병렬화 | 호출 횟수, 결과 순서 |
| 외부 API 장애 | 시간 예산과 Fallback | 재시도 가능 여부, 상태 표시 |
| 시세 및 수집 기록 불일치 | 교차 검증 | 거래일, 건수, 출처 |
| 부적절한 거래 제안 | Fail-Closed, 제안 재검증 | 허용 종목, 근거, 미실행 상태 |
| 저장 정보 누락 | 버전 있는 Metadata | 기존 행 보존, 재조회 일치 |
| 중복 생성 및 잘못된 UI 상태 | 요청 게이트, View Model | 중복 요청, 상태 해석 |
| 이메일 연동 누락 | 선택적 발송과 오류 격리 | 실제 지정 수신자, 저장 유지 |

## 2. LLM 출력 신뢰성 개선

### 문제와 원인

프롬프트에 근거 제한을 명시해도 모델이 이를 항상 준수하지는 않는다. 분석 문장만 반환하면 허용되지 않은 시장 흐름, 입력에 없는 기사, 빈 응답, 중복 근거를 구분하기 어렵고 포맷터가 잘못된 텍스트를 정상 결과로 표시할 수 있다.

### 해결 방법

Macro Agent에서 최대 12개 뉴스 제목을 준비하고 `market_flows`와 `evidence_news`의 구조를 검사한다. 흐름 이름은 허용 후보 중 하나여야 하며 같은 흐름을 중복 사용하지 못한다. 고유 뉴스가 하나면 흐름 하나만 허용하고, 두 개 이상이면 최대 세 개까지 허용한다. 흐름마다 입력 제목과 정확히 일치하는 근거 1~4개가 필요하다. 정상 종료 여부와 빈 응답을 검사한 후 안전한 보고서 문자열을 구성한다. 실패 시에는 원본 뉴스 중심의 대체 보고서를 반환한다.

Summary Agent는 기존 분석을 요약하는 역할로 제한하고 최대 220자 코멘터리 제약 및 응답 검증을 적용한다. 실제 AI 코멘터리와 전체 보고서(`final_summary`)를 구분하고, 생성 제한 시 대체 안내를 표시한다. 정량 계산은 Sector와 Interest에서 Python 코드로 처리한다.

**선택 이유:** 프롬프트만 수정하는 방식보다 검증 가능한 데이터 계약을 두면 오류를 테스트하기 쉽다. 모델을 추가로 호출하여 모든 답을 검수하는 방식은 비용과 지연을 늘릴 수 있어 규칙으로 검증 가능한 조건부터 처리했다.

**검증 및 한계:** Macro 안정화 단계에서 전체 백엔드 테스트가 105개에서 121개로 확대되었다. 최종 회귀 테스트에서도 Guardrail 관련 테스트를 포함한다. 제목 일치나 JSON 구조 검증이 기사 해석의 사실성 및 의미적 적절성을 보장하는 것은 아니다. Summary의 새로운 사실 생성 금지도 완전한 의미 검증 장치가 아니다.

관련 소스: [Macro](../app/agents/macro_agent.py), [Summary](../app/agents/summary_agent.py), [Formatter](../app/utils/formatter.py)\
관련 테스트: [Macro Guardrail](../tests/test_macro_guardrail.py), [Summary Guardrail](../tests/test_summary_guardrail.py), [Formatter](../tests/test_formatter_v2.py)

## 3. Supervisor 실행 제어

### 문제와 원인

모델에 다음 실행 노드 선택을 전적으로 맡기면 필수 분석 누락, 허용되지 않은 노드 선택, 반복 실행, 조기 종료가 발생할 수 있다. 반대로 고정 직렬 파이프라인은 실패한 분석을 조건에 따라 다시 실행하기 어렵다.

### 해결 방법

- 필수 분석은 Macro → Sector → Interest 순서로 우선 실행한다.
- 재실행 가능한 실패·누락 결과는 규칙으로 우선 처리한다. Agent 실행 한도는 Macro 2회, Sector 1회, Interest 2회다(최초 실행 포함).
- 복구할 수 없는 뉴스 수집 제한이나 Supervisor LLM 장애 상태에서는 추가 품질 평가를 생략할 수 있다.
- 그 외 품질 평가가 필요한 경로에서만 LLM을 사용하고, 허용된 선택지와 JSON 응답을 검증한다.
- `agent_attempts`, `routing_log`, `quality_feedback`을 통해 실행 횟수와 선택 이유를 관리한다. Supervisor가 `summary`를 선택하면 그래프는 Decision 단계로 이동한 뒤 최종 Summary로 이어진다.

**선택 이유:** 필수 순서와 실행 한도는 결정론적으로 처리하고 제한된 품질 판단만 LLM에 위임하는 하이브리드 방식이다. 그래프의 조건부 분기와 순환은 고정 호출 체인보다 재실행 경로를 명시적으로 표현한다.

**검증 및 한계:** 허용되지 않은 Agent 선택과 비정상 종료를 가정한 테스트에서 대체 경로가 작동했다. 실제 브리핑에서도 Macro 재실행과 Supervisor Fallback이 관측되었다. 라우팅 로그는 선택 기록이지 개별 호출 결과·소요 시간 전체를 담은 분산 추적 로그는 아니다. 그래프의 Agent 실행 횟수 제한과 SDK 호출 재시도 횟수는 별도 계층이다.

관련 소스: [Supervisor](../app/agents/supervisor_agent.py), [LangGraph](../app/graph/briefing_graph.py)\
관련 테스트: [Supervisor Guardrail](../tests/test_supervisor_guardrail.py), [Supervisor V2](../tests/test_supervisor_v2.py)

## 4. 중복 수집 및 외부 호출 비용 개선

### 문제와 원인

동일 브리핑에서 관심 종목을 시장 Watchlist 확장에 사용한 뒤 Interest Agent에서 다시 수집하면 외부 호출이 중복되고, 서로 다른 시점의 데이터가 혼합될 수 있다.

### 해결 방법

`create_briefing_data()`가 뉴스와 관심 종목을 먼저 수집한다. 관심 후보에서 최대 5개 추가 종목을 선정하고 기본 Watchlist 및 뉴스 매핑 종목과 함께 최대 15개 시장 데이터 수집에 활용한다. 최초 관심 종목 수집 결과는 `prefetched_interest`에 담아 그래프에 전달한다. Interest 노드의 최초 실행에서 재사용하고 사용 후 `None`으로 비운다. 재실행 시에는 새 데이터를 수집한다. 이 값은 일시적인 실행 상태이며 영구 Metadata에 포함하지 않는다.

일별 시세 조회는 최대 3개 워커로 병렬 실행하되 최종 후보의 정렬과 검증을 유지한다. 초기 수집 실패도 명시적인 오류 상태로 전달하여 정상 결과로 오인하지 않도록 한다.

**선택 이유:** 전역 캐시보다 요청 단위 재사용이 데이터 신선도와 요청 간 격리를 관리하기 쉽다. 무제한 병렬 호출은 외부 서버 부담을 증가시키므로 워커 수를 제한했다.

**검증 및 한계:** 재사용 여부, 재실행 시 재수집, 병렬 결과의 일관성을 테스트했다. 개발 중 시세 수집 비교에서 관측한 중앙값은 약 9.98초에서 5.65초로 감소했다(약 43.3%). 외부 네트워크 상태를 통제한 반복 벤치마크가 아니므로 일반적인 성능 보장으로 해석하지 않는다. 요청 간 공유 캐시나 전역 호출량 제한은 구현하지 않았다.

관련 소스: [서비스](../app/services/briefing_service.py), [그래프](../app/graph/briefing_graph.py), [관심 종목 수집](../app/collectors/market_interest_collector.py)\
관련 테스트: [수집 재사용](../tests/test_pipeline_interest_reuse.py), [병렬 수집](../tests/test_interest_parallel.py)

## 5. Gemini 장애 대응과 시간 예산

### 문제와 원인

외부 모델의 503·504 응답 및 긴 대기 시간으로 전체 브리핑이 지연될 수 있다. 동일 오류에 대한 무조건적인 재시도는 대기 시간과 호출 비용을 증가시킨다.

### 해결 방법

공통 `GeminiPolicy`와 `generate_content()`에서 호출 정책을 관리한다.

| Agent | 요청 timeout | 호출 단위 시간 예산 | 추가 재시도 상한 |
|---|---:|---:|---:|
| Macro | 20초 | 30초 | 1회 |
| Supervisor | 10초 | 15초 | 1회 |
| Decision | 15초 | 20초 | 1회 |
| Summary | 20초 | 25초 | 1회 |

재시도 대상 HTTP 상태는 429, 500, 502, 503, 504로 제한한다. SDK 자체 시도 설정은 1회로 두고 애플리케이션 계층에서 재시도를 관리한다. 남은 시간에 따라 timeout을 줄이고 최소 요청 가능 시간 10초를 확보하지 못하면 추가 호출을 중단한다. 예산 초과 후 도착한 응답도 거부한다. 클라이언트 초기화와 종료를 고려하고 오류 종류 및 소요 시간을 로그에 기록한다.

Macro와 Summary는 대체 보고서·안내를 사용하고, Supervisor는 규칙 기반 종료 경로를 사용한다. Decision은 안전한 판단으로 제한된다. 분석 실패를 성공으로 바꾸지 않는다.

**선택 이유:** 일시적 장애에는 제한적인 재시도가 유용하지만 잘못된 인증이나 요청을 반복하는 것은 부적절하다. 각 역할의 허용 시간을 분리하면 외부 지연의 영향을 줄일 수 있다.

**검증 및 한계:** 시간 예산 부족 시 재호출 차단, 늦은 응답 거절, 재시도 불가 상태, 클라이언트 초기화 시간 소비 등을 Mock으로 검증했다. 실제 503·504 장애에서도 브리핑 저장과 HTTP 201 응답이 확인됐다. 개발 중 전체 POST 소요 시간이 115.70초, 60.06초, 31.33초로 관측된 실행 사례가 있으나 입력 및 외부 장애 조건이 동일하지 않으므로 인과적인 개선율이나 SLA로 제시하지 않는다. 호출 예산은 전체 그래프의 강제 종료 시간이나 서버의 전역 deadline이 아니다.

관련 소스: [Gemini Client](../app/utils/gemini_client.py)\
관련 테스트: [시간 예산](../tests/test_gemini_budget.py), [호출 정책](../tests/test_gemini_client.py), [Summary Fallback](../tests/test_summary_fallback.py)

## 6. 데이터 정합성 개선

### 문제와 원인

시장 데이터의 일부 수집 실패, 거래일 혼합, 시세 출처 불일치, 잘못된 숫자, 종목 코드 형식 차이가 분석 결과와 투자 판단에 영향을 준다. 누락 데이터를 0으로 대체하면 실제 값처럼 표시될 수 있다.

### 해결 방법

- 뉴스: 연합뉴스 경제·산업·증권 RSS를 각각 최대 10건 수집하고 중복 제거 및 관련도 정렬 후 최대 12건 선택한다. 연결·읽기 timeout은 각각 3초·10초로 설정한다. 수집 기록과 뉴스 스냅샷을 검증한다.
- 시장: PyKRX 기반 가격 및 기간 수익률과 거래일 정보를 검증한다. 요청·성공·실패 건수와 데이터 목록의 일치를 검사한다.
- 관심 종목: Npay 일별 시세 출처와 거래일, 기준가, 등락 금액·등락률 방향을 검증한다. 시세가 없으면 정상 시세를 만들어내지 않는다.
- 종목 코드: 공통 검증 함수 `valid_ticker()`로 기존 숫자 코드와 `0126Z0` 같은 지원 범위의 혼합 코드를 처리한다. 모든 증권 식별자 규격을 지원한다는 의미는 아니다.
- Sector: 모멘텀은 1개월×0.5 + 3개월×0.3 + 1년×0.2로 계산한다. 약세와 주의 관찰 조건을 우선 적용한다.
- Interest: 관심도는 뉴스 언급 수×30 + 양의 등락률×0.5로 계산한다. 등락률 누락과 음의 등락률을 구분하여 저장하며, 점수는 투자 수익률 예측치가 아니다.

교차 검증에서는 수집 상태, 원본 수집 기록, Macro·Sector의 참조 기록, Interest 후보 재구성 결과, 거래일 일치 및 필수 Agent 성공 상태를 함께 확인한다. 시장·관심 거래일의 유효 범위는 코드에서 최대 7일로 제한한다. 문제가 하나라도 있으면 `cross_collection.status`를 `error`로 기록한다.

**선택 이유:** 서로 다른 공급자의 값을 무조건 합치는 대신 각 데이터의 출처와 거래일을 명시하여 비교 가능한 조건을 확보했다.

**검증 및 한계:** 실제 실행에서 뉴스 12개, 시장 종목 10개 및 관심 후보 31개를 수집한 사례가 있으며, 필수 Macro 실패 시 교차 검증은 오류로 유지됐다. 혼합 코드 19개 검사 사례와 일별 시세 검증 기록도 확보했다. 이는 제한된 수집 사례이지 시장 전체 커버리지나 금융 데이터 공급자의 정확성 보장은 아니다. KRX 인증 미설정 경고와 외부 데이터 의존성은 남아 있다.

관련 소스: [뉴스](../app/collectors/news_collector.py), [시장](../app/collectors/market_collector.py), [일별 시세](../app/utils/daily_quote.py), [교차 검증](../app/utils/cross_collection.py), [모멘텀](../app/utils/momentum.py), [관심도](../app/utils/interest_score.py), [종목 코드](../app/utils/ticker.py)\
관련 테스트: [교차 검증](../tests/test_cross_collection.py), [시장 수집](../tests/test_market_collection.py), [뉴스 수집](../tests/test_news_collection.py), [일별 시세](../tests/test_daily_quote.py), [종목 코드](../tests/test_ticker_compatibility.py)

## 7. 투자 판단의 Fail-Closed 설계

### 문제와 원인

분석 실패 또는 불일치 상태에서 모델의 투자 제안을 그대로 수용하면 입력에 없는 종목이나 근거가 사용될 수 있다.

### 해결 방법

Decision의 행동을 `HOLD`, `RESEARCH`, `PROPOSE_TRADE`, `NO_ACTION`으로 제한한다. 필수 분석 및 교차 검증이 불완전하면 거래 제안을 허용하지 않는다. 제안의 종목 코드, 매수·매도 방향, 근거와 원본 후보의 일치 여부를 검사하고 Proposal 노드에서 다시 검증한다. 유효한 제안은 `awaiting_approval`, `quantity: null`, `executed: false`로 기록한다. `RESEARCH`는 저장된 입력 건수 확인이며 신규 외부 조사는 수행하지 않는다.

**선택 이유:** 모델의 자연어 판단과 실행 권한을 분리했다. 오류가 있으면 행동을 제한하는 Fail-Closed 정책은 가능한 행동을 최대화하는 정책보다 안전하다.

**검증 및 한계:** 실제 Macro Fallback 사례에서 `NO_ACTION` 및 제안 없음이 확인되었다. 매도 제안도 승인 대기 상태로 표현하는 테스트를 포함한다. 현재는 제안 기록만 지원하며 승인 API, 계좌·잔고, 주문 실행, 승인 이후 재검증은 구현하지 않았다. 수익성 및 투자 전략 성능을 검증한 것은 아니다.

관련 소스: [Decision](../app/agents/decision_agent.py), [그래프](../app/graph/briefing_graph.py)\
관련 테스트: [Decision Guardrail](../tests/test_decision_guardrail.py), [Decision V12](../tests/test_decision_v12.py)

## 8. API·DB 저장 일관성과 하위 호환성

### 문제와 원인

초기 저장 구조는 분석 문자열 중심이어서 Agent 상태, 구조화 분석, 라우팅 경로와 판단 근거를 재조회할 때 잃을 수 있었다. API와 CLI가 서로 다른 저장 경로를 사용하면 변경 시 동작이 달라질 위험도 있다.

### 해결 방법

공통 `analyze_briefing_data()` 및 `persist_briefing()`을 사용하고, `build_briefing_payload()`로 데이터 경계를 명시한다. 저장할 Metadata는 23개 허용 필드 중 실제 존재하는 값만 복사한다. 임시 실행 상태는 제외한다.

```json
{"version": 1, "data": {"agent_status": {"macro": "fallback"}}}
```

위 예시는 저장 봉투(envelope)의 일부만 보여준다. `version`은 Metadata 형식의 버전이며 `data`는 분석 및 수집 부가정보다. SQLite 스키마 버전(`PRAGMA user_version`)과는 별개다. 스키마 0에서 1로 이동할 때 nullable TEXT 컬럼 `analysis_metadata`를 추가하고 기존 행의 NULL은 빈 Metadata로 읽는다. 지원하지 않는 버전은 조용히 무시하지 않는다.

저장 시 JSON 직렬화에서 NaN·Infinity를 거부하고 조회 시 중복 키 및 비유한 숫자, 잘못된 객체 목록을 거부한다. 저장 실패는 rollback하며 DB 경로는 프로젝트 루트 기준으로 고정한다. 공개 응답은 지정된 진단 필드를 마스킹하고 일부 분석 문자열의 진단 메시지도 제거한다. 원본 뉴스·시세·거래 근거 자체를 임의로 바꾸지는 않는다.

**선택 이유:** 모든 분석 필드를 개별 컬럼으로 추가하는 대신 기존 스키마를 유지하면서 변화하는 부가정보를 하나의 버전 있는 JSON 필드로 관리했다. 관계형 검색 및 인덱싱이 중요해지면 별도 테이블로 정규화하는 대안이 있다.

**검증 및 한계:** 기존 브리핑 8개가 존재했던 마이그레이션 과정 이후 최종 브리핑 ID 1~15 조회가 성공했다. 서버 재시작 전후 이력, 최신 및 전체 상세 응답을 동일한 JSON 직렬화 방식으로 비교했으며 SHA-256 값도 일치했다. 이는 공개 API 응답에 대한 영속성 검증이지 DB 파일 전체의 바이트 비교나 모든 과거 값의 역사적 동일성을 입증하는 것은 아니다. 진단 마스킹은 범용 비밀정보 탐지기가 아니며, 현재는 SQLite 기반 로컬 실행 범위다.

관련 소스: [Payload](../app/utils/briefing_payload.py), [Metadata](../app/db/briefing_metadata.py), [Migration](../app/db/migrations.py), [Repository](../app/db/briefing_repository.py), [공개 응답](../app/utils/public_briefing.py), [API](../app/api/briefing.py)\
관련 테스트: [영속성](../tests/test_briefing_persistence.py), [데이터 무결성](../tests/test_briefing_integrity.py), [리팩터링](../tests/test_briefing_refactor.py)

## 9. Frontend 상태 신뢰성과 중복 요청 제어

### 문제와 원인

네트워크 응답을 바로 렌더링하면 구형 데이터의 없는 상태를 성공으로 표시하거나 수익률을 당일 등락률로 혼동할 수 있다. POST 요청 시간 초과가 서버 작업 취소를 보장하지 않는 상황에서 자동 재시도하면 브리핑이 중복 저장될 수 있다.

### 해결 방법

API Client, Adapter, View Model을 분리한다. 수집·Agent·요약 상태를 실제 응답으로부터 계산하고, 잘못되거나 누락된 데이터는 확인 불가 상태로 표시한다. 최신 브리핑 여부는 조회 경로가 아니라 최신 ID와 한국 기준 날짜를 사용한다. 라우팅 출처와 최종 분석 결과를 분리하여 표시한다.

`BriefingOperationGate`는 동기적으로 활성 요청을 기록하고 읽기·쓰기 중첩을 차단한다. 동일 화면의 생성 결과가 불확실하면 추가 생성은 제한하되 조회를 허용한다. 이전 요청 완료가 새 요청의 잠금을 해제하지 않도록 컨트롤러의 동일성을 확인한다. POST 자동 재시도는 하지 않는다. 생성 중에는 기존 브리핑을 유지하고 진행률을 임의로 만들지 않는다.

**선택 이유:** UI와 데이터 해석을 분리하면 DOM 없이도 순수 함수 및 요청 제어를 테스트할 수 있다. 서버 작업의 불확실성을 사용자에게 숨기지 않는다.

**검증 및 한계:** 최종 Frontend 테스트 60개에는 API 응답 검증, 상태 표시, 요청 중복 차단, 날짜 경계, 이메일 요청 테스트가 포함된다. ESLint, TypeScript, Production Build 및 사용자 모바일·태블릿 검수도 통과했다. 요청 게이트는 현재 페이지 인스턴스 범위이며 서버 측 idempotency, 다중 탭 또는 새로고침 후 중복 방지, 서버 작업 취소를 보장하지 않는다.

관련 소스: [API Client](../frontend/src/lib/briefing-api.ts), [Adapter](../frontend/src/lib/briefing-adapter.ts), [View Model](../frontend/src/lib/briefing-view.ts), [요청 게이트](../frontend/src/lib/briefing-operation.ts), [날짜·상태](../frontend/src/lib/briefing-presentation.ts)\
관련 테스트: [API](../frontend/tests/briefing-api.test.mjs), [요청 제어](../frontend/tests/briefing-operation.test.mjs), [표시 상태](../frontend/tests/briefing-presentation.test.mjs)

## 10. 이메일 연동 누락과 오류 격리

### 문제와 원인

CLI에는 이메일 호출이 존재했지만 웹 생성 API는 브리핑 저장 이후 즉시 응답했다. SMTP 모듈이 정상이어도 웹에서는 발송되지 않았다. 또한 기존 수신자가 발신자와 동일한 주소로 고정되어 있었다.

### 해결 방법

기존 POST 무본문 요청을 유지하면서 선택적인 `recipient_email`을 받는다. 입력 주소는 생성 이전에 검증한다. 발신 SMTP 인증 정보는 환경 변수에서 읽고 수신자와 분리한다. DB commit 성공 이후 공개 응답 기반으로 이메일 본문을 구성하고 요청된 경우에만 SMTP를 호출한다. TLS 및 15초 소켓 timeout을 적용하며 자동 재발송은 하지 않는다.

발송 성공 시 POST 응답에 `email_delivery: submitted`, 예외 시 `unconfirmed`를 반환한다. 미요청인 경우 기존 API 응답에는 해당 필드가 없으며 프론트엔드가 `not_requested`로 해석한다. 수신 주소나 발송 상태는 브리핑 Metadata에 영구 저장하지 않는다. SMTP 오류가 발생해도 이미 저장된 브리핑과 HTTP 201 성공 응답을 유지한다.

**선택 이유:** DB 트랜잭션과 외부 전달 작업의 실패 경계를 분리했다. DB 저장과 SMTP 발송을 하나의 원자적 트랜잭션으로 만들 수 없으므로, 핵심 결과 보존을 우선하고 전달 여부의 불확실성을 표현한다.

**실제 트러블슈팅:** SMTP 단독 발송과 지정 수신자 테스트는 성공했지만 웹에서는 발송 결과 미확인이 표시되었다. 실행 중이던 Uvicorn에 자동 reload가 없음을 확인하고 서버 재시작 및 Swagger의 요청 스키마를 확인했다. 이후 웹에서 발송 요청 수락 안내 및 실제 지정 이메일 수신을 확인했다. 이전 프로세스가 원인이었을 가능성이 높으나 별도의 프로세스 내부 계측으로 확증한 것은 아니다.

**검증 및 한계:** Backend 7개와 Frontend 4개 테스트 추가 후 전체 519개가 통과했다. 저장 실패 시 발송 차단, SMTP 예외 시 저장 결과 유지, 수신자 검증을 포함한다. `submitted`는 실제 받은편지함 도착 보장이 아니다. 동기 발송이므로 API 지연이 증가할 수 있으며 소켓 timeout은 발송 전체의 강제 시간 제한이 아니다. 공개 서비스용 이메일 소유권 인증, 발송 횟수 제한, 작업 큐, 발송 이력 및 전용 발신 계정은 구현 범위 밖이다.

관련 소스: [API](../app/api/briefing.py), [SMTP](../app/services/email_service.py), [본문 생성](../app/services/briefing_service.py), [Workspace](../frontend/src/app/briefing/page.tsx)\
관련 테스트: [이메일 연동](../tests/test_email_delivery.py), [SMTP timeout](../tests/test_email_service_timeout.py), [Frontend 이메일](../frontend/tests/briefing-email.test.mjs)

## 11. 검증 성과와 해석

| 검증 항목 | 개발 환경에서 확인한 결과 |
|---|---|
| Backend 회귀 테스트 | 459/459 통과 (0.845초) |
| Frontend 모듈 테스트 | 60/60 통과 (116.1031ms) |
| 합계 | 519/519 통과 (별도 실행 결과 합산) |
| 정적 검사 및 빌드 | ESLint, TypeScript, Next.js Production Build 통과 |
| 전체 이력 조회 | 15개 ID 존재, 중복 없음, 최신순, 상세 ID 일치 |
| 재시작 영속성 | 15개 공개 상세 응답 및 이력·최신 응답 동일 |
| 실제 이메일 | 웹에서 지정한 수신자에게 브리핑 수신 확인 |
| Git | 기능 개발 커밋 `ed0b1d7` 원격 반영, HEAD·origin/main 일치 |

테스트 개수는 테스트 케이스의 수이며 코드 커버리지나 AI 분석 정확도가 아니다. 실제 외부 호출 사례와 Mock 기반 장애 테스트도 구분한다. 운영 가용성, 부하 처리량, 투자 수익률, 장기적인 LLM 정확도는 별도로 측정하지 않았다. 반복적인 Git 객체 디렉터리 정리 경고가 있었으나 개발 당시 무결성 검사에서 손상된 객체가 발견되지 않았고 Push도 성공했다. 그 경고의 근본 원인은 확인되지 않았다.

## 12. 설계 회고 및 다음 버전의 우선순위

FinSight 1.0은 분석 품질을 모델에게만 위임하지 않고 데이터 검증, 제한된 실행 제어, 명시적인 오류 상태, 저장 및 전달의 실패 격리를 결합했다. 다음 버전에서는 공개 운영이 필요할 때 인증·요청량 제한과 서버 측 idempotency를 우선 검토하고, 작업 큐 및 관측성, 정량적 품질 평가를 개선할 수 있다. 거래 기능은 별도의 승인·재검증·중복 실행 방지 설계가 필요하다. 현재 버전은 로컬 시연 및 포트폴리오 범위에서 동결하며 위 항목을 구현 완료로 간주하지 않는다.

문서 근거: 최종 커밋의 소스 ZIP 정적 검토 및 개발 당시 사용자가 제공한 터미널·UI 검증 기록. 문서 작성 중 전체 테스트를 다시 실행하지 않았다.
