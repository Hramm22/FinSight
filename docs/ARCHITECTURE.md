# FinSight 1.0 — 시스템 아키텍처

> 국내 금융시장 브리핑을 위한 하이브리드 Multi-Agent 시스템\
> 기준: 기능 개발 커밋 `ed0b1d7` · 2026-12-09 문서화\
> [프로젝트 소개](../README.md) · [소스 코드](../app/)

## 1. 설계 목표와 범위

FinSight는 경제 뉴스와 국내 주식 시세를 수집하고, 검증된 입력을 바탕으로 시장 브리핑을 생성·저장·제공하는 개인 프로젝트다. 핵심 목표는 금융 예측 모델의 정확도 경쟁이 아니라, LLM의 불확실성을 제어할 수 있는 Agent 실행 구조와 백엔드 시스템을 구현하는 것이다.

- **역할 분리:** 수집, 정량 분석, LLM 분석, 실행 제어, 판단, 저장 및 전달을 독립 모듈로 구성한다.
- **결정론적 처리 우선:** 수익률, 모멘텀, 관심도 점수와 데이터 검증은 Python 코드에서 처리하고, LLM은 뉴스 해석·품질 평가·판단·요약에 사용한다.
- **제한된 자율성:** Supervisor가 허용된 실행 경로 안에서 다음 작업을 선택하며, 재시도 횟수와 호출 시간 예산을 제한한다.
- **실패 격리:** 외부 API 장애와 수집 불완전 상태를 정상 결과로 위장하지 않고, 가능한 범위에서 브리핑을 유지한다.
- **안전한 판단:** 검증 실패 시 거래 제안을 제한한다. 실제 승인, 주문 실행, 계좌·잔고 관리는 지원하지 않는다.

현재 버전은 로컬 실행 및 포트폴리오 시연을 대상으로 한다. 공개 서비스 운영이나 투자 성과 검증을 완료한 시스템은 아니다.

## 2. 전체 시스템 구조

```mermaid
flowchart TD
    U[사용자] --> FE[Next.js Workspace]
    FE -->|REST API| API[FastAPI]
    API --> S[Briefing Service]
    S --> N[연합뉴스 RSS]
    S --> I[Npay 관심 종목 및 일별 시세]
    S --> M[PyKRX 시장 데이터]
    N --> S
    I --> S
    M --> S
    S --> G[LangGraph StateGraph]
    G <-->|제한된 LLM 호출| L[Google Gemini]
    G --> P[Briefing Payload]
    P --> R[Briefing Repository]
    R --> DB[(SQLite)]
    DB -->|저장 성공| API
    API -->|수신자 지정 시| E[Gmail SMTP]
    API -->|공개 응답| FE
    FE --> U
    E -->|브리핑 이메일| U
```

위 그림은 모듈 사이의 데이터 의존 관계를 나타낸다. 수집 단계 전체가 병렬 실행된다는 의미는 아니다. 실제 서비스는 뉴스 → 관심 종목 선수집 → 시장 데이터 수집 순서로 수행하며, 관심 종목의 개별 시세 조회에 제한된 병렬 처리를 사용한다.

### 2.1 계층별 책임

| 계층 | 책임 | 주요 소스 |
|---|---|---|
| Presentation | 브리핑 생성·조회, 상태·근거 표시, 이메일 입력 | [`frontend/src/app/briefing/page.tsx`](../frontend/src/app/briefing/page.tsx) |
| API | 요청 검증, HTTP 응답, 저장 및 발송 연결 | [`app/api/briefing.py`](../app/api/briefing.py) |
| Service | 수집과 그래프 호출, 결과 조립, 이메일 본문 | [`app/services/briefing_service.py`](../app/services/briefing_service.py) |
| Collection | RSS, 시장 수익률, 상승 종목·일별 시세 | [`app/collectors/`](../app/collectors/) |
| Orchestration | StateGraph, 조건부 분기, 재시도 | [`app/graph/briefing_graph.py`](../app/graph/briefing_graph.py) |
| Agents | 뉴스 분석, 정량 분석, 실행 판단, 요약 | [`app/agents/`](../app/agents/) |
| Validation / LLM | 입력 검증, 점수, 교차 검증, 공통 LLM 호출 | [`app/utils/`](../app/utils/) |
| Persistence | 스키마 초기화, 직렬화, 트랜잭션 | [`app/db/`](../app/db/) |
| Delivery | SMTP 인증 및 이메일 전달 | [`app/services/email_service.py`](../app/services/email_service.py) |

