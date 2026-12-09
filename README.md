# FinSight 1.0

**LangGraph 기반 하이브리드 Multi-Agent 금융시장 브리핑 시스템**

흩어진 시장 정보를 하나의 흐름으로.

`Python 3.11` · `FastAPI` · `LangGraph` · `Google Gemini` · `Next.js` · `SQLite`

개인 프로젝트 | 로컬 실행 버전 | 기능 개발 기준 커밋 `ed0b1d7`

[아키텍처](docs/ARCHITECTURE.md) · [기술 고도화](docs/ENGINEERING.md) · [테스트](docs/TESTING.md) · [API](docs/API.md) · [한계 및 개선 방향](docs/LIMITATIONS.md)

## 프로젝트 소개

FinSight는 국내 경제 뉴스와 주식시장 데이터를 수집하고, 역할별 Agent를 통해 분석·검증·요약한 시장 브리핑을 생성하는 시스템입니다. 생성된 브리핑은 SQLite에 저장되며 웹에서 이력을 조회하거나 사용자 지정 이메일로 전달할 수 있습니다.

핵심 개발 과제는 금융 예측 자체보다 **LLM의 불확실성을 통제하는 실행 구조, 데이터 정합성, 장애 대응 및 백엔드 저장 일관성**입니다. 모든 처리를 LLM에 위임하지 않고, 수치 계산과 검증은 Python으로 수행하며 뉴스 해석·판단·요약 등에는 Gemini를 활용합니다.

## 실행 화면

![FinSight 브리핑 이력 조회 화면](docs/images/briefing.webp)

*2026년 12월 8일 개발 중 실제 과거 브리핑 조회 화면. 일부 분석 실패를 LIMITED 상태로 표시한 사례이며, 최종 이메일 UI가 추가되기 전 화면입니다.*

## 핵심 기능

- **데이터 수집:** 연합뉴스 경제·산업·증권 RSS, PyKRX 시장 데이터, Npay 상승 종목 및 일별 시세. 중복 기사 제거, 거래일 검증, 요청 단위 관심 종목 데이터 재사용.
- **Multi-Agent:** Macro·Sector·Interest 분석, Supervisor 실행 제어, Decision 판단, Summary 브리핑 생성.
- **신뢰성 제어:** 구조화 출력 및 근거 검증, Agent별 실행 횟수 제한, LLM 호출 시간 예산과 Fallback, 데이터 교차 검증.
- **안전한 판단:** `HOLD`, `RESEARCH`, `PROPOSE_TRADE`, `NO_ACTION` 분기. 거래 제안은 재검증하며 실제 승인·주문 실행은 제공하지 않음.
- **웹 및 저장:** 브리핑 생성·이력·상세 조회, 분석 상태와 실행 경로 표시, SQLite 메타데이터 저장 및 기존 데이터 호환.
- **선택적 이메일:** DB 저장 성공 후 지정 수신자로 SMTP 발송. 발송 실패가 저장된 브리핑을 무효화하지 않도록 분리.

## 시스템 아키텍처

```mermaid
flowchart TD
    U[사용자] --> F[Next.js]
    F -->|REST API| A[FastAPI]
    A --> B[Briefing Service]
    B --> C[RSS / PyKRX / Npay 수집]
    C --> G[LangGraph]
    G <-->|제한된 호출| L[Gemini]
    G --> P[Payload / Repository]
    P --> D[(SQLite)]
    D -->|저장 성공| A
    A -->|응답| F
    A -->|수신자 지정 시| E[Gmail SMTP]
```

개념적 데이터 흐름입니다. 실제 수집 순서 및 그래프 내부 분기는 [시스템 아키텍처](docs/ARCHITECTURE.md)를 참고하세요.

### Agent 역할 및 실행 제어

| Agent | 방식 | 책임 |
|---|---|---|
| Macro | LLM + 검증 | 뉴스 기반 시장 흐름 및 근거 분석 |
| Sector | 결정론적 Python | 수익률 기반 모멘텀 계산 및 분류 |
| Interest | 결정론적 Python | 뉴스 언급과 상승률 기반 관심 종목 선정 |
| Supervisor | 규칙 우선 + 조건부 LLM | 실행 경로 및 재시도 제어 |
| Decision | 규칙 검증 + LLM | 입력 검증 및 판단, 거래 제안 제한 |
| Summary | LLM + 검증 | 코멘터리 및 최종 보고서 생성 |

