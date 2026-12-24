# ClinicalTrials.gov Sponsor Compliance & Delay Radar API

**Track 3 — 해외 마이크로 B2B·개발자용 유료 API (RapidAPI / API.market / Zyla) 7호 실물.**

공식 무인증 **ClinicalTrials.gov API v2**(미국 국립의학도서관, 퍼블릭 도메인)를 이용해 바이오·제약·CRO·법무·투자팀이
바로 쓸 수 있는 **FDAAA 801 결과 미제출/지연 시험 레이더**를 실시간 REST API / MCP 툴로 제공한다.
완료(`COMPLETED`·`TERMINATED`·`WITHDRAWN`)된 중재(interventional) 시험 중 `hasResults=false`이고
주요 완료일(primaryCompletionDate) + 1년(FDAAA 801 결과 제출 기한)을 지난 시험을 탐지하고,
**D-day·지연 일수(`overdue_days`)** 와 스폰서별 집계 **`compliance_risk_score`(0~100)** 로 우선순위를 매긴다.

> Informational only — not legal advice. Independent tool, not affiliated with the U.S. National Library of Medicine or NIH.

## 라이브 서비스 · 배포 상태 (2026-12-25)

| 항목 | 값 |
| --- | --- |
| Base URL | https://clinical-trials-radar-api.onrender.com |
| 헬스 체크 | https://clinical-trials-radar-api.onrender.com/health — HTTP 200 `{"status":"ok", ...}` (2026-12-25 실측) |
| 문서 / OpenAPI | https://clinical-trials-radar-api.onrender.com/docs · https://clinical-trials-radar-api.onrender.com/openapi.json (저장소 `docs/openapi.json`이 정본 · 2026-12-25 갱신, 다음 Render 배포 후 라이브 `/openapi.json`에 반영) |
| API.market | https://api.market/store/workflowrefugee/clinical-trials-radar — **In Review** (2026-12-24 재제출 · 승인 전에는 404) |
| MCP 엔드포인트 | https://prod.api.market/api/mcp/workflowrefugee/clinical-trials-radar (API.market 승인 후 활성) |
| 카탈로그(허브) | https://tehygh-hue.github.io/b2b-api-mcp-hub/#clinical-trials-radar |

### 빠른 실행 (라이브)

```bash
curl -s "https://clinical-trials-radar-api.onrender.com/v1/overdue-results?limit=10"
```

위 Render URL로 직접 호출하면 인증 헤더 없이 동작한다(2026-12-25 실측). API.market 게이트웨이 경유 시에는 API.market 대시보드가 알려준 인증 헤더를 붙인다.

### 요금제 (API.market, 2026-12-24 기준)

| 플랜 | 가격 | 호출 한도 | 초과 처리 | 대상 |
| --- | --- | --- | --- | --- |
| **Free trial** | $0 | 50 calls / 7일 | HARD — 초과 호출 없음 | 평가용, 엔드포인트 5개 전부 |
| **Pro** | $19 / mo | 1,000 calls / mo | HARD | BD / investor diligence, weekly overdue sweeps, Slack bots |
| **Ultra** | $49 / mo | 5,000 calls / mo | HARD | Compliance automation, daily agent polling, portfolio monitoring |

RapidAPI 리스팅 초안(`RAPIDAPI_LISTING.md`)의 사다리는 별도다: Free 20/mo · Pro $19/mo 1,000 · Ultra $49/mo 5,000 (아직 미제출).

## 엔드포인트

