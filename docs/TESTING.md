# FinSight 1.0 — 테스트 및 검증 보고서

> 기준: 기능 개발 커밋 `ed0b1d7`\
> [아키텍처](ARCHITECTURE.md) · [기술 고도화](ENGINEERING.md) · [API 명세](API.md)

## 1. 검증 목표 및 최종 결과

FinSight의 검증은 외부 데이터와 LLM 결과가 불완전하거나 장애가 발생할 때에도 시스템이 잘못된 성공 상태 또는 거래 제안을 만들어내지 않고, 저장 및 조회 계약을 유지하는지를 중심으로 수행했다.

| 검증 항목 | 개발 종료 당시 결과 |
|---|---|
| Backend unittest | 459/459 PASS (0.845초) |
| Frontend Node test runner | 60/60 PASS (116.1031ms) |
| 전체 자동화 테스트 | 519/519 PASS |
| ESLint | 오류 없음 |
| TypeScript `tsc --noEmit` | 오류 없음 |
| Next.js Production Build | 성공 |
| 실제 지정 이메일 수신 | 확인 |
| 저장 데이터 재시작 검증 | 15개 브리핑 API 응답 동일 |
| 모바일·태블릿 이메일 UI | 수동 확인 완료 |

위 통과 기록은 개발 당시 사용자 로컬 실행 로그와 수동 검증 결과다. 문서 작성 시에는 첨부된 최종 소스의 36개 Backend 파일에서 `test_` 메서드 459개, 7개 Frontend 파일에서 최상위 `test()` 호출 60개를 직접 집계했다. 개수는 기존 실행 기록과 일치한다. 문서 작성 중 테스트 자체를 재실행한 것은 아니다.

## 2. 테스트 전략

| 계층 | 방법 | 검증 목적 |
|---|---|---|
| 순수 함수 | unittest, Node assert | 모멘텀·점수·형식·분기 규칙 |
| 외부 의존성 | unittest.mock, fetch mock | LLM/HTTP/SMTP 장애 및 제한 제어 |
| 서비스 통합 | Mock과 실제 함수 연결 | 수집 데이터 재사용, 분석 결과 전달 |
| API | FastAPI TestClient | 상태 코드, 계약, 오류 격리 |
| DB | 테스트용 SQLite | 마이그레이션, 저장·조회, 손상 데이터 거부 |
| Frontend 모듈 | TypeScript 컴파일 후 Node test runner | 응답 검증, View Model, 요청 상태 |
| 실제 연동 | 로컬 서버, 브라우저, 이메일 | 외부 서비스 연동 및 영속성 확인 |

자동화 테스트와 실제 연동 검증을 구분한다. Mock 호출 성공은 외부 서비스의 실시간 성공을 보장하지 않으며, Frontend 모듈 테스트는 브라우저 자동 E2E 테스트와 동일하지 않다.

## 3. 핵심 시나리오

### 3.1 Agent 및 LLM 신뢰성

- Macro: 비정상 응답, 빈 응답, 종료 사유, 뉴스 근거 검증 및 Fallback.
- Supervisor: 허용되지 않는 경로 및 재시도 한도 검증, 규칙 기반 대체.
- Gemini Client: 재시도 가능/불가능 오류, 남은 시간 예산, 지연 성공 및 초기화 시간 처리.
- Sector/Interest: 점수와 분류의 결정론적 계산, 구조화 데이터 검증.
- Decision: 교차 검증 실패 시 안전한 판단, 제안의 ticker·side·근거 재검증.
- Summary: AI 요약 실패 시 대체 보고서, 실행 상태 구분.

관련 테스트: [Macro](../tests/test_macro_guardrail.py), [Supervisor](../tests/test_supervisor_guardrail.py), [Gemini budget](../tests/test_gemini_budget.py), [Decision](../tests/test_decision_guardrail.py), [Summary](../tests/test_summary_status.py).

### 3.2 데이터 수집 및 정합성

- RSS 중복 제거 및 수집 메타데이터 검증.
- 시장 거래일과 일별 시세 정합성, 비정상 값 및 혼합형 종목 코드 처리.
- 첫 Interest 실행의 수집 결과 재사용, 재실행 시 새 수집, 요청 간 결과 격리.
- 병렬 처리의 동시성 제한, 종목별 중복 호출 방지, 개별 조회 실패 격리.
- 필수 Agent 상태와 거래일 등 교차 검증 실패 시 정상 분석으로 취급하지 않음.