## 3. 데이터 수집과 분석 입력

`create_briefing_data()`는 한 번의 브리핑 요청에 사용할 입력을 준비한다.

1. 연합뉴스 경제·산업·증권 RSS를 각각 최대 10건 수집한다. 출처, 발행 시각, URL 등을 검증하고 URL 정규화 기반 중복 제거와 관련도 정렬을 거쳐 최대 12건을 선택한다. 수집 메타데이터에는 건수, 상태, 스냅샷 해시 등을 포함한다.
2. 선택된 뉴스로 관심 종목을 선수집한다. KOSPI·KOSDAQ 상승 종목 탐색과 등록된 종목 별칭의 뉴스 매칭을 조합한다. Npay 일별 시세를 최대 3개 워커로 조회하고 거래일과 가격·등락률 정합성을 확인한다. 조회 실패 시 가격을 임의로 채우지 않는다.
3. 기본 Watchlist 5종목에 관심 후보 상위 최대 5종목 및 뉴스 매핑 종목을 결합하여 최대 15종목의 시장 데이터를 수집한다. PyKRX 가격 데이터로 1개월·3개월·1년 수익률을 계산하고 기준 거래일·수집 성공 여부를 기록한다.
4. `news_data`, `market_data`, 각각의 수집 메타데이터, `prefetched_interest`, `require_cross_collection=True`를 그래프 입력으로 전달한다.

Interest 노드는 최초 실행에서 선수집 결과를 재사용한다. 재시도 시에는 새로 관심 종목을 수집한다. 따라서 요청 내 불필요한 중복 호출을 줄이면서 실패 시 재수집할 수 있다. 이는 영구 캐시나 서로 다른 요청 간 결과 공유가 아니다.

관련 소스: [`news_collector.py`](../app/collectors/news_collector.py), [`market_interest_collector.py`](../app/collectors/market_interest_collector.py), [`market_collector.py`](../app/collectors/market_collector.py), [`news_collection.py`](../app/utils/news_collection.py), [`daily_quote.py`](../app/utils/daily_quote.py).

## 4. LangGraph Multi-Agent 구조

### 4.1 실제 그래프 토폴로지

6개 Agent 모듈과 2개 보조 노드(research, proposal)로 구성된 8개 노드의 그래프다. Supervisor의 `summary` 선택은 최종 요약으로 바로 이동하지 않고 **Decision 노드로 연결**된다.

```mermaid
flowchart TD
    START([START]) --> S[Supervisor]
    S -->|macro| M[Macro]
    S -->|sector| C[Sector]
    S -->|interest| I[Interest]
    M --> S
    C --> S
    I --> S
    S -->|summary 선택| D[Decision / 교차 검증]
    D -->|RESEARCH| R[Research: 기존 데이터 재확인]
    D -->|PROPOSE_TRADE| P[Proposal: 제안 재검증]
    D -->|HOLD 또는 NO_ACTION| F[Summary]
    R --> F
    P --> F
    F --> END([END])
```

소스: [`briefing_graph.py`](../app/graph/briefing_graph.py)의 `StateGraph`, `add_conditional_edges`, `route_from_supervisor`, `route_from_decision`.

### 4.2 Agent별 책임과 구현 방식

| Agent | 방식 | 주요 입력 | 주요 출력 |
|---|---|---|---|
| Supervisor | 규칙 우선 + 조건부 Gemini | 분석 결과, 상태, 시도 횟수, 품질 이슈 | `next_agent`, `agent_attempts`, `routing_log`, `quality_feedback` |
| Macro | Gemini + 출력 검증 | 뉴스 제목, 재분석 피드백 | `macro_analysis`, 상태·오류, 뉴스 수집 기록 |
| Sector | 결정론적 Python | 시장 수익률, 수집 메타데이터 | `sector_analysis`, `sector_data`, 상태·오류 |
| Interest | 결정론적 Python | 검증된 관심 후보, 시세·뉴스 근거 | `interest_analysis`, `interest_data`, `interest_candidates`, 상태·오류 |
| Decision | 규칙 검증 + 조건부 Gemini | 검증된 분석과 구조화 데이터 | `decision` |
| Summary | Gemini 코멘터리 + 코드 포맷팅 | Macro·Sector·Interest 결과, 판단·제안 기록 | `final_summary`, `summary_commentary`, `summary_status` 등 |