| Method | Path | operationId (MCP 툴명) | 설명 |
| --- | --- | --- | --- |
| GET | `/health` | `health_check` | 헬스 체크 |
| GET | `/`, `/openapi.json`, `/docs` | `service_index` / — | 서비스 인덱스(+스코어링 모델) / OpenAPI 3.1 스키마 / Swagger UI |
| GET | `/v1/overdue-results` | `overdue_results_radar` | 결과 미제출·기한 초과(overdue) 시험 탐지 + `delay_risk_score`(0~100) 순 반환 |
| GET | `/v1/sponsor-risk` | `sponsor_compliance_risk` | 스폰서별 미제출·완료 시험 집계 + `compliance_risk_score`(0~100) + 초과 시험 목록 |
| GET | `/v1/upcoming-completions` | `upcoming_completion_radar` | 앞으로 N일 내 주요 완료일(D-day)과 결과 제출 마감 캘린더 |

모든 비즈니스 엔드포인트는 **GET + 쿼리 파라미터**(평문 JSON 응답). 모든 응답은 공통 봉투:
`api_version`, `service`, `endpoint`, `request_id`, `generated_at`, `query`, `as_of`, `summary`, 결과 레코드, `evidence`, `disclaimer`.

### `GET /v1/overdue-results` 주요 파라미터

| 파라미터 | 기본 | 설명 |
| --- | --- | --- |
| `sponsor` / `sponsor_scope` | — / `lead` | 스폰서 텍스트 검색(`query.lead`). `sponsor_scope=any`면 협력사까지(`query.spons`) |
| `condition` | — | 질환·적응증 텍스트 검색(`query.cond`) |
| `phase` | — | 쉼표 다중: `EARLY_PHASE1, PHASE1, PHASE2, PHASE3, PHASE4, NA` |
| `sponsor_class` | — | 쉼표 다중: `INDUSTRY, NIH, FED, OTHER_GOV, NETWORK, OTHER, AMBIG, UNKNOWN, INDIV` |
| `status` | `COMPLETED,TERMINATED,WITHDRAWN` | 포함할 overallStatus |
| `min_overdue_days` / `max_overdue_days` | 0 / — | 지연 일수 창(예: `365`~`730` = 1~2년 초과). `max < min`은 422 |
| `include_waived` | false | `resultsWaived=true`(결과 제출 면제) 시험 포함 여부 — 기본 제외 |
| `violation_only` | false | `fdaaa801Violation=true`(FDAAA 801 위반 주석) 시험만 |
| `scan_sort` | `enrollment` | 업스트림 스캔 순서: `enrollment`(임상 규모 큰 시험부터) · `recent`(최근 완료일부터) · `oldest`(가장 오래 지연된 시험부터) |
| `limit` | 25 | 반환 레코드 수(1~100) |
| `max_studies_scan` | 300 | 업스트림 스캔 상한(1~1000). `evidence.truncated`로 잘림 여부 제공 |
| `as_of` | 오늘(미국 동부시간) | D-day·지연 일수 기준일 고정(YYYY-MM-DD, 재현용) |

### `GET /v1/sponsor-risk` 파라미터

| 파라미터 | 기본 | 설명 |
| --- | --- | --- |
| `sponsor` | **필수** | 스폰서 이름 (예: `Pfizer`, `Mayo Clinic`) |
| `sponsor_scope` | `lead` | `lead`(대표 스폰서) / `any`(스폰서+협력사) |
| `phase` / `sponsor_class` | — | 필터(스폰서 전체 집계에도 적용) |
| `status` | `COMPLETED,TERMINATED,WITHDRAWN` | '종료된 시험'으로 셀 상태 |
| `limit` | 25 | 반환할 초과 시험 레코드 수 |
| `max_studies_scan` | 300 | 미제출 스캔 상한(초과 시험 상세·위반·최장 지연 산출에 사용) |
| `as_of` | 오늘(미국 동부시간) | 기준일 |

스폰서 응답은 정확한 업스트림 카운트 3개(종료 시험 총수 / 결과 미제출 수 / 기한 초과 후보 수)와
스캔 샘플 상세를 결합한다.

### `GET /v1/upcoming-completions` 파라미터

