# FinSight 1.0 — REST API 명세

> 기준: 기능 개발 커밋 `ed0b1d7` · 로컬 실행 환경\
> [아키텍처](ARCHITECTURE.md) · [기술 고도화](ENGINEERING.md) · [테스트](TESTING.md)

## 1. 인터페이스 개요

FinSight API는 브리핑 생성 및 저장, 최신 결과와 과거 이력 조회를 제공한다. FastAPI의 동기 엔드포인트로 구현되어 있으며, 생성 요청은 데이터 수집부터 분석, 저장, 선택적 이메일 발송까지 처리한 후 응답한다. 작업 큐나 별도의 진행률 조회 API는 없다.

- Base URL: `http://127.0.0.1:8000`
- Swagger UI: `/docs`
- OpenAPI: `/openapi.json`
- API 버전: `1.0.0`
- 브리핑 경로 prefix: `/api/briefings`
- 데이터 형식: JSON, UTF-8
- 인증·인가: 미구현. 로컬 개발용이며 공개 운영을 전제로 하지 않는다.

관련 소스: [FastAPI 진입점](../app/main.py), [브리핑 라우터](../app/api/briefing.py)

## 2. 엔드포인트 목록

| Method | Path | 성공 코드 | 역할 |
|---|---|---:|---|
| GET | `/` | 200 | 서비스 기본 정보 |
| GET | `/health` | 200 | 애플리케이션 응답 확인 |
| POST | `/api/briefings/run` | 201 | 새 브리핑 생성 및 저장, 선택적 이메일 |
| GET | `/api/briefings?limit=20` | 200 | 저장 이력 목록 |
| GET | `/api/briefings/latest` | 200 | 최신 저장 결과 |
| GET | `/api/briefings/{briefing_id}` | 200 | ID별 상세 결과 |

`/health`는 외부 Gemini, KRX, SMTP 또는 DB에 대한 실시간 종합 상태 검사가 아니다.

### 2.1 시스템 정보

`GET /` 응답:

```json
{
  "service": "FinSight",
  "description": "AI 기반 국내 금융시장 브리핑 서비스",
  "version": "1.0.0",
  "status": "running",
  "documentation": "/docs",
  "health_check": "/health"
}
```

`GET /health` 응답:

```json
{"status":"ok","service":"FinSight","version":"1.0.0"}
```

## 3. 브리핑 생성

`POST /api/briefings/run`

요청 본문 전체는 선택 사항이다. 이메일을 요청하지 않으면 본문 없이 호출하거나 `{}` 또는 `{"recipient_email": null}`을 전달할 수 있다.

```json
{"recipient_email":"user@example.com"}
```

| 요청 필드 | 형식 | 기본값 | 제약 |
|---|---|---|---|
| `recipient_email` | 문자열 또는 null | null | ASCII 단일 이메일 주소, 전체 254자 이하, local part 64자 이하, 도메인 라벨 검증 |

`BriefingRunRequest`는 `StrictStr`을 사용하며 추가 필드는 금지한다. 문자열 형식 오류는 400, 숫자 등 잘못된 자료형 또는 허용되지 않은 필드는 422로 처리된다. 이메일 소유권이나 실제 사서함 존재 여부는 검증하지 않는다.

```mermaid
sequenceDiagram
    participant C as Client
    participant A as FastAPI
    participant G as Collection and LangGraph
    participant D as SQLite
    participant M as Gmail SMTP
    C->>A: POST /api/briefings/run
    A->>A: 요청 및 수신 주소 검증
    A->>G: 수집 및 분석
    G-->>A: 브리핑 결과
    A->>D: 저장 및 commit
    D-->>A: 저장 ID와 생성 시각
    alt 이메일 요청 있음
        A->>M: SMTP 발송
        M-->>A: 반환 또는 예외
        A-->>C: 201 + email_delivery
    else 이메일 미요청
        A-->>C: 201 (email_delivery 없음)
    end
```

저장이 실패하면 발송하지 않는다. 이메일 예외만 발생하면 저장 결과를 유지하고 201을 반환한다. 201은 보고서 생성·저장의 성공이지, 모든 Agent의 분석 성공 또는 실제 이메일 도착의 보장이 아니다.

