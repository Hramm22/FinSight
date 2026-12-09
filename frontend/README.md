# FinSight Frontend

Next.js App Router 기반의 브리핑 생성·조회 UI입니다. 분석 및 저장은 FastAPI Backend에서 처리합니다.

## 실행

Backend를 먼저 실행합니다 ([루트 README](../README.md)). 프로젝트 루트에서:

```powershell
Set-Location frontend
npm ci
npm run dev
```

- Landing: <http://localhost:3000>
- Workspace: <http://localhost:3000/briefing>
- 기본 Backend: `http://127.0.0.1:8000`

필요 시 `frontend/.env.local`에 `NEXT_PUBLIC_API_BASE_URL`을 설정합니다. 이 변수는 공개 설정이며 API 비밀키를 저장하는 곳이 아닙니다.

## 모듈 구조

| 파일 | 역할 |
|---|---|
| `src/app/page.tsx` | Landing |
| `src/app/components/Opening.tsx` | Opening UI |
| `src/app/briefing/page.tsx` | 브리핑 Workspace |
| `src/lib/briefing-api.ts` | HTTP 요청, 응답 검증 및 이메일 계약 |
| `src/lib/briefing-adapter.ts` | 응답 데이터 정규화 |
| `src/lib/briefing-view.ts` | 분석 화면 표시 모델 |
| `src/lib/briefing-orchestration.ts` | 실행 경로 표시 |
| `src/lib/briefing-decision.ts` | 판단 및 제안 표시 검증 |
| `src/lib/briefing-operation.ts` | 요청 제어 |
| `src/lib/briefing-presentation.ts` | 최신·과거 상태와 표시 정책 |
| `src/types/briefing.ts` | 브리핑 타입 |

## 검증

```powershell
npm run lint
npx --no-install tsc --noEmit
npm run build
```

Frontend 자동화 테스트 60개는 [TESTING.md](../docs/TESTING.md#72-frontend)의 명령으로 실행합니다. `npm test` 스크립트는 정의되어 있지 않습니다.

실제 승인·주문 실행은 지원하지 않으며, 중복 요청 제어는 현재 페이지 범위입니다. 자세한 설명은 [ARCHITECTURE.md](../docs/ARCHITECTURE.md), [API.md](../docs/API.md), [LIMITATIONS.md](../docs/LIMITATIONS.md)를 참고하세요.