| 파라미터 | 기본 | 설명 |
| --- | --- | --- |
| `days_ahead` | 90 | 앞으로 볼 일수(1~365) |
| `sponsor` / `sponsor_scope` / `condition` / `phase` / `sponsor_class` | — | 동일 필터 |
| `status` | `RECRUITING,ACTIVE_NOT_RECRUITING,ENROLLING_BY_INVITATION,NOT_YET_RECRUITING` | `upcoming_completions[]`에 쓸 상태 |
| `include_completions` / `include_results_deadlines` | true / true | 각 목록 포함 여부 |
| `limit` | 25 | 목록별 최대 레코드 수 |
| `max_studies_scan` | 300 | 목록별 업스트림 스캔 상한 |
| `as_of` | 오늘(미국 동부시간) | 기준일 |

응답은 두 목록:
- `upcoming_completions[]` — 활성 중재 시험의 `primaryCompletionDate`가 창 안 → **D-day `days_to_primary_completion`** 오름차순
- `results_deadlines_due[]` — 결과 미제출 종료 시험의 1년 기한(`effective_results_due_date`)이 창 안 → `days_until_results_due`·`delay_risk_score`

## 기한 규칙 (FDAAA 801, v1.0)

```
results_due_date            = primaryCompletionDate + 1년            (기본 기한)
extended_due_date           = dispFirstSubmitDate/PostDate + 2년    (인증/연장이 있을 때)
effective_results_due_date  = max(results_due_date, extended_due_date)
days_until_results_due      = effective_results_due_date - as_of
overdue_days                = max(0, -days_until_results_due)
days_to_primary_completion  = primaryCompletionDate(말일 기준) - as_of   (D-day, 음수 = 경과)
results_status              = posted | waived | certification_or_extension | not_submitted
```

- **부분 날짜(월 단위 `2015-08` 등)는 기간의 마지막 날로 해석**한다(기한을 앞당겨 과대 계상하지 않음).
- `dispFirstSubmitDate`/`dispFirstPostDate`가 있으면 인증/연장으로 보고, 기본 기한과 "인증일 + 2년" 중 **늦은 날짜**를 적용한다.

## `delay_risk_score` 산출 로직 (시험별, v1.0, 결정적·감사 가능)

```
delay_risk_score = min(100, deadline_points + phase_boost + violation_boost + sponsor_class_boost + enrollment_boost)

deadline_points (days_until_results_due 기준; 음수 = 초과)
  초과 731일+ 70 · 366–730 60 · 181–365 50 · 91–180 40 · 1–90 30
  마감 0–7일 35 · 8–14 28 · 15–30 20 · 31–60 10 · 61–90 5 · 90일+ 0
phase_boost          PHASE3 15 · PHASE4 12 · PHASE2 8 · PHASE1/EARLY_PHASE1 4 · NA 2
violation_boost      fdaaa801Violation=true(위반 주석) 20
sponsor_class_boost  INDUSTRY 8 · NIH/FED/OTHER_GOV 3
enrollment_boost     ≥500 8 · 100–499 5 · 1–99 2

밴드:  critical 85–100 · high 60–84 · medium 40–59 · low 20–39 · informational 0–19
조치:  critical ESCALATE · high INVESTIGATE · medium REVIEW · low MONITOR · informational TRACK
```

- 각 레코드에 `delay_risk.components`(deadline_points / phase_boost / violation_boost / sponsor_class_boost / enrollment_boost / raw_total / capped)와
  `reasons[]`, `recommended_action{code, summary}`가 함께 온다.
- 예: 2015-08 완료(월 단위 → 2015-08-31), 결과 미제출, Phase 3, 등록 90,000명 → 70(초과 3,766일) + 15 + 0 + 0 + 8 = **93 (critical)**.

## `compliance_risk_score` 산출 로직 (스폰서별, v1.0)