## 4. 공통 상세 응답 계약

생성 및 상세 조회에는 아래 기본 필드가 포함된다. 생성 응답에는 `message`가 추가되고, 이메일 요청 시 `email_delivery`가 추가된다. 아래는 설명을 위한 축약된 가상 응답이며 실측 보고서가 아니다.

```json
{
  "id": 15,
  "created_at": "2026-12-08T12:00:00",
  "market_data": [],
  "news_data": [],
  "macro_analysis": "뉴스 분석 결과",
  "sector_analysis": "종목 흐름 분석 결과",
  "interest_analysis": "관심 종목 분석 결과",
  "ai_summary": "최종 브리핑 텍스트"
}
```

| 필드 | 타입 | 설명 |
|---|---|---|
| `id` | integer | DB 기본 키 |
| `created_at` | datetime 문자열 | 저장 시 생성된 시각. DB는 `datetime.now()`를 사용하며 명시적 timezone을 저장하지 않음 |
| `market_data` | object[] | 시장 데이터 |
| `news_data` | object[] | 뉴스 데이터 |
| `macro_analysis` | string | Macro 분석 텍스트 |
| `sector_analysis` | string | Sector 분석 텍스트 |
| `interest_analysis` | string | Interest 분석 텍스트 |
| `ai_summary` | string | 내부 `final_summary`에 대응하는 최종 보고서 |
| `message` | string | POST 전용 생성 및 저장 안내 |
| `email_delivery` | string | 이메일 요청이 있었던 POST 전용 결과 |

프론트엔드는 timezone 없는 저장 시각을 한국 현지 시각으로 해석한다. 서버가 다른 timezone에서 실행되면 그 가정과 어긋날 수 있다.

### 4.1 시장 및 뉴스 레코드

대표 시장 필드: `ticker`(문자열), `name`(문자열), `current_price`(수치), `month_return`, `three_month_return`, `year_return`(수치, %). 수집 결과에는 거래일 등 부가 필드가 포함될 수 있다. 종목 코드는 선행 0과 허용된 영문 문자를 유지한다.

대표 뉴스 필드: `source`, `title`, `link`(문자열), 선택적 `market_score`, `matched_keywords`, `is_market_related`. 프론트엔드는 HTTP/HTTPS 뉴스 URL만 허용하고 비유한 시장 가격 및 수익률을 거부한다. 서버의 JSON 레코드 검증은 객체 목록 및 엄격한 JSON 형식에 중점을 두며 프론트엔드의 개별 필드 검사와 동일하지 않다.

관련 소스: [응답 어댑터](../frontend/src/lib/briefing-adapter.ts), [타입 정의](../frontend/src/types/briefing.ts), [JSON 저장 검증](../app/db/briefing_metadata.py)

## 5. 분석 메타데이터

메타데이터는 기존 기본 응답을 유지하면서 분석 상태, 수집 검증, 실행 경로 등을 전달하기 위한 추가 필드다. API에서는 별도의 `metadata` 객체가 아니라 최상위 필드로 펼쳐진다. 아래 23개는 허용 목록이며 모두 항상 존재하는 것은 아니다. 명시적 null과 필드 누락을 구분한다.

| 분류 | 필드 | 의미 |
|---|---|---|
| 입력 | `require_cross_collection` | 교차 검증 요구 여부 |
| 입력 | `market_collection`, `news_collection` | 시장·뉴스 수집 상태 및 근거 |
| 분석 | `macro_news_collection`, `interest_collection` | Agent에 전달된 수집 정보 |
| 검증 | `cross_collection` | 수집 및 필수 Agent 상태의 교차 검증 결과 |
| 정량 분석 | `sector_data`, `interest_data`, `interest_candidates` | 분류·관심도 및 후보 데이터 |
| 실행 제어 | `agent_status`, `agent_errors`, `agent_attempts`, `routing_log` | 분석 상태·오류·실행 횟수·선택 경로 |
| 판단 | `decision_source`, `decision` | 판단 출처 및 결과 |
| 분기 | `research_result`, `trade_proposal` | 기존 데이터 재확인 및 제안 기록 |
| 요약 | `summary_commentary`, `summary_status`, `summary_error`, `summary_error_status`, `summary_elapsed_seconds`, `summary_model` | AI 코멘터리 및 실행 상태·오류·소요 시간·모델 |

