# RapidAPI Listing — ClinicalTrials.gov Sponsor Compliance & Delay Radar API

Copy-paste copy for the RapidAPI Hub listing form. Everything below is English (buyer-facing).

## Listing fields

| Field | Value |
| --- | --- |
| **API Name** | ClinicalTrials.gov Sponsor Compliance & Delay Radar API |
| **Title (≤ 50 chars)** | Clinical Trials Compliance & Delay Radar API |
| **One-line summary** | Catch clinical trials with overdue results — FDAAA 801 signals, D-day / overdue days, 0–100 sponsor risk |
| **Category** | Health → Clinical Trials Data (secondary: Legal, Analytics, Finance) |
| **Tags / keywords** | clinicaltrials.gov, clinical trials, fdaaa 801, results reporting, compliance, pharma, biotech, sponsor, overdue, due date, risk score, due diligence, cro, legal, regulatory, mcp |
| **Base URL** | `https://clinical-trials-compliance-radar-api.onrender.com` (replace with your Render URL) |
| **OpenAPI import** | Upload `docs/openapi.json` (RapidAPI → Add API → Import OpenAPI) |
| **Auth** | API Key (RapidAPI managed: `X-RapidAPI-Key` + `X-RapidAPI-Host`) |
| **Proxy secret** | Optional `X-RapidAPI-Proxy-Secret` (set `RAPIDAPI_PROXY_SECRET` on the server and the same value in RapidAPI's Secret Headers) |
| **Health check** | `GET /health` → `{"status":"ok"}` |

## Short description (≤ 160 chars)

Find clinical trials with overdue results on ClinicalTrials.gov and score sponsor compliance risk (0–100), MCP-ready.

## Long description (Markdown for the listing page)

**Know in one call which clinical trials are late to post results on ClinicalTrials.gov — and how risky the sponsor looks.**

ClinicalTrials.gov Sponsor Compliance & Delay Radar API uses the **official, keyless ClinicalTrials.gov API v2**
(U.S. National Library of Medicine, public-domain data) and turns it into a **decision layer**: overdue-results
detection (FDAAA 801 signal), D-day / overdue days by primary completion date, and a deterministic
**`compliance_risk_score` (0–100)** per sponsor. Built for biotech/pharma BD and compliance teams, life-science
investors, CROs, legal/regulatory teams, Slack bots and AI agents.

- **`GET /v1/overdue-results`** — completed / terminated / withdrawn interventional studies with `hasResults=false`
  whose primary completion date is older than the 1-year FDAAA 801 results window:
  - `primary_completion_date`, `primary_completion_date_type` (ACTUAL / ESTIMATED), **D-day `days_to_primary_completion`**
  - `results_due_date` (PCD + 1 year), certification/extension-aware `effective_results_due_date`
  - `days_until_results_due`, **`overdue_days`**, `results_status` (`not_submitted` · `certification_or_extension` · `waived`)
  - `fdaaa801_violation` flag + `violation_events[]` (from ClinicalTrials.gov annotations)
  - **`delay_risk_score` (0–100)** + `delay_risk_band` + auditable `delay_risk.components`, `recommended_action`
  - Filters: `sponsor` (+ `sponsor_scope=lead|any`), `condition`, `phase`, `sponsor_class`, `status`,
    `min_overdue_days` / `max_overdue_days`, `violation_only`, `include_waived`, `scan_sort` (`enrollment` · `recent` · `oldest`),
    `limit`, `max_studies_scan`, `as_of`
- **`GET /v1/sponsor-risk`** — one sponsor → **`compliance_risk_score` (0–100)** with components
  (`overdue_exposure` 55 max · `missing_results_ratio` 25 max · `overdue_severity` 20 max · `violation_signal` 10 max),
  `reasons[]`, `action_required` steps and the sponsor's highest-risk `overdue_studies[]`. Built from three exact
  upstream counts (closed studies, missing results, past-deadline candidates) plus a scanned sample.
- **`GET /v1/upcoming-completions`** — D-day calendar for the next `days_ahead` days: `upcoming_completions[]`
  (active studies with `primaryCompletionDate` in the window) and `results_deadlines_due[]` (closed studies without
  results whose 1-year deadline lands in the window).
- **`as_of=YYYY-MM-DD`** pins the reference date used for D-day / overdue math (default: today in U.S. Eastern Time).

### Requests

| Endpoint | operationId | Key query parameters |
| --- | --- | --- |
| `GET /health` | `health_check` | — |
| `GET /v1/overdue-results` | `overdue_results_radar` | `sponsor`, `sponsor_scope` (lead), `condition`, `phase`, `sponsor_class`, `status` (COMPLETED,TERMINATED,WITHDRAWN), `min_overdue_days` (0), `max_overdue_days`, `include_waived` (false), `violation_only` (false), `scan_sort` (enrollment), `limit` (25), `max_studies_scan` (300), `as_of` |
| `GET /v1/sponsor-risk` | `sponsor_compliance_risk` | `sponsor` (required), `sponsor_scope` (lead), `phase`, `sponsor_class`, `status` (COMPLETED,TERMINATED,WITHDRAWN), `limit` (25), `max_studies_scan` (300), `as_of` |
| `GET /v1/upcoming-completions` | `upcoming_completion_radar` | `days_ahead` (90), `sponsor`, `sponsor_scope` (lead), `condition`, `phase`, `sponsor_class`, `status` (active statuses), `include_completions` (true), `include_results_deadlines` (true), `limit` (25), `max_studies_scan` (300), `as_of` |

### Scoring model (v1.0, auditable)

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

deadline rule  results_due = primaryCompletionDate + 1 year; with certification/extension
               (dispFirstSubmitDate / dispFirstPostDate) the later of that and certification date + 2 years;
               month-precision dates (YYYY-MM) are evaluated at the END of the period

bands:   critical 85–100 · high 60–84 · medium 40–59 · low 20–39 · informational 0–19
actions: critical ACT_NOW · high REVIEW_NOW · medium PLAN_ACTION · low MONITOR · informational INFORMATIONAL
```

### What it can and cannot do (be honest with buyers)

- **Informational only — not legal advice.** A missing results record is a *risk signal*, not proof of an FDAAA 801
  violation: applicability (U.S. sites, drug/device/biologic, interventional), waivers and extensions all matter.
  Verify every item against the linked study record (`nct_url`).
- `overdue_candidates_total` is an exact upstream count (closed, `hasResults=false`, primary completion date ≤ as_of −
  1 year) that does not yet subtract waivers/extensions; the scanned sample does. Severity and violation components
  come from the scan sample (`max_studies_scan`, default 300).
- The default scan order (`scan_sort=enrollment`) scans the largest trials first so results are the most material
  overdue studies. Use `recent` / `oldest`, `min_overdue_days` / `max_overdue_days` to choose a different slice.
  Response reports `truncated`, `studies_scanned` and `upstream_total_count`.
- No login, no API key needed upstream. Independent tool, not affiliated with the U.S. National Library of Medicine or NIH.

## Endpoints

| Method | Path | operationId | Purpose |
| --- | --- | --- | --- |
| GET | `/health` | `health_check` | Liveness probe |
| GET | `/` | `service_index` | Service metadata + scoring model |
| GET | `/v1/overdue-results` | `overdue_results_radar` | Overdue-results studies ranked by delay risk |
| GET | `/v1/sponsor-risk` | `sponsor_compliance_risk` | Sponsor compliance risk score + overdue list |
| GET | `/v1/upcoming-completions` | `upcoming_completion_radar` | D-day calendar of completions + results deadlines |

## Pricing plans (RapidAPI)

| Plan | Price | Quota | Notes |
| --- | --- | --- | --- |
| **Basic (Free)** | $0 / mo | 20 requests / month | Evaluation |
| **Pro** | $19 / mo | 1,000 requests / month | BD / investor diligence, weekly sweeps, bots |
| **Ultra** | $49 / mo | 5,000 requests / month | Compliance automation, daily agent polling |

Suggested rate limit: Free 1 req/s, Pro/Ultra 5 req/s.

## Example requests

### 1) Overdue results — highest delay risk (default scan: largest trials first)

```bash
curl -s "https://clinical-trials-compliance-radar-api.onrender.com/v1/overdue-results?limit=10" \
  -H "X-RapidAPI-Key: $RAPIDAPI_KEY" -H "X-RapidAPI-Host: clinical-trials-compliance-radar-api.p.rapidapi.com"
```

### 2) Overdue 1–2 years, most recently completed first

```bash
curl -s "https://clinical-trials-compliance-radar-api.onrender.com/v1/overdue-results?min_overdue_days=365&max_overdue_days=730&scan_sort=recent&limit=10" \
  -H "X-RapidAPI-Key: $RAPIDAPI_KEY" -H "X-RapidAPI-Host: clinical-trials-compliance-radar-api.p.rapidapi.com"
```

### 3) Only FDAAA 801 violation-annotated studies

```bash
curl -s "https://clinical-trials-compliance-radar-api.onrender.com/v1/overdue-results?violation_only=true&limit=10" \
  -H "X-RapidAPI-Key: $RAPIDAPI_KEY" -H "X-RapidAPI-Host: clinical-trials-compliance-radar-api.p.rapidapi.com"
```

### 4) Sponsor compliance risk score

```bash
curl -s "https://clinical-trials-compliance-radar-api.onrender.com/v1/sponsor-risk?sponsor=Pfizer&limit=10" \
  -H "X-RapidAPI-Key: $RAPIDAPI_KEY" -H "X-RapidAPI-Host: clinical-trials-compliance-radar-api.p.rapidapi.com"
```

### 5) D-day calendar for the next 90 days

```bash
curl -s "https://clinical-trials-compliance-radar-api.onrender.com/v1/upcoming-completions?days_ahead=90&limit=10" \
  -H "X-RapidAPI-Key: $RAPIDAPI_KEY" -H "X-RapidAPI-Host: clinical-trials-compliance-radar-api.p.rapidapi.com"
```

## Sample response excerpt (`GET /v1/sponsor-risk?sponsor=Pfizer`, live capture 2026-12-23, truncated)

```json
{
  "api_version": "1.0.0",
  "service": "clinical-trials-compliance-radar",
  "endpoint": "sponsor_compliance_risk",
  "as_of": "2026-12-23",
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
  },
  "overdue_studies": [
    {
      "nct_id": "NCT01938144",
      "overall_status": "WITHDRAWN",
      "phases": ["PHASE3"],
      "overdue_days": 3310,
      "effective_results_due_date": "2017-11-30",
      "results_status": "not_submitted",
      "delay_risk_score": 93,
      "delay_risk_band": "critical"
    }
  ]
}
```

Full live request/response pairs for every endpoint are in `docs/SAMPLE_OUTPUT.md`.

## Error codes

| HTTP | When |
| --- | --- |
| 200 | Success |
| 401 | `RAPIDAPI_PROXY_SECRET` set on the server and `X-RapidAPI-Proxy-Secret` missing/wrong |
| 422 | Invalid parameter (unknown phase/status/sponsor_class/scope/scan_sort, `max_overdue_days < min_overdue_days`, out-of-range ints) or the ClinicalTrials.gov API rejected the query (HTTP 400) |
| 503 | ClinicalTrials.gov API unavailable (5xx / 429 after retries) or unusable response |

## RapidAPI publish checklist

1. Upload `docs/openapi.json` → confirm 5 operations and the operationIds above.
2. Set the Base URL to your Render service (`clinical-trials-compliance-radar-api`).
3. Paste the short and long descriptions from this file.
4. Create plans Free / Pro / Ultra with the quotas above.
5. (Optional) Set `RAPIDAPI_PROXY_SECRET` on Render and the same value in RapidAPI Secret Headers.
6. Test `GET /health` and the five example requests in the RapidAPI console.

## Notes / FAQ

- **Where does the data come from?** The official, keyless ClinicalTrials.gov API v2 (`https://clinicaltrials.gov/api/v2/studies`),
  U.S. National Library of Medicine, public domain.
- **How do you know a result is due?** FDAAA 801: results are due not later than 1 year after the primary completion
  date. A certification/extension (`dispFirstSubmitDate` / `dispFirstPostDate`) can move the deadline to 2 years after
  that date — the later date is used. Month-precision dates are evaluated at the end of the month.
- **Why is `overdue_candidates_total` larger than `overdue_studies[]`?** It is the exact upstream count of closed,
  no-results studies past the 1-year window; the list is the scored sample (`max_studies_scan`). Raise
  `max_studies_scan` (up to 1000) for deeper scans; the response reports `truncated`.
- **Is it fast?** Typical cold call ~0.5–1.5 s (1–6 upstream pages, cached 5 minutes). Cold Render free instance wakes
  in ~30–60 s.
- **Reproducibility?** Pin `as_of=YYYY-MM-DD` to reproduce D-day / overdue math on a given date.