관련 테스트: [수집 재사용](../tests/test_pipeline_interest_reuse.py), [병렬 수집](../tests/test_interest_parallel.py), [교차 검증](../tests/test_cross_collection.py), [종목 코드](../tests/test_ticker_compatibility.py).

### 3.3 API 및 데이터베이스

- 구형 DB 행을 보존하는 스키마 마이그레이션, 재실행 안전성, 미지원 버전 거부.
- Metadata 왕복 저장 및 명시적 null 유지, 저장 실패 시 행 삽입 방지.
- 잘못된 JSON 및 데이터 레코드 거부, 공개 응답 진단 정보 정리.
- 실제 HTTP 테스트에서 상세·최신 조회 및 구형 레코드 읽기 확인.

관련 테스트: [영속성](../tests/test_briefing_persistence.py), [무결성](../tests/test_briefing_integrity.py), [Payload](../tests/test_briefing_payload.py).

### 3.4 Frontend 안전성

- API 응답 형식, 날짜, 종목 코드, 유한 숫자 및 뉴스 URL 검증.
- 누락·실패·Fallback 상태를 성공으로 표시하지 않음.
- 저장된 라우팅·판단·제안 데이터가 모순될 경우 안전한 표시 상태 적용.
- 읽기/쓰기 요청 제어, 중복 실행 제한, 응답 유실 후 현재 페이지 생성 제한.
- KST 날짜 경계, 최신 ID 및 과거 보고서 상태 분리.

현재 페이지의 요청 제어는 서버의 전역 idempotency 보장이 아니다.

### 3.5 이메일 오류 격리

최종 이메일 연동에서 Backend 7개 및 Frontend 4개 테스트를 추가했다. Backend는 본문 없는 기존 POST 호환성, 저장 후 발송, 잘못된 주소 거부, 저장 실패 시 발송 차단, SMTP 실패 시 저장 결과 유지 및 재시도 없음, 발신/수신 계정 분리, 잘못된 수신자에서 SMTP 연결 금지를 검증한다. Frontend는 요청 본문과 수신자 검증 및 발송 상태 해석을 검증한다.

관련 테스트: [Backend 이메일](../tests/test_email_delivery.py), [SMTP timeout](../tests/test_email_service_timeout.py), [Frontend 이메일](../frontend/tests/briefing-email.test.mjs).

## 4. 최종 테스트 인벤토리

아래 개수는 최종 ZIP 소스의 정적 집계이며 subTest 내부 사례를 별도로 더하지 않았다.

### Backend (36 files, 459 tests)

| 테스트 파일 | 메서드 수 |
|---|---:|
| [test_briefing_integrity.py](../tests/test_briefing_integrity.py) | 6 |
| [test_briefing_payload.py](../tests/test_briefing_payload.py) | 8 |
| [test_briefing_persistence.py](../tests/test_briefing_persistence.py) | 10 |
| [test_briefing_refactor.py](../tests/test_briefing_refactor.py) | 5 |
| [test_cross_collection.py](../tests/test_cross_collection.py) | 12 |
| [test_daily_quote.py](../tests/test_daily_quote.py) | 14 |
| [test_decision.py](../tests/test_decision.py) | 10 |
| [test_decision_guardrail.py](../tests/test_decision_guardrail.py) | 31 |
| [test_decision_v12.py](../tests/test_decision_v12.py) | 8 |
| [test_email_delivery.py](../tests/test_email_delivery.py) | 7 |
| [test_email_service_timeout.py](../tests/test_email_service_timeout.py) | 5 |
| [test_formatter_v2.py](../tests/test_formatter_v2.py) | 17 |
| [test_gemini_budget.py](../tests/test_gemini_budget.py) | 9 |
| [test_gemini_client.py](../tests/test_gemini_client.py) | 24 |
| [test_interest_formatter.py](../tests/test_interest_formatter.py) | 6 |
| [test_interest_guardrail.py](../tests/test_interest_guardrail.py) | 11 |
| [test_interest_integration.py](../tests/test_interest_integration.py) | 11 |
| [test_interest_parallel.py](../tests/test_interest_parallel.py) | 7 |
| [test_interest_score.py](../tests/test_interest_score.py) | 5 |
| [test_macro_guardrail.py](../tests/test_macro_guardrail.py) | 38 |
| [test_market_collection.py](../tests/test_market_collection.py) | 19 |
| [test_market_collector.py](../tests/test_market_collector.py) | 21 |
| [test_market_interest_collector.py](../tests/test_market_interest_collector.py) | 15 |
| [test_momentum.py](../tests/test_momentum.py) | 26 |
| [test_news_collection.py](../tests/test_news_collection.py) | 21 |
| [test_pipeline_interest_reuse.py](../tests/test_pipeline_interest_reuse.py) | 11 |
| [test_sector_guardrail.py](../tests/test_sector_guardrail.py) | 19 |
| [test_sector_integration.py](../tests/test_sector_integration.py) | 12 |
| [test_summary_fallback.py](../tests/test_summary_fallback.py) | 3 |
| [test_summary_guardrail.py](../tests/test_summary_guardrail.py) | 9 |
| [test_summary_status.py](../tests/test_summary_status.py) | 14 |
| [test_summary_v2.py](../tests/test_summary_v2.py) | 7 |
| [test_supervisor_guardrail.py](../tests/test_supervisor_guardrail.py) | 15 |
| [test_supervisor_v2.py](../tests/test_supervisor_v2.py) | 5 |
| [test_ticker_compatibility.py](../tests/test_ticker_compatibility.py) | 10 |
| [test_upgrade.py](../tests/test_upgrade.py) | 8 |