```
compliance_risk_score = min(100, overdue_exposure + missing_results_ratio + overdue_severity + violation_signal)

overdue_exposure       = round(55 * overdue_candidates_total / closed_studies_total)
missing_results_ratio  = round(25 * missing_results_total    / closed_studies_total)
overdue_severity       = 스캔 샘플의 최장 overdue_days: 1–89 3 · 90–179 6 · 180–364 10 · 365–729 15 · 730+ 20
violation_signal       = 위반 주석 스캔 1–2건 5 · 3건+ 10
```

- `closed_studies_total` / `missing_results_total` / `overdue_candidates_total`은 모두 ClinicalTrials.gov `countTotal=true`의 **정확한 업스트림 카운트**.
- `overdue_severity`·`violation_signal`은 스캔 샘플(`max_studies_scan`, 기본 300) 기준이며 `evidence`·`risk.components`에 명시된다.
- 밴드·`action_required` 코드는 위 밴드 표와 같고(`ACT_NOW` → `REVIEW_NOW` → `PLAN_ACTION` → `MONITOR` → `INFORMATIONAL`),
  `summary.action_required.steps[]`에 조치 단계가 온다.
- 예: Pfizer(2026-12-23 기준) — 종료 3,050 · 미제출 1,204 · 기한 초과 후보 1,148 · 샘플 최장 3,067일 →
  21 + 10 + 20 + 0 = **51 (medium, PLAN_ACTION)**.

## 업스트림 쿼리 (ClinicalTrials.gov API v2)

```
GET https://clinicaltrials.gov/api/v2/studies
  ?filter.advanced=AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false
                    AND AREA[PrimaryCompletionDate]RANGE[MIN,2025-12-23]
   [AND AREA[Phase](PHASE2 OR PHASE3)] [AND AREA[LeadSponsorClass]INDUSTRY] [AND AREA[FDAAA801Violation]true]
  &filter.overallStatus=COMPLETED,TERMINATED,WITHDRAWN
  &sort=EnrollmentCount:desc          (또는 PrimaryCompletionDate:desc|asc)
  &fields=NCTId,BriefTitle,...,HasResults   (38개 piece)
  &pageSize=100 &countTotal=true [&pageToken=...]
```

- `pageToken` 커서 페이징으로 `max_studies_scan`까지 스캔. 업스트림 응답은 5분 인프로세스 캐시(`CACHE_TTL_SECONDS`).
- 스폰서 위험은 추가로 `query.lead=<sponsor>` + `AREA[StudyType]INTERVENTIONAL` 카운트 2회(종료 총수, 기한 초과 후보)를 조회한다.

## 로컬 실행

```bash
cd monetization_2500/rapidapi-07-clinical-trials-radar
pip install -r requirements-dev.txt
python3 -m pytest -q                 # 167건 (모의 160 + 라이브 7)
python3 -m pytest -q -m "not live"   # 오프라인 (실제 ClinicalTrials.gov 응답 픽스처 재생)
uvicorn app.main:app --reload --port 8000
# http://127.0.0.1:8000/docs
curl -s "http://127.0.0.1:8000/v1/overdue-results?limit=5"
curl -s "http://127.0.0.1:8000/v1/sponsor-risk?sponsor=Pfizer&limit=5"
curl -s "http://127.0.0.1:8000/v1/upcoming-completions?days_ahead=90&limit=5"
python3 scripts/build_docs.py        # docs/openapi.json + docs/SAMPLE_OUTPUT.md 재생성 (전체 pytest + 라이브 캡처)
python3 scripts/capture_fixtures.py  # tests/fixtures 재캡처 (선택)
```

## 배포 (무료)

### Render

저장소 루트에 `render.yaml` 포함 (service name `clinical-trials-compliance-radar-api`, free, singapore).
Render → New → Blueprint → 이 저장소 선택:

- Build: `pip install -r requirements.txt`
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Health: `/health`
- 무료 플랜: 15분 유휴 후 슬립, 첫 요청 ~30–60초 콜드스타트.

### Docker