6개 Agent가 모두 LLM을 호출하는 구조가 아니다. Sector와 Interest는 정량 계산 및 검증을 수행하는 결정론적 분석 모듈이며, Supervisor와 Decision 또한 조건에 따라 LLM 호출 없이 처리한다.

### 4.3 Supervisor 라우팅 정책

[`supervisor_agent.py`](../app/agents/supervisor_agent.py)의 `supervisor_node()`는 다음 우선순위로 판단한다.

1. 실행 가능한 Agent가 없으면 `summary`를 선택한다.
2. 필수 Agent가 남아 있으면 Macro → Sector → Interest 순서로 최초 실행한다.
3. 재실행 가능한 품질 이슈가 있으면 정해진 Agent 순서대로 재분석한다.
4. 동일 뉴스로 해결할 수 없는 뉴스 수집 제한이 있으면 LLM 품질 평가를 생략한다.
5. 이번 실행에서 Supervisor LLM 장애가 발생한 경우 추가 품질 평가를 생략한다.
6. 그 외에는 허용된 후보와 분석 상태를 Gemini에 전달하여 다음 Agent를 선택한다. 응답 검증 실패 또는 호출 실패 시 규칙 기반 Fallback으로 전환한다.

| 분석 노드 | 그래프 내 최대 실행 횟수 | 재실행 제약 |
|---|---:|---|
| Macro | 2 | `partial`, `no_data` 또는 뉴스 수집 기록 검증 실패 시 재시도 제외 |
| Sector | 1 | 결정론적 분석이므로 반복 실행하지 않음 |
| Interest | 2 | `no_data` 재실행 제외 |

Supervisor는 JSON 객체, 중복 키, 비표준 숫자, 응답 후보 수, `STOP` 종료 사유, 선택 가능 목록, 비어 있지 않은 근거 등을 검증한다. 정상 결과의 불필요한 반복을 금지하는 프롬프트를 사용하되, 가능한 실행 횟수 자체는 코드로 제한한다.

라우팅 로그는 Agent 선택과 선택 주체(`system`, `llm`, `fallback`), 시도 번호, 이유를 기록한다. 개별 시도의 성공 여부나 실행 시간을 모두 기록하는 분산 추적 시스템은 아니다.

### 4.4 State 관리

`GraphState`와 이를 확장한 `DecisionGraphState`는 `TypedDict(total=False)`로 정의한다. 노드는 상태 전체를 다시 만들지 않고 필요한 변경 필드를 반환한다. 상태·오류·라우팅 로그는 기존 값을 복사하여 갱신한다.

| 상태 범주 | 대표 필드 |
|---|---|
| 원본 입력 | `news_data`, `market_data`, `news_collection`, `market_collection` |
| 실행 제어 | `next_agent`, `agent_attempts`, `routing_log`, `quality_feedback`, `supervisor_llm_disabled` |
| 분석 | `macro_analysis`, `sector_analysis`, `interest_analysis`, `sector_data`, `interest_data` |
| 검증 | `agent_status`, `agent_errors`, `macro_news_collection`, `interest_collection`, `cross_collection` |
| 판단 | `decision`, `research_result`, `trade_proposal` |
| 종합 | `final_summary`, `summary_commentary`, `summary_status`, `summary_error`, `summary_elapsed_seconds`, `summary_model` |

`TypedDict`는 정적 타입 표현이며 런타임 검증을 대신하지 않는다. 런타임 유효성은 각 Agent와 검증 함수가 별도로 확인한다. 그래프는 `graph.compile()`로 생성하며 LangGraph 체크포인터를 연결하지 않는다. DB에 저장하는 것은 최종 브리핑 스냅샷이지 중단된 그래프 실행을 재개할 수 있는 체크포인트가 아니다.