`ai_summary`는 전체 보고서이고 `summary_commentary`는 별도 코멘터리이므로 서로 대체하지 않는다. 실행 경로의 `source`는 선택 주체를 나타내며 Agent의 최종 성공 여부와는 다르다.

### 5.1 저장 형식과 전송 형식의 차이

SQLite의 `analysis_metadata` TEXT 컬럼에는 다음처럼 버전 봉투를 직렬화해 저장한다.

```json
{"version":1,"data":{"summary_status":"success"}}
```

조회 API에서는 봉투를 해석하고 허용된 필드를 응답의 최상위로 펼친다. 프론트엔드의 `adaptBriefing`은 이 필드를 다시 `metadata` 객체로 모아 내부에서 사용한다. DB 스키마 버전(`PRAGMA user_version`)과 이 JSON 형식의 버전은 별개다.

구형 레코드의 `analysis_metadata`가 NULL이면 메타데이터가 없는 응답을 반환한다. 손상된 JSON, 중복 키, 비유한 숫자, 지원하지 않는 버전은 조용히 정상값으로 변환하지 않는다.

관련 소스: [허용 필드](../app/utils/briefing_payload.py), [메타데이터 직렬화](../app/db/briefing_metadata.py), [DB 모델](../app/db/models.py)

### 5.2 판단 및 제안 상태

Decision의 action은 `HOLD`, `RESEARCH`, `PROPOSE_TRADE`, `NO_ACTION` 중 하나다. RESEARCH는 기존 데이터의 개수와 존재 여부를 재확인하며 신규 외부 조사 기능이 아니다. 제안 노드가 실행되면 재검증 실패 시 `status: rejected`와 사유를 남기고, 통과 시 `status: awaiting_approval`, ticker, side, reason, evidence, `quantity: null`, `executed: false`, note를 남긴다.

승인 대기는 제안 데이터의 상태를 표현한다. 실제 승인·거절 요청 API, 주문 실행 및 계좌 기능은 없다. 거래 제안이 없는 경우와 저장 정보가 없는 구형 데이터도 구분한다.

관련 소스: [Decision Agent](../app/agents/decision_agent.py), [그래프 분기](../app/graph/briefing_graph.py)

## 6. 조회 API

### 6.1 이력 목록

`GET /api/briefings?limit=20`

- `limit`: 정수, 기본 20, 1 미만이면 400, 100 초과는 100으로 제한한다.
- ID 내림차순으로 정렬한다. 생성 시각 기준 정렬은 아니다.
- 결과가 없으면 200과 빈 배열을 반환한다.
- 응답은 `id`, `created_at`만 포함한다. 페이지 번호나 전체 개수는 제공하지 않는다.

```json
[
  {"id":15,"created_at":"2026-12-08T12:00:00"},
  {"id":14,"created_at":"2026-12-08T11:00:00"}
]
```

### 6.2 최신 및 ID별 상세

`GET /api/briefings/latest`는 가장 큰 ID의 저장 결과를 조회한다. 저장된 레코드가 없으면 404다.

`GET /api/briefings/15`는 지정한 ID의 저장 결과를 반환한다. 정수가 아닌 ID는 422, 존재하지 않는 ID는 404다. 두 GET 모두 분석이나 이메일 발송을 다시 수행하지 않는다. 응답에 생성 안내 `message`, 수신자 또는 일회성 발송 결과를 포함하지 않는다.

## 7. 이메일 결과 계약

| 경우 | 서버 POST 응답 | Frontend 내부 상태 |
|---|---|---|
| 미요청 | `email_delivery` 생략 | `not_requested` |
| SMTP 발송 함수 정상 반환 | `email_delivery: submitted` | `submitted` |
| SMTP 또는 메시지 생성 중 예외 | `email_delivery: unconfirmed` | `unconfirmed` |