```bash
docker build -t clinical-trials-compliance-radar-api .
docker run -p 8000:8000 -e PORT=8000 clinical-trials-compliance-radar-api
```

### 환경변수

| 변수 | 설명 |
| --- | --- |
| `RAPIDAPI_PROXY_SECRET` | (선택) 설정하면 비즈니스 엔드포인트에 `X-RapidAPI-Proxy-Secret` 헤더 필수. RapidAPI Secret Headers와 동일 값. 미설정 시 비활성. `/health`·`/`는 항상 공개. |
| `CACHE_TTL_SECONDS` | (선택) ClinicalTrials.gov API 응답 인프로세스 캐시 TTL(초), 기본 300. 0이면 비활성. |

## 마켓플레이스 등록

- **RapidAPI** (제출 전 초안): `RAPIDAPI_LISTING.md` + `docs/openapi.json` 업로드 (Free 20/mo · Pro $19/mo 1,000 · Ultra $49/mo 5,000)
- **API.market** (**In Review**, 2026-12-24 재제출): `API_MARKET_LISTING.md` + `docs/openapi.json` (operationId 고정 → MCP 툴 자동 생성, 20% 수수료·당일 정산)
- **Zyla**: 같은 `docs/openapi.json` 사용

## 소스·한계 (정직 고지)

- 단일 공식 소스: ClinicalTrials.gov API v2 (`https://clinicaltrials.gov/api/v2/studies`) — 무인증·퍼블릭 도메인.
  로그인·쿠키·HTML 스크레이핑 없음. 상태 저장 없음(무상태), 업스트림 응답만 5분 인프로세스 캐시.
- **결과 미제출은 위반의 '신호'이지 FDAAA 801 위반 확정이 아니다.** 적용 대상(미국 거점·의약품/기기·중재시험),
  면제(`resultsWaived`), 인증/연장(`dispFirstSubmitDate`/`dispFirstPostDate`) 여부를 확인해야 한다.
- `overdue_candidates_total`은 업스트림의 정확한 카운트(종료·`hasResults=false`·PCD ≤ as_of−1년)로, 면제·연장을 반영하지 않은 상한이다.
  스폰서 점수의 비율 항목은 이 상한을 사용하고, 스캔 샘플에서 면제·연장을 반영한 `overdue_studies` 목록을 함께 제공한다.
- `overdue_severity`·`violation_signal`은 스캔 샘플(기본 300건) 기준이다. 깊은 스캔은 `max_studies_scan`을 올리면 되고,
  응답 `evidence.truncated`·`upstream_total_count`로 범위를 확인할 수 있다.
- 부분 날짜(월 단위)는 말일로 해석한다. `as_of`를 고정하면 결과를 재현할 수 있다.
- 법률 자문이 아니다. 각 레코드의 `nct_url` 원문으로 확인할 것.

## 구조

```
app/main.py             FastAPI 앱, 쿼리 파라미터 정의, 봉투, 선택적 프록시 시크릿 가드
app/radar.py            정규화·FDAAA 801 기한 계산·delay_risk_score·compliance_risk_score·3개 엔드포인트 오케스트레이션
app/sources.py          ClinicalTrials.gov API v2 클라이언트(캐시·재시도) + TTL 캐시
tests/test_api.py       pytest 167건 (모의 160 + 라이브 7)
tests/fixtures/         실제 ClinicalTrials.gov 응답 캡처 (지연 스캔 40, 스폰서 스캔 40/카운트 2, 완료 임박 40, 기한 임박 40, 위반 11)
docs/openapi.json       정적 OpenAPI 3.1 스키마 (3곳 마켓 공용)
docs/SAMPLE_OUTPUT.md   실제 라이브 요청/응답 JSON + pytest 결과
scripts/build_docs.py   docs 재생성 스크립트
scripts/capture_fixtures.py  테스트 픽스처 재캡처 스크립트
render.yaml / Dockerfile / requirements.txt / pytest.ini
```