## 5. 분석 및 판단 안전장치

### 5.1 Macro: 뉴스 기반 분석

[`macro_agent.py`](../app/agents/macro_agent.py)는 뉴스 제목을 준비하고 구조화 JSON 응답을 요구한다. 뉴스 수에 따라 시장 흐름 개수 상한을 적용하고 근거 및 응답 형식을 검증한다. 호출 또는 검증 실패 시 원본 뉴스 기반 대체 보고서를 반환한다. 뉴스 제목에서 확인된 사실을 실제 시장의 인과관계나 미래 예측으로 보장하지 않는다.

### 5.2 Sector: 결정론적 모멘텀

[`momentum.py`](../app/utils/momentum.py)의 계산식은 다음과 같다.

`모멘텀 = round(1개월 수익률 × 0.5 + 3개월 수익률 × 0.3 + 1년 수익률 × 0.2, 2)`

분류는 아래 순서대로 최초 충족 조건을 적용한다.

| 우선순위 | 조건 | 분류 |
|---:|---|---|
| 1 | 점수 ≤ -20 | 약세 |
| 2 | 1개월 또는 3개월 수익률 ≤ -10% | 주의 관찰 |
| 3 | 점수 ≥ 30 및 1개월 수익률 ≥ 0% | 강세 |
| 4 | 점수 ≥ 10 | 긍정 관찰 |
| 5 | 나머지 | 중립 |

[`sector_agent.py`](../app/agents/sector_agent.py)는 종목별 검증, 그룹 및 분포 집계, 보고서 포맷팅을 수행한다. 이 분류는 산업별 업종 지수 모델이 아니라 수집 대상 종목의 모멘텀 분류이며 투자 수익률을 검증한 전략은 아니다.

### 5.3 Interest: 뉴스와 시세의 결합

[`interest_score.py`](../app/utils/interest_score.py)의 관심도 점수는 다음과 같다.

`관심도 = round(뉴스 언급 횟수 × 30 + max(일간 등락률, 0) × 0.5, 2)`

등락률 미확인 시 해당 항은 0으로 처리하되 원본 시세는 미확인 상태로 유지한다. [`interest_agent.py`](../app/agents/interest_agent.py)는 후보의 근거·가격·거래일·점수를 검증하고 전체 후보와 TOP5를 구조화한다. 점수는 관심 우선순위이지 매수 추천이나 상승 확률이 아니다.

### 5.4 교차 검증과 Decision

[`cross_collection.py`](../app/utils/cross_collection.py)는 뉴스와 Macro 수집 기록, 시장과 Sector 수집 기록, Interest 최종 후보 재구성 결과를 대조한다. Market·Interest의 가격 기준일 일치 및 유효기간, 양 시장 수집 성공 여부, 필수 Agent의 성공 상태와 빈 오류 정보까지 확인한다.

[`decision_agent.py`](../app/agents/decision_agent.py)는 교차 검증과 구조화 데이터 검증을 통과하지 못하면 `NO_ACTION`을 반환할 수 있다. 정상적인 검증 이후에만 LLM 판단을 요청하고, 선택 행동·종목·거래 방향·근거를 검증한다.

| 행동 | 후속 처리 |
|---|---|
| `HOLD` | 판단을 기록하고 Summary로 진행 |
| `NO_ACTION` | 추가 조치 없이 사유 기록 및 Summary 진행 |
| `RESEARCH` | 기존 뉴스·시장·관심 후보 건수를 재확인한 후 Summary 진행 |
| `PROPOSE_TRADE` | 거래 제안 재검증 후 기록 또는 거부, Summary 진행 |

`RESEARCH`는 새로운 외부 조사나 도구 호출을 수행하지 않는다. 거래 제안 검증을 통과한 경우에만 `status: awaiting_approval`, `quantity: null`, `executed: false`인 기록을 생성한다. 검증 실패 시 `rejected` 기록을 반환한다. **승인 버튼, 승인 API, 주문 실행, 모의계좌, 체결 및 중복 주문 방지 서버는 구현되어 있지 않다.** Human-in-the-Loop는 향후 승인 경계를 나타내는 제안 상태의 시각화 수준이다.

