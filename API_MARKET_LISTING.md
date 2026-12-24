# API.market Listing — ClinicalTrials.gov Sponsor Compliance & Delay Radar API

> Status (2026-12-25): submitted to API.market — **In Review** (re-submitted 2026-12-24). Active plans: **Free trial** $0 · 50 calls / 7 days (HARD) · **Pro** $19/mo · 1,000 · **Ultra** $49/mo · 5,000. Live health: https://clinical-trials-radar-api.onrender.com/health · Catalog: https://tehygh-hue.github.io/b2b-api-mcp-hub/#clinical-trials-radar

English listing copy for API.market (20% fee, same-day payout, auto-generated MCP endpoint from OpenAPI).

## Listing fields

| Field | Value |
| --- | --- |
| **Name** | ClinicalTrials.gov Sponsor Compliance & Delay Radar API |
| **Tagline** | Catch clinical trials with overdue results — FDAAA 801 signals, D-day/overdue days, 0–100 sponsor compliance risk, MCP-ready |
| **Category** | Health / Clinical Trials Data (secondary: Compliance, Legal, Life Sciences, Finance) |
| **Tags** | clinicaltrials.gov, clinical trials, fdaaa 801, results reporting, compliance, pharma, biotech, sponsor, overdue, due date, risk score, due diligence, cro, legal, regulatory, mcp, ai-agent |
| **OpenAPI spec** | `docs/openapi.json` (OpenAPI 3.1, stable operationIds) |
| **Base URL for listing** | `https://clinical-trials-radar-api.onrender.com` |
| **Health check** | `GET /health` |
| **Auth** | API.market managed key (the header API.market shows in your dashboard, e.g. `Authorization: Bearer $API_MARKET_KEY`) |

## Short description (≤ 160 chars)

Find clinical trials with overdue results on ClinicalTrials.gov and score sponsor compliance risk (0–100), MCP-ready.

## Long description

**One call tells an AI agent, investor or pharma compliance team which clinical trials are late to post results — and how risky the sponsor looks.**

ClinicalTrials.gov Sponsor Compliance & Delay Radar API sits on top of the **official, keyless ClinicalTrials.gov API v2**
(U.S. National Library of Medicine, public domain). It turns raw study-registry records into a **decision layer**:

- **`GET /v1/overdue-results`** — completed / terminated / withdrawn **interventional** studies with `hasResults = false`
  whose primary completion date is older than the FDAAA 801 1-year results window. Each record carries:
  - `primary_completion_date`, `primary_completion_date_type` (ACTUAL / ESTIMATED), **D-day `days_to_primary_completion`**
  - `results_due_date`, certification/extension-aware `effective_results_due_date`, `days_until_results_due`, **`overdue_days`**
  - `results_status` (`not_submitted` · `certification_or_extension` · `waived` · `posted`)
  - FDAAA 801 violation flag + `violation_events[]` (`VIOLATION_IDENTIFIED`, `CORRECTION_CONFIRMED`, …)
  - **`delay_risk_score` (0–100)** + `delay_risk_band` + auditable `delay_risk.components`
  - `recommended_action{code, summary}` and the `nct_url` source link
- **`GET /v1/sponsor-risk`** — one sponsor, one **`compliance_risk_score` (0–100)**: exact upstream counts of closed
  studies / missing results / past-deadline candidates, plus a scanned sample of missing-results studies. Returns
  `components` (overdue exposure 55 max · missing-results ratio 25 max · overdue severity 20 max · violation signal 10 max),
  `reasons[]`, `action_required` steps and the sponsor's `overdue_studies[]`.
- **`GET /v1/upcoming-completions`** — a D-day calendar for the next `days_ahead` days: active studies whose
  `primaryCompletionDate` falls inside the window, and closed studies whose 1-year results deadline lands inside it.

### Endpoints

| Method | Path | operationId (MCP tool name) | What it does |
| --- | --- | --- | --- |
| GET | `/health` | `health_check` | Liveness probe |
| GET | `/v1/overdue-results` | `overdue_results_radar` | Overdue-results studies ranked by delay risk |
| GET | `/v1/sponsor-risk` | `sponsor_compliance_risk` | Sponsor compliance risk score + overdue study list |
| GET | `/v1/upcoming-completions` | `upcoming_completion_radar` | D-day calendar of completions and results deadlines |

### MCP-ready (AI agents can call and pay per call)