모두 브리핑 저장이 성공했다는 전제에서 201이다. `submitted`는 SMTP 호출이 정상적으로 반환되었다는 뜻이며 사서함 도착을 보장하지 않는다. `unconfirmed`도 메일이 절대 발송되지 않았다는 뜻은 아니다. 전송 도중 연결이 끊어졌을 가능성이 있으므로 자동 재시도하지 않는다.

발신자 계정은 서버 환경변수 `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`에서 읽는다. SMTP는 `smtp.gmail.com:587`, STARTTLS, 기본 SSL 검증 컨텍스트, 15초 소켓 timeout을 사용한다. 수신 주소와 발송 상태는 브리핑 저장 대상에 포함하지 않는다. 이메일 기능은 API 기본 동작에서 선택 사항이다.

관련 소스: [Email Service](../app/services/email_service.py), [Email 테스트](../tests/test_email_delivery.py)

## 8. HTTP 오류 처리

| 코드 | 주요 조건 |
|---|---|
| 400 | 이메일 주소 형식 오류, limit 1 미만 |
| 404 | 최신 결과 없음, ID에 대응하는 저장 결과 없음 |
| 422 | FastAPI 요청 검증 오류(잘못된 자료형, 추가 필드 등) |
| 500 | 분석·저장 실패, 조회 DB 오류, 상세 데이터 역직렬화 오류 |

애플리케이션의 HTTPException 예시:

```json
{"detail":"브리핑 저장 중 오류가 발생했습니다."}
```

422의 `detail`은 FastAPI/Pydantic 검증 오류 목록이다. 모든 오류가 동일한 문자열 구조를 가지지는 않는다.

서버 내부 예외는 로깅하고 주요 API 예외는 일반화된 오류 문구로 반환한다. 공개 응답 변환은 지정된 수집·Agent 진단 필드와 라우팅 사유를 정리하고 일부 분석 텍스트에 포함된 해당 오류 문자열도 치환한다. 범용 비밀정보 탐지기 또는 모든 응답 필드의 완전한 마스킹은 아니다.

관련 소스: [공개 응답 변환](../app/utils/public_briefing.py), [무결성 테스트](../tests/test_briefing_integrity.py)

## 9. Frontend 연동과 호출 예시

`NEXT_PUBLIC_API_BASE_URL`을 사용하며 기본값은 `http://127.0.0.1:8000`이다. 서버 CORS 허용 목록은 localhost 및 127.0.0.1의 3000, 5173 포트다. CORS는 인증을 대체하지 않는다.

클라이언트는 GET 15초, POST 300초 제한과 AbortController를 사용한다. `cache: no-store`로 요청하고 POST는 자동 재시도하지 않는다. 최신 조회 404는 빈 상태로 해석한다. 브라우저 요청 중단은 서버 작업의 취소나 DB rollback을 보장하지 않는다.

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/health"
Invoke-RestMethod "$base/api/briefings?limit=10"
Invoke-RestMethod "$base/api/briefings/latest"
```

아래 명령은 실제 수집, 외부 API 사용 및 새 DB 레코드 생성을 수행하므로 필요한 경우에만 실행한다.

```powershell
Invoke-RestMethod -Method Post -Uri "$base/api/briefings/run"
```

관련 소스: [Frontend API client](../frontend/src/lib/briefing-api.ts), [요청 제어](../frontend/src/lib/briefing-operation.ts)

## 10. 현재 명세의 한계

- 명시적인 Pydantic 응답 모델이 아닌 dict/list 반환을 사용한다. Swagger 요청 스키마와 달리 상세 응답의 모든 메타데이터 필드를 자동 문서화하지는 않는다.
- 서버 측 idempotency key, 인증, 사용자별 데이터 분리, 발송 제한, 작업 큐는 구현하지 않았다.
- POST 응답 유실 시 저장 여부를 즉시 확정하기 어렵다. 현재 페이지의 요청 게이트는 전역 중복 실행 방지 장치가 아니다.
- 조회 API는 저장 결과의 조회이며 실시간 투자 서비스나 자동 주문 API가 아니다.

문서 근거: 최종 소스 정적 검토. 예시 응답은 설명용이며 신규 실서비스 실행 결과가 아니다.