```mermaid
flowchart TD
    S[Supervisor] --> M[Macro]
    S --> C[Sector]
    S --> I[Interest]
    M --> S
    C --> S
    I --> S
    S -->|분석 종료 선택| D[Decision]
    D -->|RESEARCH| R[Research]
    D -->|PROPOSE_TRADE| P[Proposal]
    D -->|HOLD / NO_ACTION| T[Summary]
    R --> T
    P --> T
    T --> E([END])
```

필수 분석과 재실행은 규칙에 의해 제어됩니다. Macro·Interest는 각각 최대 2회, Sector는 최대 1회 실행합니다. Research는 기존 데이터 재확인이고 Proposal은 거래 제안 검증이며 실제 주문 노드가 아닙니다.

## 기술적 문제 해결

| 문제 | 개선 방식 |
|---|---|
| LLM 출력의 불확실성 | 허용 후보, 구조화 결과, 근거 및 종료 상태 검증 |
| 반복 실행과 외부 장애 | 제한된 라우팅, 재시도 예산, Timeout, Fallback |
| 중복 수집 및 지연 | 최초 Interest 결과 재사용, 제한된 병렬 시세 조회 |
| 수집 데이터 불일치 | 거래일·가격·분석 상태 교차 검증, 실패 시 제안 제한 |
| 저장 구조 변화 | 버전이 있는 JSON 메타데이터, 기존 레코드 보존 |
| 중복 요청 및 불확실 응답 | 화면 내 요청 게이트, 자동 POST 재시도 금지 |
| 이메일 장애 | 저장 우선, 발송 오류 격리 및 결과 상태 구분 |

상세 해결 과정과 설계 대안은 [ENGINEERING.md](docs/ENGINEERING.md)에 정리했습니다.

## 검증 성과

| 항목 | 개발 종료 당시 검증 결과 |
|---|---|
| Backend 자동화 테스트 | 459/459 통과 |
| Frontend 자동화 테스트 | 60/60 통과 |
| 전체 자동화 테스트 | 519/519 통과 (초기 105개에서 확대) |
| Frontend 정적 검사 | ESLint, TypeScript, Next.js 빌드 통과 |
| 영속성 | 브리핑 15개 재시작 전후 API 응답 일치, SHA-256 비교 통과 |
| 이메일 | 지정 이메일 실제 수신 확인 |
| 반응형 UI | 모바일 390px 및 태블릿 768px 수동 검수 |
| 시세 수집 병렬화 | 관측 중앙값 9.98초 → 5.65초 (약 43.3% 감소) |

테스트 통과율은 AI 분석 정확도가 아닙니다. 성능 수치는 외부 네트워크 조건을 통제하지 않은 개발 중 관측값이며, 일반화된 벤치마크가 아닙니다. 재현 명령과 검증 범위는 [TESTING.md](docs/TESTING.md)를 참고하세요.

## 기술 스택

| 영역 | 기술 및 확인 버전 |
|---|---|
| Backend | Python 3.11.9, FastAPI 0.136.3, Uvicorn 0.48.0 |
| AI | LangGraph 1.2.2, Google GenAI 2.14.0 |
| Validation / DB | Pydantic 2.13.4, SQLAlchemy 2.0.50, SQLite |
| Collection | PyKRX 1.2.8, Feedparser 6.0.12, Pandas 2.3.3, Requests |
| Frontend | Next.js 16.2.10, React 19.2.4, TypeScript 5.x, Tailwind CSS 4.x, Framer Motion |
| Runtime | Node.js 24.18.0, npm 11.16.0 |
| Delivery / Test | Gmail SMTP, unittest, Node test runner |

Frontend 일부 버전은 package.json의 선언 범위입니다. 설치 시 lockfile을 사용합니다.

## 로컬 실행 (Windows PowerShell)

### 1. Backend 설치