### 5.5 Summary: 분석 내용과 표시의 분리

[`summary_agent.py`](../app/agents/summary_agent.py)는 앞선 세 분석의 짧은 AI 코멘터리를 생성하고, 결정 및 제안 기록을 포함한 전체 보고서를 코드로 포맷팅한다. 새로운 숫자와 종목을 만들지 않도록 프롬프트를 구성하고 출력 유효성을 확인한다. 요약 실패 시 대체 안내와 기존 분석을 유지한다. 교차 검증 실패는 그래프에서 별도 제한 문구로 표시한다.

`summary_commentary`는 짧은 AI 코멘터리(또는 대체 안내), `final_summary`는 전체 보고서이며 API·DB에서는 전체 보고서를 `ai_summary`로 제공한다. 요약 성공은 모든 선행 분석의 성공이나 분석 정확도를 보증하지 않는다.

## 6. 외부 LLM 호출 정책

[`gemini_client.py`](../app/utils/gemini_client.py)의 `GeminiPolicy`를 공통 사용한다.

| 호출 | 기본 모델명 | 요청 timeout | 호출별 시간 예산 |
|---|---|---:|---:|
| Macro | `gemini-3.1-flash-lite` | 20초 | 30초 |
| Supervisor | `gemini-3.1-flash-lite` | 10초 | 15초 |
| Decision | `gemini-3.1-flash-lite` | 15초 | 20초 |
| Summary | `gemini-3.5-flash` | 20초 | 25초 |

모델명은 코드 기본값이며 환경 변수로 변경할 수 있다. 실제 제공 여부는 외부 API 상태와 계정 설정에 의존한다. Macro·Summary는 공통 `GEMINI_MODEL` 설정의 영향도 받는다.

- SDK 자체 재시도는 `attempts=1`로 설정하고 공통 호출 코드가 재시도를 제어한다.
- 429, 500, 502, 503, 504 상태만 재시도 대상으로 지정한다. 최대 추가 재시도 1회이며 남은 예산이 최소 요청 시간(10초)과 대기 시간을 충족해야 한다.
- 호출마다 남은 예산에 맞춰 timeout을 조정하고 종료 후 클라이언트를 정리한다. 응답 시각이 예산을 초과한 결과는 거부한다.
- 그래프 수준의 Agent 재실행과 SDK/API 수준의 호출 재시도는 서로 다른 제어 계층이다. 위 시간 예산은 **개별 LLM 호출 묶음**에 대한 정책이지 전체 브리핑의 강제 종료 시간이나 절대 SLA가 아니다.

## 7. API와 영속성

### 7.1 브리핑 생성 시퀀스

```mermaid
sequenceDiagram
    actor U as 사용자
    participant F as Next.js
    participant A as FastAPI
    participant S as Service / LangGraph
    participant D as SQLite Repository
    participant E as SMTP
    U->>F: 생성 확인 및 선택적 이메일 입력
    F->>A: POST /api/briefings/run
    A->>A: 요청 및 수신자 검증
    A->>S: 수집 및 Agent 실행
    S-->>A: 최종 브리핑 payload
    A->>D: persist_briefing
    D-->>A: Commit 완료 및 ID
    A->>A: 공개 응답 가공
    opt 수신자 지정
        A->>E: 이메일 발송 시도
        E-->>A: 수락 또는 결과 미확인
    end
    A-->>F: 201 Created 및 브리핑
    F-->>U: 리포트 및 발송 상태 표시
```

DB 저장 실패 시 이메일을 발송하지 않는다. 이메일 오류는 저장 이후 별도로 처리하여 저장 성공 결과를 유지한다. 동기 SMTP 호출이므로 응답에 시간이 추가될 수 있다. 저장과 SMTP 전송을 하나의 원자적 트랜잭션으로 보장하지 않는다.

### 7.2 DB 저장 구조

SQLite 파일 경로는 실행 디렉터리에 의존하지 않도록 프로젝트 루트의 `finsight.db`로 고정한다. SQLAlchemy의 `Briefing` 모델은 다음 9개 컬럼으로 구성된다.