The OpenAPI spec uses stable `operationId`s, complete parameter schemas and rich descriptions, so API.market can
auto-generate an MCP endpoint (Streamable HTTP). The operations become these MCP tools:

| MCP tool | Input (query parameters) |
| --- | --- |
| `overdue_results_radar` | `{sponsor?, sponsor_scope?, condition?, phase?, sponsor_class?, status?, min_overdue_days?, max_overdue_days?, include_waived?, violation_only?, scan_sort?, limit?, max_studies_scan?, as_of?}` |
| `sponsor_compliance_risk` | `{sponsor (required), sponsor_scope?, phase?, sponsor_class?, status?, limit?, max_studies_scan?, as_of?}` |
| `upcoming_completion_radar` | `{days_ahead?, sponsor?, sponsor_scope?, condition?, phase?, sponsor_class?, status?, include_completions?, include_results_deadlines?, limit?, max_studies_scan?, as_of?}` |
| `health_check` | none |

Suggested MCP tool description overrides (if API.market lets you edit them):

> **overdue_results_radar** — Find interventional clinical trials on ClinicalTrials.gov that have no posted results
> (`hasResults=false`) and are past the FDAAA 801 1-year results deadline. Returns nct_id, primary_completion_date,
> D-day, overdue_days, effective_results_due_date, certification/extension status, FDAAA 801 violation flag,
> delay_risk_score (0–100) and recommended_action, sorted by risk. Filter by sponsor, condition, phase, sponsor class,
> overdue window (min_overdue_days / max_overdue_days) or violation_only.

> **sponsor_compliance_risk** — Score a sponsor's results-reporting compliance (0–100 compliance_risk_score) from
> ClinicalTrials.gov: exact counts of closed interventional studies, studies with no results and studies past the
> 1-year deadline, plus a scanned sample with the sponsor's highest-risk overdue studies. Returns components, reasons,
> band and action steps.

> **upcoming_completion_radar** — D-day calendar for the next N days: active interventional studies whose
> primaryCompletionDate lands inside the window, and closed studies without results whose 1-year FDAAA 801 results
> deadline lands inside it.

Every response is a self-describing JSON envelope: `api_version`, `service`, `endpoint`, `request_id`, `generated_at`,
`query`, `as_of`, `summary`, the result lists, `evidence` (upstream query strings, pages fetched, `truncated`, total
counts) and `disclaimer`. No state is stored between calls and no login is needed. `as_of=YYYY-MM-DD` pins the reference
date used for D-day and overdue math (default: today in U.S. Eastern Time).

## Pricing plans (API.market)

| Plan | Price | Quota | Notes |
| --- | --- | --- | --- |
| **Free trial** | $0 | 50 calls / 7 days (HARD) | Evaluation, single sponsor lookup |
| **Pro** | $19 / mo | 1,000 requests / month | BD / investor diligence, weekly overdue sweeps, Slack bots |
| **Ultra** | $49 / mo | 5,000 requests / month | Compliance automation, daily agent polling, portfolio monitoring |

Suggested rate limit: Free 1 req/s, Pro/Ultra 5 req/s. Upstream responses are cached in-process for 5 minutes
(`CACHE_TTL_SECONDS`), so repeated agent calls over the same window are cheap.

## Example requests

### Largest overdue trials, ranked by delay risk (top 10)

```bash
curl -s "https://clinical-trials-radar-api.onrender.com/v1/overdue-results?limit=10" \
  -H "Authorization: Bearer $API_MARKET_KEY"
```

### Overdue 1–2 years, most recently completed first

```bash
curl -s "https://clinical-trials-radar-api.onrender.com/v1/overdue-results?min_overdue_days=365&max_overdue_days=730&scan_sort=recent&limit=10" \
  -H "Authorization: Bearer $API_MARKET_KEY"
```

### Only studies with an FDAAA 801 violation annotation

```bash
curl -s "https://clinical-trials-radar-api.onrender.com/v1/overdue-results?violation_only=true&limit=10" \
  -H "Authorization: Bearer $API_MARKET_KEY"
```

### One sponsor's compliance risk score

```bash
curl -s "https://clinical-trials-radar-api.onrender.com/v1/sponsor-risk?sponsor=Pfizer&limit=10" \
  -H "Authorization: Bearer $API_MARKET_KEY"
```

### Sponsor + condition + phase filters

```bash
curl -s "https://clinical-trials-radar-api.onrender.com/v1/overdue-results?sponsor=Pfizer&phase=PHASE3&sponsor_class=INDUSTRY&limit=10" \
  -H "Authorization: Bearer $API_MARKET_KEY"
```