```powershell
git clone https://github.com/Hramm22/FinSight.git
Set-Location FinSight
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 2. 환경 변수

프로젝트 루트에 `.env`를 생성합니다. 아래는 최종 코드에서 확인한 설정 예시이며 실제 비밀값은 포함하지 않습니다.

```dotenv
GEMINI_API_KEY=your_api_key
# 선택: 모델 재정의 (기본값 예시)
MACRO_GEMINI_MODEL=gemini-3.1-flash-lite
FINSIGHT_SUPERVISOR_MODEL=gemini-3.1-flash-lite
DECISION_GEMINI_MODEL=gemini-3.1-flash-lite
SUMMARY_GEMINI_MODEL=gemini-3.5-flash
# 이메일 기능 사용 시 설정
# EMAIL_ADDRESS=your_email@gmail.com
# EMAIL_APP_PASSWORD=your_app_password
```

Gemini 분석에는 사용 가능한 API 키와 해당 계정에서 접근 가능한 모델이 필요합니다. 모델명은 코드 기본값이며 접근 가능 여부를 보장하지 않습니다. Gmail SMTP 발송은 발신 계정의 앱 비밀번호 등 적절한 설정이 필요하며 웹에서 이메일을 선택하지 않으면 발송하지 않습니다. 실제 키·비밀번호 및 DB 파일을 커밋하지 마세요.

### 3. Backend 실행

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

서버 시작 시 DB 초기화 및 필요한 스키마 마이그레이션을 수행합니다. DB는 프로젝트 루트의 `finsight.db`입니다.

### 4. Frontend 실행

별도 터미널에서 프로젝트 루트 기준:

```powershell
Set-Location frontend
npm ci
npm run dev
```

기본 API 주소는 `http://127.0.0.1:8000`입니다. 변경하려면 `frontend/.env.local`에 `NEXT_PUBLIC_API_BASE_URL`을 설정하세요. 비밀값을 이 공개 환경 변수에 넣지 마세요.

- 웹: <http://localhost:3000>
- 브리핑: <http://localhost:3000/briefing>
- Swagger: <http://127.0.0.1:8000/docs>
- 상태 확인: <http://127.0.0.1:8000/health>

외부 서비스 상태나 API 제한에 따라 브리핑이 부분 성공 또는 Fallback으로 표시될 수 있습니다. 현재 버전은 공개 배포를 대상으로 하지 않습니다.

## REST API

| Method | Endpoint | 역할 |
|---|---|---|
| GET | `/` | 서비스 정보 |
| GET | `/health` | 서버 상태 |
| POST | `/api/briefings/run` | 브리핑 생성 (201) |
| GET | `/api/briefings` | 이력 조회 |
| GET | `/api/briefings/latest` | 최신 조회 |
| GET | `/api/briefings/{briefing_id}` | 상세 조회 |

```powershell
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/briefings/run'
```

이메일 발송을 요청하지 않는 생성 예시입니다. 요청·응답 필드와 오류 처리는 [API.md](docs/API.md)를 참고하세요.

## 프로젝트 구조

```text
FinSight/
├── app/
│   ├── agents/       # 분석 및 판단
│   ├── collectors/   # 외부 데이터 수집
│   ├── graph/        # LangGraph 실행 구조
│   ├── api/          # HTTP 인터페이스
│   ├── services/     # 브리핑 및 이메일
│   ├── db/           # 저장 및 마이그레이션
│   ├── utils/        # 검증 및 공통 처리
│   └── main.py
├── frontend/        # Next.js UI 및 테스트
├── tests/           # Backend 자동화 테스트
├── docs/            # 상세 기술 문서 및 화면
├── requirements.txt
└── README.md
```

## 테스트 실행

```powershell
python -m unittest discover -s tests -q
```

Frontend 테스트는 TypeScript 임시 컴파일 후 Node test runner를 사용합니다. 전체 명령은 [TESTING.md](docs/TESTING.md#72-frontend)에 있습니다. `frontend`에서 `npm run lint`, `npx --no-install tsc --noEmit`, `npm run build`로 정적 검사 및 빌드를 수행할 수 있습니다.

## 상세 문서

| 문서 | 내용 |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | 시스템 설계, 그래프, Agent, 저장 구조 |
| [ENGINEERING.md](docs/ENGINEERING.md) | 기술 고도화 및 트러블슈팅 |
| [TESTING.md](docs/TESTING.md) | 테스트 전략과 검증 기록 |
| [API.md](docs/API.md) | REST API 및 데이터 계약 |
| [LIMITATIONS.md](docs/LIMITATIONS.md) | 한계와 향후 개선 후보 |
| [Frontend README](frontend/README.md) | UI 실행 및 모듈 구조 |

## 현재 범위 및 한계

FinSight 1.0은 로컬에서 시장 정보를 분석하고 브리핑을 생성·조회·전달하는 개인 프로젝트입니다. 실제 투자 승인·주문 실행, 공개 서비스 인증·인가, 서버 측 멱등성, 운영 환경 배포는 구현 범위에 포함하지 않습니다. 외부 API 장애와 LLM의 의미적 오류 가능성도 남아 있습니다. 투자 권유 또는 수익률 보장을 목적으로 하지 않습니다.

향후 개선 후보는 [LIMITATIONS.md](docs/LIMITATIONS.md)에서 확인할 수 있습니다.