### Frontend (7 files, 60 tests)

| 테스트 파일 | 테스트 수 |
|---|---:|
| [briefing-api.test.mjs](../frontend/tests/briefing-api.test.mjs) | 11 |
| [briefing-decision.test.mjs](../frontend/tests/briefing-decision.test.mjs) | 12 |
| [briefing-email.test.mjs](../frontend/tests/briefing-email.test.mjs) | 4 |
| [briefing-operation.test.mjs](../frontend/tests/briefing-operation.test.mjs) | 6 |
| [briefing-orchestration.test.mjs](../frontend/tests/briefing-orchestration.test.mjs) | 9 |
| [briefing-presentation.test.mjs](../frontend/tests/briefing-presentation.test.mjs) | 6 |
| [briefing-view.test.mjs](../frontend/tests/briefing-view.test.mjs) | 12 |

## 5. 회귀 테스트 확대 과정

| 개발 단계 | 누적 테스트 수 |
|---|---:|
| Macro 고도화 이전 | 105 (Backend) |
| Macro 안정화 | 121 (Backend) |
| Sector 안정화 | 207 (Backend) |
| Interest 안정화 | 255 (Backend) |
| Decision 안정화 | 286 (Backend) |
| 데이터 수집 고도화 | 370 (Backend) |
| LLM 호출 안정화 | 408 (Backend) |
| API·DB 고도화 | 452 (Backend) |
| Frontend 현대화 완료 | 508 (452 + 56) |
| 이메일 통합 완료 | 519 (459 + 60) |

초기 105개 대비 최종 519개는 약 4.94배다. 최종 수치에는 신규 Frontend 테스트가 포함되므로 동일 계층만의 증가율은 아니다. 테스트 수는 코드 커버리지, LLM 정확도, 투자 성과 또는 운영 가용성을 뜻하지 않는다.

## 6. 실제 통합 검증 기록

### 6.1 HTTP 및 영속성

개발 종료 당시 실제 로컬 API를 사용해 다음을 확인했다.

| 항목 | 관측 결과 |
|---|---|
| `/health` | 정상 응답 |
| 저장 이력 | 15개, ID 15부터 1까지 내림차순, 중복 없음 |
| 최신 및 상세 | 최신 ID 15와 상세 응답 일치 |
| 과거 데이터 | 구형 ID 1 조회 포함, 전체 15개 상세 조회 성공 |
| 수신자 정보 | 전체 15개 상세 응답에 최상위 `recipient_email` 없음 |
| 서버 재시작 | 이력·최신·전체 상세 JSON 스냅샷 동일 |
| SHA-256 비교 | 재시작 전후 동일 |

비교한 것은 API JSON 스냅샷이며 SQLite 파일 자체의 바이트 동일성 또는 모든 내부 메타데이터의 불변성을 검증한 것은 아니다. 로컬 백업과 개인 이메일 주소는 문서 및 저장소에 포함하지 않는다.

### 6.2 외부 장애 상황

실제 개발 중 브리핑 ID 11에서 Gemini 503 오류로 Macro Fallback이 발생했다. 필수 Agent 상태 검증 실패로 교차 검증이 error가 되었으며 Decision은 `NO_ACTION`을 반환했다. 이는 실제 외부 장애에서 제한된 결과를 표현한 사례다. 정상적인 LLM 분석 정확도나 모든 장애 유형에서의 복구를 입증하는 것은 아니다.