| 컬럼 | 타입 및 의미 |
|---|---|
| `id` | Integer, 기본 키 |
| `created_at` | DateTime, 서버 로컬 시각 기본값 |
| `market_data`, `news_data` | Text, JSON 객체 목록 |
| `macro_analysis`, `sector_analysis`, `interest_analysis` | Text, 분석 보고서 |
| `ai_summary` | Text, 최종 보고서 |
| `analysis_metadata` | Nullable Text, 버전이 있는 JSON 메타데이터 |

`persist_briefing()`은 세션 내 add → flush → refresh → expunge → commit 순서로 저장하고 예외 시 rollback한다. JSON 직렬화·역직렬화는 비유한 숫자, 중복 키, 잘못된 형식 등을 거부한다.

`initialize_database()`는 FastAPI lifespan 및 CLI 저장 경로에서 실행된다. SQLite `PRAGMA user_version=1`과 nullable 메타데이터 컬럼을 도입하여 기존 스키마의 레코드를 유지한다. 기존 메타데이터가 없는 레코드에 신규 분석 결과를 만들어 넣지 않는다.

메타데이터는 `{"version": 1, "data": {...}}` 형태로 저장한다. `briefing_payload.py`에 정의된 23개 허용 필드 중 존재하는 항목만 복사한다. `prefetched_interest`, `next_agent`, `quality_feedback`, 수신 이메일 주소 등은 최종 저장 대상이 아니다.

### 7.3 조회 및 공개 응답

| Method | Path | 기능 |
|---|---|---|
| GET | `/health` | 서비스 상태 |
| POST | `/api/briefings/run` | 브리핑 생성 및 저장, 선택적 메일 발송 |
| GET | `/api/briefings?limit=20` | 최신순 ID·생성 시각 목록 (최대 100개) |
| GET | `/api/briefings/latest` | 최신 브리핑 |
| GET | `/api/briefings/{id}` | 지정 ID 상세 |

생성·상세·최신 API는 `public_briefing()`을 사용하여 특정 진단 필드를 마스킹하고 라우팅 이유를 제한한다. 수집·분석 결과 전체에 대한 범용 비밀 정보 탐지 기능은 아니다. 원본 오류 일부는 내부 데이터에 남을 수 있다.

## 8. Frontend 구조

Next.js App Router를 사용한다. `/`는 소개 및 Opening, `/briefing`은 브리핑 Workspace를 제공한다. 서버 응답을 화면에서 직접 신뢰하지 않고 검증 및 표시 모델을 분리한다.

| 모듈 | 역할 |
|---|---|
| `briefing-api.ts` | Fetch, 요청 timeout, 취소, 이메일 요청 및 결과 처리 |
| `briefing-adapter.ts` | 응답의 런타임 형식 확인, 메타데이터 보존, 안전한 뉴스 URL |
| `briefing-view.ts` | 분석 상태, Sector·Interest 구조화 표시 모델 |
| `briefing-orchestration.ts` | 저장된 라우팅 로그와 교차 검증 표시 |
| `briefing-decision.ts` | 판단과 제안 기록 검증 및 표시 |
| `briefing-operation.ts` | 화면 단위 요청 충돌 및 불확실한 생성 결과 제어 |
| `briefing-presentation.ts` | 최신 ID와 한국 날짜 기준 현재·과거 브리핑 구분 |
| `types/briefing.ts` | API 응답 및 화면 데이터 타입 |

GET timeout은 15초, POST timeout은 300초이며 POST 자동 재시도를 하지 않는다. `BriefingOperationGate`는 동일 화면에서 실행 중인 요청을 중복 시작하지 못하게 하고 생성 결과가 불확실한 경우 추가 생성 요청을 제한한다. 새로고침·다른 탭·직접 API 호출까지 보장하는 서버 측 idempotency는 아니다. 브라우저 요청 취소가 서버의 작업 취소를 보장하지도 않는다.

기존 브리핑에 새 메타데이터가 없으면 확인 불가 상태로 표시한다. 분석 제한과 실패를 성공처럼 표시하지 않으며 실제 응답의 수치 및 근거를 우선 사용한다. 생성 중에는 기존 보고서를 유지한다.

## 9. Email Delivery