### D-day calendar: next 90 days of completions and results deadlines

```bash
curl -s "https://clinical-trials-radar-api.onrender.com/v1/upcoming-completions?days_ahead=90&limit=10" \
  -H "Authorization: Bearer $API_MARKET_KEY"
```

## Sample response excerpt (`GET /v1/overdue-results?limit=1`, live capture 2026-12-23, top record, truncated)

```json
{
  "api_version": "1.0.0",
  "service": "clinical-trials-compliance-radar",
  "endpoint": "overdue_results_radar",
  "as_of": "2026-12-23",
  "summary": {
    "studies_scanned": 300,
    "overdue_studies_matched": 300,
    "records_returned": 1,
    "upstream_overdue_candidates": 209326,
    "truncated": true,
    "highest_delay_risk_score": 100,
    "delay_risk_band_counts": {"critical": 52, "high": 237, "medium": 11, "low": 0, "informational": 0}
  },
  "overdue_results": [
    {
      "nct_id": "NCT01528449",
      "brief_title": "Babesia Testing in Blood Donors",
      "nct_url": "https://clinicaltrials.gov/study/NCT01528449",
      "overall_status": "COMPLETED",
      "phases": ["PHASE3"],
      "lead_sponsor": {"name": "Imugen", "class": "INDUSTRY"},
      "enrollment": {"count": 90116, "type": "ACTUAL"},
      "primary_completion_date": "2014-09",
      "primary_completion_date_precision": "month",
      "days_to_primary_completion": -4467,
      "results_due_date": "2015-09-30",
      "effective_results_due_date": "2015-09-30",
      "days_until_results_due": -4102,
      "overdue_days": 4102,
      "results_status": "not_submitted",
      "has_results": false,
      "fdaaa801_violation": false,
      "delay_risk_score": 100,
      "delay_risk_band": "critical",
      "delay_risk": {
        "components": {
          "deadline_points": {"points": 70, "basis": "results overdue by 4102 day(s)"},
          "phase_boost": {"points": 15, "phases": ["PHASE3"]},
          "violation_boost": {"points": 0, "fdaaa801_violation": false},
          "sponsor_class_boost": {"points": 8, "lead_sponsor_class": "INDUSTRY"},
          "enrollment_boost": {"points": 8, "enrollment_count": 90116},
          "raw_total": 101,
          "capped": true
        },
        "reasons": ["results overdue by 4102 day(s)", "phase PHASE3", "lead sponsor class INDUSTRY", "enrollment 90116"]
      },
      "recommended_action": {
        "code": "ESCALATE",
        "summary": "Results overdue by 4102 day(s) past the 2015-09-30 deadline with no results posted — verify FDAAA 801 applicability and submission status."
      }
    }
  ]
}
```

Sponsor risk excerpt (`GET /v1/sponsor-risk?sponsor=Pfizer`, live capture 2026-12-23):

```json
{
  "sponsor": {"query": "Pfizer", "resolved_name": "Pfizer", "class": "INDUSTRY"},
  "summary": {
    "compliance_risk_score": 51,
    "risk_band": "medium",
    "closed_studies_total": 3050,
    "results_posted_count": 1846,
    "missing_results_total": 1204,
    "overdue_candidates_total": 1148,
    "not_yet_due_total": 56,
    "results_posting_rate": 0.6052,
    "overdue_rate": 0.3764,
    "action_required": {"code": "PLAN_ACTION", "priority": "P2"}
  },
  "risk": {
    "compliance_risk_score": 51,
    "risk_band": "medium",
    "components": {
      "overdue_exposure": {"points": 21, "overdue_candidates": 1148, "closed_studies_total": 3050, "ratio": 0.3764, "max_points": 55},
      "missing_results_ratio": {"points": 10, "missing_results_total": 1204, "closed_studies_total": 3050, "ratio": 0.3948, "max_points": 25},
      "overdue_severity": {"points": 20, "max_overdue_days_scanned": 3340},
      "violation_signal": {"points": 0, "violation_flagged_studies_scanned": 0},
      "raw_total": 51,
      "capped": false
    }
  }
}
```

Full live request/response pairs for every endpoint are in `docs/SAMPLE_OUTPUT.md`.

## Scoring model (v1.0, auditable)