### 6.3 이메일 및 UI

실제 웹에서 사용자 지정 이메일을 입력해 발송 요청 수락 안내와 해당 메일함의 수신을 확인했다. 모바일 390px 및 태블릿 768px에서 입력 영역, 선택 상태, 배치 등을 수동 확인했다. 실제 수신 확인은 해당 테스트 실행의 결과이며 향후 모든 발송의 도착을 보장하지 않는다.

### 6.4 수집 성능 관측

개발 중 일별 시세 수집 병렬화 전후 중앙값은 9.9792초에서 5.6539초로 감소했다(약 43.3%). 외부 서비스 상태와 네트워크 환경을 통제한 반복 벤치마크는 아니다. 성능 추세에 대한 관측값이며 SLA나 일반 성능 보장으로 사용하지 않는다.

## 7. 로컬 재현 방법 (Windows PowerShell)

기존 검증 환경은 Python 3.11.9, Node.js 24.18.0, npm 11.16.0이다. 프로젝트 루트에서 Python 가상환경을 준비하고 `requirements.txt`의 의존성을 설치한 상태를 전제로 한다.

### 7.1 Backend

```powershell
python -m unittest discover -s tests -q
```

최종 실행 당시 `Ran 459 tests` 및 `OK`가 확인되었다. 특정 테스트 파일만 실행하는 예시:

```powershell
python -m unittest discover -s tests -p "test_email_delivery.py" -v
```

### 7.2 Frontend

프로젝트 루트에서 `frontend`로 이동한다. 최초 설치는 lockfile을 사용한다.

```powershell
Set-Location frontend
npm ci
```

Frontend 테스트는 TypeScript 모듈을 임시 경로에 CommonJS로 컴파일한 후 Node의 내장 테스트 러너로 실행한다. `package.json`에는 별도 test script가 없으므로 다음 명령을 사용한다.

```powershell
$env:FINSIGHT_TEST_BUILD = Join-Path $env:TEMP "finsight-frontend-tests"
npx --no-install tsc `
 src/lib/briefing-api.ts `
 src/lib/briefing-adapter.ts `
 src/lib/briefing-view.ts `
 src/lib/briefing-orchestration.ts `
 src/lib/briefing-decision.ts `
 src/lib/briefing-operation.ts `
 src/lib/briefing-presentation.ts `
 src/types/briefing.ts `
 --outDir "$env:FINSIGHT_TEST_BUILD" `
 --module commonjs `
 --moduleResolution node `
 --target ES2020 `
 --strict `
 --skipLibCheck `
 --types node `
 --lib ES2020,DOM
if ($LASTEXITCODE -eq 0) { node --test tests/*.test.mjs }
```

정적 검사 및 빌드:

```powershell
npm run lint
npx --no-install tsc --noEmit
npm run build
```

### 7.3 수동 통합 확인

Backend 루트에서 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`을 실행하고, 별도 터미널의 frontend 폴더에서 `npm run dev`를 실행한다. `http://localhost:3000/briefing`에서 최신·과거 결과 및 상태 표시를 확인한다.

브리핑 생성은 새 DB 행과 외부 API 사용을 발생시키며 이메일 선택 시 실제 메일을 발송할 수 있다. 테스트 목적으로 불필요하게 반복하지 않는다. 기존 DB 마이그레이션이나 재시작 검증 전에는 별도의 안전한 백업을 권장한다.

## 8. 검증 범위 및 남은 한계

- 코드 커버리지 비율, 운영 환경 부하 테스트, 장기 장애율은 측정하지 않았다.
- LLM 의미적 정확도, 금융 예측 정확도, 투자 수익률은 정량 검증하지 않았다.
- 실제 브라우저 통합은 수동 검수이며 전용 브라우저 자동화 프레임워크를 적용하지 않았다.
- 외부 배포, 사용자 인증, 전역 중복 실행 방지, 실제 거래 승인 및 실행은 범위 밖이다.
- 이 문서의 자동화 테스트 실행 결과는 기존 개발 종료 기록이며 신규 환경에서의 재실행 성공을 주장하지 않는다.

문서 근거: 최종 소스 ZIP의 정적 집계 및 테스트 구현 검토, 개발 당시 사용자 실행 기록. 실제 로그와 개인 데이터 전체를 저장소에 복제하지 않는다.