브리핑 생성 요청의 `recipient_email`은 선택적 필드다. 웹에서 이메일 수신 OFF이면 기존 무본문 POST로 동작한다. 이메일 수신 ON일 때 단일 ASCII 주소를 입력하고 프론트엔드 및 백엔드에서 형식을 검증한다.

- 발신자 인증 정보는 `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD` 환경 변수에서 읽는다. 수신자 주소는 요청 단위로 지정한다.
- Gmail SMTP 포트 587, STARTTLS와 기본 SSL 인증 컨텍스트, 15초 소켓 timeout을 사용한다. 이 timeout은 전체 이메일 전송의 강제 상한이 아니다.
- DB Commit 후 공개 응답을 기반으로 이메일 본문을 조립한다. API 이메일 예외는 브리핑 생성 오류와 분리한다.
- `email_delivery`는 발송을 요청했을 때 생성 응답에서 `submitted` 또는 `unconfirmed`를 제공한다. 미요청 상태는 필드 생략으로 표현되며 프론트엔드가 `not_requested`로 해석한다.
- `submitted`는 발송 호출이 정상 반환했다는 뜻이며 받은편지함 도착을 보장하지 않는다. `unconfirmed`는 재발송을 자동으로 수행하지 않는다.
- 수신 주소 및 발송 상태는 브리핑 DB 메타데이터에 저장하지 않는다. 이메일 설정은 페이지 상태에만 유지한다. 기존 CLI 경로는 수신자를 지정하지 않으면 발신 계정으로 발송한다.

공개 운영에는 이메일 소유권 검증, 접근 제어, 발송 제한 및 비동기 전달·중복 방지 설계가 추가로 필요하다.

## 10. 설계 선택과 대안

| 선택 | 설계상 이점 | 대안 및 현재 Trade-off |
|---|---|---|
| LangGraph | 공유 상태와 조건부 순환 경로를 명시적으로 표현 | 단순 함수 호출도 초기 선형 파이프라인에는 충분하나 분기·재시도 관리가 복잡해질 수 있음 |
| 하이브리드 Agent | 수치 계산 재현성과 LLM 해석 능력 분리 | 전부 LLM에 맡기면 수치 검증 비용이 늘고, 전부 규칙으로 처리하면 유연한 해석이 제한됨 |
| SQLite + SQLAlchemy | 로컬 시연의 설치 부담을 줄이고 트랜잭션 관리 분리 | 다중 사용자·고동시성 운영은 별도 DB 및 마이그레이션 전략 필요 |
| 동기 API + SMTP | 현재 로컬 실행 흐름이 단순하고 결과 확인이 용이 | 작업 큐·상태 조회가 없어 긴 요청 및 외부 서비스 지연에 취약 |
| 요청 내 선수집 재사용 | 중복 조회 감소 및 동일 뉴스 입력 재사용 | 요청 간 캐시나 전역 스냅샷 일관성까지 제공하지 않음 |

위 이점은 구현 구조를 바탕으로 정리한 설계 해석이다. 성능 우위나 금융 모델 정확도를 비교 실험으로 입증한 결과는 아니다.

## 11. 검증 근거와 문서 범위

기능 개발 종료 시 사용자 실행 로그 기준으로 Backend 459개, Frontend 60개 자동화 테스트가 통과했으며 ESLint, TypeScript 및 Next.js Production Build가 성공했다. 실제 웹에서 지정 이메일 수신을 확인했고 브리핑 15개 API 응답 스냅샷이 서버 재시작 전후 동일했다. 이는 기록된 검증 결과이며 이 문서를 작성하면서 테스트를 다시 실행한 것은 아니다.

외부 Gemini 503·504 오류로 분석이 제한된 실제 실행 사례도 있었다. 따라서 테스트 통과와 서비스 가용성, 분석 품질, 투자 성과를 동일한 지표로 해석하지 않는다.

이 문서는 첨부된 최종 소스의 구현을 기준으로 작성했다. 외부 배포, 인증 기반 다중 사용자 운영, 주문 실행 및 승인, 서버 측 중복 실행 방지, 영구 작업 큐, LLM 정확도 벤치마크는 현재 범위 밖이다.