```
per-study delay_risk_score = min(100, deadline_points + phase_boost + violation_boost + sponsor_class_boost + enrollment_boost)

deadline_points (days_until_results_due; negative = overdue)
  overdue 731+ 70 · 366–730 60 · 181–365 50 · 91–180 40 · 1–90 30
  due 0–7 d 35 · 8–14 d 28 · 15–30 d 20 · 31–60 d 10 · 61–90 d 5 · 90+ d 0
phase_boost          PHASE3 15 · PHASE4 12 · PHASE2 8 · PHASE1/EARLY_PHASE1 4 · NA 2
violation_boost      FDAAA 801 violation annotation 20
sponsor_class_boost  INDUSTRY 8 · NIH/FED/OTHER_GOV 3
enrollment_boost     ≥500 8 · 100–499 5 · 1–99 2

sponsor compliance_risk_score = min(100, overdue_exposure + missing_results_ratio + overdue_severity + violation_signal)
  overdue_exposure      round(55 * overdue_candidates_total / closed_studies_total)
  missing_results_ratio round(25 * missing_results_total    / closed_studies_total)
  overdue_severity      max overdue days in scan: 1–89 3 · 90–179 6 · 180–364 10 · 365–729 15 · 730+ 20
  violation_signal      violation-annotated studies in scan: 1–2 → 5 · 3+ → 10

deadline rule  results_due = primaryCompletionDate + 1 year;
               with certification/extension (dispFirstSubmitDate/PostDate) the later of that and certification date + 2 years
               partial dates (YYYY-MM) are evaluated at the END of the period (never overstated)

bands:   critical 85–100 · high 60–84 · medium 40–59 · low 20–39 · informational 0–19
actions: critical ACT_NOW · high REVIEW_NOW · medium PLAN_ACTION · low MONITOR · informational INFORMATIONAL
per-study recommended_action: ESCALATE · INVESTIGATE · REVIEW · MONITOR · TRACK
```

## What it can and cannot do (be honest with buyers)

- **Informational only — not legal advice.** A missing results record is a *risk signal*, not proof of an FDAAA 801
  violation. Applicability (U.S. sites, drug/device/biologic, interventional), waivers and extensions all matter —
  verify the study record (`nct_url`).
- `overdue_candidates_total` is an exact upstream count (closed, `hasResults=false`, primary completion date ≤ as_of − 1
  year) that does not yet account for waivers/extensions; the scanned sample does. `overdue_severity` and
  `violation_signal` come from the scanned sample (`max_studies_scan`, default 300 most relevant studies by scan order).
- `scan_sort=enrollment` (default) scans the largest trials first so results are the most material overdue studies;
  use `recent` / `oldest` and `min_overdue_days` / `max_overdue_days` to change the slice. Response reports `truncated`
  and both `studies_scanned` and `upstream_total_count`.
- Data is exactly what the ClinicalTrials.gov API v2 publishes. Month-precision dates are evaluated on the last day of
  the month. No login, no API key needed upstream. Independent tool, not affiliated with the U.S. National Library of
  Medicine or NIH.

## Error codes

| HTTP | When |
| --- | --- |
| 200 | Success |
| 401 | `RAPIDAPI_PROXY_SECRET` set on the server and `X-RapidAPI-Proxy-Secret` missing/wrong |
| 422 | Invalid parameter (unknown phase/status/sponsor_class/scope/scan_sort, `max_overdue_days < min_overdue_days`, out-of-range ints) or the ClinicalTrials.gov API rejected the query (HTTP 400) |
| 503 | ClinicalTrials.gov API unavailable (5xx / 429 after retries) or unusable response |

## API.market publish checklist

1. Import `docs/openapi.json` → confirm 5 operations with the operationIds above.
2. Set pricing (Free / Pro / Ultra) and rate limits.
3. Paste the short/long description from this file.
4. Confirm the base URL is the Render URL of `clinical-trials-compliance-radar-api`.
5. Optionally set `RAPIDAPI_PROXY_SECRET` on Render (not required for API.market's own key handling).
6. Publish and run the three example requests from the dashboard.

## Notes

- `as_of` pins the reference date (default: today in U.S. Eastern Time). Results are reproducible with a fixed `as_of`.
- Upstream cache: 5 minutes per identical query (`CACHE_TTL_SECONDS`); a cold Render free instance takes ~30–60 s to wake.
- `max_studies_scan` caps scan cost (max 1000 → 10 upstream pages); sponsor risk adds two cheap `countTotal` queries.
