"""ClinicalTrials.gov Sponsor Compliance & Delay Radar API — FastAPI entry point.

API.market / RapidAPI / Zyla ready: every business endpoint is a plain JSON GET with
query parameters, and the OpenAPI 3.1 schema is served at /openapi.json (a static copy
lives in docs/openapi.json with stable operationIds that become MCP tool names).
"""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request

from . import API_NAME, __version__
from .radar import (
    ACTIVE_STATUSES,
    CLOSED_STATUSES,
    SCORING_MODEL,
    InputError,
    overdue_results_core,
    sponsor_risk_core,
    upcoming_completions_core,
)
from .sources import USER_AGENT, SourceClient, SourceError, UpstreamInputError

try:  # ClinicalTrials.gov is a U.S. service; "today" defaults to U.S. Eastern Time
    from zoneinfo import ZoneInfo

    _EASTERN: Any = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - tz database missing
    _EASTERN = timezone(timedelta(hours=-5))

SOURCES = ["clinicaltrials.gov/api/v2/studies"]

DESCRIPTION = """
**Find clinical trials whose results are overdue on ClinicalTrials.gov and score sponsor-level
compliance risk — one call for an AI agent, biotech BD/investor or pharma compliance team.**

ClinicalTrials.gov Sponsor Compliance & Delay Radar API sits on top of the **official, keyless
ClinicalTrials.gov API v2** (U.S. National Library of Medicine, public domain). It turns raw study
registry records into a **decision layer**:

- **FDAAA 801 results-deadline radar** — completed / terminated interventional studies (WITHDRAWN excluded)
  that have `hasResults = false` and are past the standard "results due 1 year after primary completion date"
  window, with `overdue_days`, `days_until_results_due` and D-day (`days_to_primary_completion`).
- **FDAAA 801 applicability check** — reads `oversightModule.isFdaRegulatedDrug` / `isFdaRegulatedDevice`
  and by default excludes studies where both are false, Phase 1 / Early Phase 1 drug studies, WITHDRAWN
  studies and studies completed before 2008-01-18. Studies with unknown applicability are labelled
  `fdaaa_applicability: unknown` and kept out of the sponsor compliance score. Counts prefixed
  `no_results_past_one_year_deadline_` are timing indicators, not legal violation findings.
- **Certification / extension aware** — when a study carries a certification/extension
  (`dispFirstSubmitDate` / `dispFirstPostDate`) the later of the standard deadline and the
  certification date + 2 years is used as the effective deadline (`effective_results_due_date`).
- **Sponsor-level `compliance_risk_score` (0–100)** — a deterministic, auditable aggregate across a
  sponsor's FDAAA-applicable closed trials: no-results-past-deadline exposure + missing-results ratio +
  deadline severity + FDAAA 801 violation signal, with `components`, `reasons` and `action_required`
  steps. Unknown sponsors return `sponsor_not_found: true` instead of a clean score.
- **Per-study `delay_risk_score` (0–100)** — deadline position + phase + FDAAA 801 violation + sponsor
  class + enrollment, with an auditable `delay_risk.components` breakdown.
- **Upcoming completion & filing calendar** — active studies whose `primaryCompletionDate` lands within
  the next N days (D-day countdown) and closed studies whose 1-year results deadline lands within the
  next N days.

### Endpoints

| Method | Path | operationId (MCP tool name) | Purpose |
| --- | --- | --- | --- |
| GET | `/health` | `health_check` | Liveness probe |
| GET | `/` | `service_index` | Service metadata, scoring model, endpoint list |
| GET | `/v1/overdue-results` | `overdue_results_radar` | Closed interventional studies with missing / overdue results, ranked by delay risk |
| GET | `/v1/sponsor-risk` | `sponsor_compliance_risk` | Sponsor-level `compliance_risk_score` (0–100) and overdue study list |
| GET | `/v1/upcoming-completions` | `upcoming_completion_radar` | D-day calendar of upcoming primary completions and results deadlines |

### How the upstream query works

1. `GET https://clinicaltrials.gov/api/v2/studies` with an Essie `filter.advanced` expression such as
   `AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false AND AREA[PrimaryCompletionDate]RANGE[MIN,2025-12-23]`
   plus `filter.overallStatus` and optional `query.lead` / `query.cond` text queries.
2. Only the needed pieces are requested via `fields=` (about 38 fields), with cursor paging
   (`pageToken`) up to `max_studies_scan` (default 300, max 1000).
3. Every study is normalized, its partial dates (month-precision like `2024-12`) are evaluated at the
   END of the period so deadlines are never overstated, and scored with the fixed rules published at `/`.
4. No state is stored between calls; upstream responses are cached in-process for 5 minutes.

### Honest limits

- **Informational only — not legal advice.** A missing results record is a *risk signal*, not proof of
  an FDAAA 801 violation: applicability (U.S. sites, drug/device/biologic, interventional), waivers and
  extensions all matter. Verify the study record (`nct_url`) before acting.
- `no_results_past_one_year_deadline_total` is an exact upstream count of FDAAA-applicable closed,
  no-results studies past the 1-year window (upstream filter: FDA-regulated drug or device, NOT Phase 1 /
  Early Phase 1, primary completion date on/after 2008-01-18); severity and violation components come
  from the scanned sample (`max_studies_scan`).
- Severity components (max overdue days, violation flags) are computed from the scanned sample
  (`max_studies_scan`, default 300 most recently completed studies). Raise `max_studies_scan` for a
  deeper, slower scan — the response reports `truncated` and the exact `upstream_total_count`.
- The ClinicalTrials.gov API is free and public; no login or API key is needed upstream.
  Independent tool, not affiliated with the U.S. National Library of Medicine or NIH.
"""


# OpenAPI media-type level response examples (reviewer note 2026-12-24)
ROOT_RESPONSE_EXAMPLE = {
    "service": API_NAME,
    "name": "ClinicalTrials.gov Sponsor Compliance & Delay Radar API",
    "version": "1.0.0",
    "endpoints": [
        "GET /health",
        "GET /v1/overdue-results",
        "GET /v1/sponsor-risk",
        "GET /v1/upcoming-completions",
    ],
    "sources": ["clinicaltrials.gov/api/v2/studies"],
    "default_closed_statuses": ["COMPLETED", "TERMINATED"],
}
HEALTH_RESPONSE_EXAMPLE = {
    "status": "ok",
    "service": "clinical-trials-compliance-radar",
    "version": "1.0.0",
    "sources": ["clinicaltrials.gov/api/v2/studies"],
}
OVERDUE_RESPONSE_EXAMPLE = {
    "api_version": "1.0.0",
    "service": "clinical-trials-compliance-radar",
    "endpoint": "overdue_results_radar",
    "request_id": "a1b2c3d4e5f6",
    "generated_at": "2026-12-24T00:00:00Z",
    "as_of": "2026-12-24",
    "query": {
        "statuses": ["COMPLETED", "TERMINATED"],
        "fdaaa_applicable_only": True,
        "limit": 25,
    },
    "summary": {
        "no_results_past_one_year_deadline_matched": 120,
        "upstream_no_results_past_one_year_deadline_candidates": 312,
        "excluded_not_fdaaa_applicable": 18,
        "violation_flagged_studies": 4,
    },
    "overdue_results": [
        {
            "nct_id": "NCT02987270",
            "brief_title": "Example Phase 3 Study",
            "overall_status": "COMPLETED",
            "phases": ["PHASE3"],
            "primary_completion_date": "2015-08",
            "results_due_date": "2016-08-31",
            "effective_results_due_date": "2016-08-31",
            "days_until_results_due": -3766,
            "overdue_days": 3766,
            "results_status": "not_submitted",
            "has_results": False,
            "is_fda_regulated_drug": True,
            "is_fda_regulated_device": False,
            "fdaaa_applicability": "applicable",
            "fdaaa_applicability_reasons": ["isFdaRegulatedDrug=true", "primary completion date 2015-08-31 on/after 2008-01-18"],
            "delay_risk_score": 93,
            "delay_risk_band": "critical",
            "recommended_action": {"code": "ESCALATE"},
        }
    ],
}
SPONSOR_RESPONSE_EXAMPLE = {
    "api_version": "1.0.0",
    "service": "clinical-trials-compliance-radar",
    "endpoint": "sponsor_compliance_risk",
    "request_id": "b2c3d4e5f6a1",
    "generated_at": "2026-12-24T00:00:00Z",
    "sponsor": {
        "query": "Pfizer",
        "resolved_name": "Pfizer",
        "class": "INDUSTRY",
        "matched_names": ["Pfizer"],
        "sponsor_not_found": False,
    },
    "summary": {
        "compliance_risk_score": 14,
        "risk_band": "informational",
        "sponsor_not_found": False,
        "action_required": {"code": "INFORMATIONAL", "priority": "P4"},
        "fdaaa_applicable_only": True,
        "closed_studies_total": 268,
        "missing_results_total": 15,
        "no_results_past_one_year_deadline_total": 3,
        "no_results_past_one_year_deadline_rate": 0.0112,
        "fdaaa_applicable_studies_scanned": 15,
        "unknown_fdaaa_applicability_scanned": 0,
        "no_results_past_one_year_deadline_studies_scanned": 3,
        "count_semantics": "no_results_past_one_year_deadline_* counts are timing indicators, not legal violation findings.",
    },
    "risk": {
        "compliance_risk_score": 14,
        "risk_band": "informational",
        "components": {
            "no_results_past_one_year_deadline_exposure": {"points": 1, "no_results_past_one_year_deadline_count": 3, "closed_studies_total": 268},
            "missing_results_ratio": {"points": 1, "missing_results_total": 15},
            "no_results_past_one_year_deadline_severity": {"points": 2},
            "violation_signal": {"points": 10},
            "raw_total": 14,
            "capped": False,
        },
    },
    "overdue_studies": [],
}
UPCOMING_RESPONSE_EXAMPLE = {
    "api_version": "1.0.0",
    "service": "clinical-trials-compliance-radar",
    "endpoint": "upcoming_completion_radar",
    "request_id": "c3d4e5f6a1b2",
    "generated_at": "2026-12-24T00:00:00Z",
    "summary": {
        "upcoming_completion_count": 10353,
        "upcoming_completions_returned": 25,
        "results_deadline_count": 7,
        "results_deadlines_returned": 5,
        "next_primary_completion_date": "2026-12-24",
        "next_primary_completion_days": 0,
        "next_results_deadline": "2026-12-24",
    },
    "upcoming_completions": [
        {
            "nct_id": "NCT02838602",
            "brief_title": "Example Recruiting Study",
            "overall_status": "RECRUITING",
            "phases": ["PHASE2"],
            "primary_completion_date": "2026-12-24",
            "days_to_primary_completion": 0,
            "results_due_date": "2027-12-24",
            "days_until_results_due": 365,
            "fdaaa_applicability": "applicable",
            "delay_risk_score": 12,
            "delay_risk_band": "informational",
        }
    ],
    "results_deadlines_due": [
        {
            "nct_id": "NCT03995108",
            "brief_title": "Example Closed Study",
            "overall_status": "COMPLETED",
            "phases": ["PHASE3"],
            "primary_completion_date": "2025-12-24",
            "days_until_results_due": 0,
            "effective_results_due_date": "2026-12-24",
            "fdaaa_applicability": "applicable",
            "delay_risk_score": 60,
            "delay_risk_band": "high",
        }
    ],
}

app = FastAPI(
    title="ClinicalTrials.gov Sponsor Compliance & Delay Radar API",
    version=__version__,
    description=DESCRIPTION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    contact={"name": "ClinicalTrials.gov Sponsor Compliance & Delay Radar API"},
    license_info={"name": "Commercial API - API.market listing"},
    servers=[{"url": "/", "description": "Current host (API.market gateway or direct deployment)"}],
    openapi_tags=[
        {"name": "health", "description": "Liveness and service info"},
        {"name": "overdue-results", "description": "Closed interventional studies with missing / overdue results (FDAAA 801 risk signal)"},
        {"name": "sponsor-risk", "description": "Sponsor-level compliance risk score (0-100) and overdue study list"},
        {"name": "upcoming-completions", "description": "D-day calendar of upcoming primary completions and results deadlines"},
    ],
)


def verify_proxy_secret(request: Request) -> None:
    """Optional RapidAPI gateway check.

    When ``RAPIDAPI_PROXY_SECRET`` is set in the environment, business endpoints require the
    matching ``X-RapidAPI-Proxy-Secret`` header (RapidAPI sends it automatically).
    When the variable is unset the check is disabled. The header is read from the raw
    request so it does not appear as an input parameter in the public OpenAPI schema.
    """
    expected = os.environ.get("RAPIDAPI_PROXY_SECRET")
    if not expected:
        return
    supplied = request.headers.get("X-RapidAPI-Proxy-Secret")
    if not supplied or supplied != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing X-RapidAPI-Proxy-Secret header.")


def get_source_client() -> Iterator[SourceClient]:
    """FastAPI dependency: an httpx-backed ClinicalTrials.gov client scoped to one request.

    Tests override this dependency with an ``httpx.MockTransport`` client.
    """
    timeout = httpx.Timeout(30.0, connect=10.0)
    with httpx.Client(
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        follow_redirects=True,
    ) as http:
        yield SourceClient(http)


def _envelope(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "api_version": __version__,
        "service": API_NAME,
        "endpoint": endpoint,
        "request_id": uuid.uuid4().hex[:12],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        **payload,
    }


def _handle_errors(fn, *args, **kwargs) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except (InputError, UpstreamInputError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SourceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _reference_date(as_of: date | None) -> date:
    """Reference date for D-day / overdue math. Default: today in U.S. Eastern Time."""
    if as_of is not None:
        return as_of
    return datetime.now(_EASTERN).date()


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.replace("\n", ",").split(",") if part.strip()]


@app.get(
    "/",
    tags=["health"],
    summary="Service index",
    operation_id="service_index",
    description="Service metadata, version, endpoint list, scoring model and usage notes.",
    responses={
        200: {"description": "Service index", "content": {"application/json": {"example": ROOT_RESPONSE_EXAMPLE}}}
    },
)
def root() -> dict[str, Any]:
    return {
        "service": API_NAME,
        "name": "ClinicalTrials.gov Sponsor Compliance & Delay Radar API",
        "version": __version__,
        "description": (
            "FDAAA 801 results-deadline radar on the official ClinicalTrials.gov API v2: overdue-results detection, "
            "D-day / overdue days by primary completion date, sponsor-level compliance_risk_score (0-100) and "
            "MCP-ready JSON for AI agents."
        ),
        "docs": "/docs",
        "openapi": "/openapi.json",
        "endpoints": [
            "GET /health",
            "GET /v1/overdue-results",
            "GET /v1/sponsor-risk",
            "GET /v1/upcoming-completions",
        ],
        "sources": SOURCES,
        "scoring": SCORING_MODEL,
        "default_closed_statuses": list(CLOSED_STATUSES),
        "default_active_statuses": list(ACTIVE_STATUSES),
        "reference_date_timezone": "America/New_York (override with `as_of`)",
        "disclaimer": (
            "Informational compliance-risk signals from the official ClinicalTrials.gov API v2 (public domain). "
            "Not legal advice. Independent tool, not affiliated with the U.S. National Library of Medicine or NIH."
        ),
    }


@app.get(
    "/health",
    tags=["health"],
    summary="Health check",
    operation_id="health_check",
    description="Liveness probe. Returns status, service name, version and the live source list.",
    responses={
        200: {"description": "Liveness probe", "content": {"application/json": {"example": HEALTH_RESPONSE_EXAMPLE}}}
    },
)
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": API_NAME,
        "version": __version__,
        "sources": SOURCES,
    }


@app.get(
    "/v1/overdue-results",
    tags=["overdue-results"],
    summary="Overdue clinical-trial results ranked by delay risk (FDAAA 801 signal)",
    operation_id="overdue_results_radar",
    description=(
        "Scan completed / terminated / withdrawn interventional studies with `hasResults = false` whose primary "
        "completion date is older than the FDAAA 801 1-year results window (optionally narrowed with "
        "`min_overdue_days` / `max_overdue_days`). Each record carries `primary_completion_date`, D-day "
        "(`days_to_primary_completion`), `results_due_date`, `effective_results_due_date` (certification/extension "
        "aware), `days_until_results_due`, `overdue_days`, `results_status` (`not_submitted`, "
        "`certification_or_extension`, `waived`), FDAAA 801 violation annotations and a deterministic "
        "`delay_risk_score` (0-100) with an auditable `delay_risk.components` breakdown. Results are sorted by "
        "`delay_risk_score` descending."
    ),
    dependencies=[Depends(verify_proxy_secret)],
    response_description=(
        "Summary counts, top sponsors in the scanned set, delay-risk-ranked study records and evidence "
        "(upstream query, pages, truncation)."
    ),
    responses={
        200: {
            "description": "Summary counts, delay-risk-ranked study records and evidence.",
            "content": {"application/json": {"example": OVERDUE_RESPONSE_EXAMPLE}},
        }
    },
)
def overdue_results(
    sponsor: str | None = Query(
        None,
        max_length=200,
        description="Lead-sponsor text search (or any sponsor/collaborator when `sponsor_scope=any`), e.g. `Pfizer`.",
        examples=["Pfizer"],
    ),
    sponsor_scope: str = Query(
        "lead",
        description="Sponsor search scope: `lead` (default) searches the lead sponsor; `any` searches sponsors and collaborators.",
    ),
    condition: str | None = Query(
        None, max_length=200, description="Condition / disease text search, e.g. `glioblastoma`.", examples=["glioblastoma"]
    ),
    phase: str | None = Query(
        None,
        description="Comma-separated phases: EARLY_PHASE1, PHASE1, PHASE2, PHASE3, PHASE4, NA.",
        examples=["PHASE3,PHASE4"],
    ),
    sponsor_class: str | None = Query(
        None,
        description="Comma-separated lead-sponsor classes: INDUSTRY, NIH, FED, OTHER_GOV, NETWORK, OTHER, AMBIG, UNKNOWN, INDIV.",
        examples=["INDUSTRY"],
    ),
    status: str = Query(
        "COMPLETED,TERMINATED",
        description="Comma-separated overall statuses to include (default COMPLETED,TERMINATED — WITHDRAWN studies have no results obligation and are excluded).",
    ),
    min_overdue_days: int = Query(
        0, ge=0, le=3650, description="Only return studies overdue by at least this many days past the results deadline (default 0 = any overdue)."
    ),
    max_overdue_days: int | None = Query(
        None, ge=1, le=7300, description="Only return studies overdue by at most this many days (optional window upper bound)."
    ),
    include_waived: bool = Query(
        False, description="Include studies whose results were waived (`resultsWaived=true`) — excluded by default because no results are due."
    ),
    fdaaa_applicable_only: bool = Query(
        True,
        description=(
            "When true (default), exclude studies where FDAAA 801 does not apply: isFdaRegulatedDrug=false AND "
            "isFdaRegulatedDevice=false, Phase 1 / Early Phase 1 drug studies, WITHDRAWN studies and studies with "
            "primary completion date before 2008-01-18. Studies with unknown applicability are labelled "
            "`fdaaa_applicability: unknown`."
        ),
    ),
    violation_only: bool = Query(
        False, description="Only studies carrying an FDAAA 801 violation annotation (`fdaaa801Violation=true`)."
    ),
    scan_sort: str = Query(
        "enrollment",
        description=(
            "Upstream scan order before scoring: `enrollment` (default — largest trials first, most material overdue studies), "
            "`recent` (most recently completed first) or `oldest` (longest-overdue first)."
        ),
    ),
    limit: int = Query(25, ge=1, le=100, description="Maximum study records returned (default 25)."),
    max_studies_scan: int = Query(
        300, ge=1, le=1000, description="Maximum upstream study records scanned (default 300)."
    ),
    as_of: date | None = Query(
        None, description="Reference date for D-day and overdue math (YYYY-MM-DD). Default: today in U.S. Eastern Time."
    ),
    sc: SourceClient = Depends(get_source_client),
) -> dict[str, Any]:
    today = _reference_date(as_of)
    payload = _handle_errors(
        overdue_results_core,
        sc,
        today,
        sponsor=sponsor,
        sponsor_scope=sponsor_scope,
        condition=condition,
        phases=_split_csv(phase),
        sponsor_classes=_split_csv(sponsor_class),
        statuses=_split_csv(status),
        min_overdue_days=min_overdue_days,
        max_overdue_days=max_overdue_days,
        include_waived=include_waived,
        violation_only=violation_only,
        fdaaa_applicable_only=fdaaa_applicable_only,
        scan_sort=scan_sort,
        limit=limit,
        max_studies_scan=max_studies_scan,
    )
    return _envelope("overdue_results_radar", payload)


@app.get(
    "/v1/sponsor-risk",
    tags=["sponsor-risk"],
    summary="Sponsor-level compliance_risk_score (0-100) and overdue study list",
    operation_id="sponsor_compliance_risk",
    description=(
        "Aggregate a sponsor's closed interventional studies on ClinicalTrials.gov: exact upstream counts of closed "
        "studies, studies without posted results and studies past the 1-year results deadline, plus a scanned "
        "sample of missing-results studies. Returns a deterministic `compliance_risk_score` (0-100) built from "
        "`overdue_exposure` (55 max) + `missing_results_ratio` (25 max) + `overdue_severity` (20 max) + "
        "`violation_signal` (10 max), with auditable components, reasons, `action_required` steps, and the top "
        "overdue studies ranked by per-study `delay_risk_score`."
    ),
    dependencies=[Depends(verify_proxy_secret)],
    response_description=(
        "Sponsor identity, compliance_risk_score with components and action steps, exact upstream counts, "
        "overdue study records and evidence (three upstream queries)."
    ),
    responses={
        200: {
            "description": "Sponsor identity, compliance_risk_score with components, counts, overdue study records and evidence.",
            "content": {"application/json": {"example": SPONSOR_RESPONSE_EXAMPLE}},
        }
    },
)
def sponsor_risk(
    sponsor: str = Query(
        ...,
        min_length=2,
        max_length=200,
        description="Sponsor name to evaluate, e.g. `Pfizer` or `Mayo Clinic`.",
        examples=["Pfizer"],
    ),
    sponsor_scope: str = Query(
        "lead",
        description="Sponsor search scope: `lead` (default) searches the lead sponsor; `any` searches sponsors and collaborators.",
    ),
    phase: str | None = Query(None, description="Comma-separated phases filter: EARLY_PHASE1, PHASE1, PHASE2, PHASE3, PHASE4, NA."),
    sponsor_class: str | None = Query(None, description="Comma-separated lead-sponsor classes filter."),
    status: str = Query(
        "COMPLETED,TERMINATED",
        description="Comma-separated overall statuses that count as closed studies (default COMPLETED,TERMINATED — WITHDRAWN excluded).",
    ),
    fdaaa_applicable_only: bool = Query(
        True,
        description=(
            "When true (default), count only FDAAA 801 applicable closed studies (isFdaRegulatedDrug or "
            "isFdaRegulatedDevice true, not Phase 1 drug-only, completed on/after 2008-01-18, not WITHDRAWN). "
            "Studies with unknown applicability are labelled but kept out of the sponsor score."
        ),
    ),
    limit: int = Query(25, ge=1, le=100, description="Maximum overdue study records returned (default 25)."),
    max_studies_scan: int = Query(
        300, ge=1, le=1000, description="Maximum upstream missing-results study records scanned for detail (default 300)."
    ),
    as_of: date | None = Query(
        None, description="Reference date for overdue math (YYYY-MM-DD). Default: today in U.S. Eastern Time."
    ),
    sc: SourceClient = Depends(get_source_client),
) -> dict[str, Any]:
    today = _reference_date(as_of)
    payload = _handle_errors(
        sponsor_risk_core,
        sc,
        today,
        sponsor=sponsor,
        sponsor_scope=sponsor_scope,
        phases=_split_csv(phase),
        sponsor_classes=_split_csv(sponsor_class),
        statuses=_split_csv(status),
        fdaaa_applicable_only=fdaaa_applicable_only,
        limit=limit,
        max_studies_scan=max_studies_scan,
    )
    return _envelope("sponsor_compliance_risk", payload)


@app.get(
    "/v1/upcoming-completions",
    tags=["upcoming-completions"],
    summary="D-day calendar: upcoming primary completions and results deadlines",
    operation_id="upcoming_completion_radar",
    description=(
        "Two lists for the next `days_ahead` days. `upcoming_completions[]`: active interventional studies whose "
        "`primaryCompletionDate` falls inside the window, with D-day (`days_to_primary_completion`), "
        "`results_due_date` and `days_until_results_due` — sorted by D-day ascending. `results_deadlines_due[]`: "
        "closed studies with `hasResults=false` whose 1-year FDAAA 801 results deadline falls inside the window "
        "(certification/extension aware), each with `days_until_results_due` and `delay_risk_score`, sorted by "
        "delay risk. Every record is the same decision-ready shape as `/v1/overdue-results`."
    ),
    dependencies=[Depends(verify_proxy_secret)],
    response_description="Summary counts, D-day completion calendar, results-deadline list and evidence.",
    responses={
        200: {
            "description": "Summary counts, D-day completion calendar, results-deadline list and evidence.",
            "content": {"application/json": {"example": UPCOMING_RESPONSE_EXAMPLE}},
        }
    },
)
def upcoming_completions(
    days_ahead: int = Query(90, ge=1, le=365, description="Look-ahead window in days (default 90)."),
    sponsor: str | None = Query(None, max_length=200, description="Lead-sponsor text search (or any sponsor/collaborator with `sponsor_scope=any`)."),
    sponsor_scope: str = Query("lead", description="Sponsor search scope: `lead` (default) or `any`."),
    condition: str | None = Query(None, max_length=200, description="Condition / disease text search."),
    phase: str | None = Query(None, description="Comma-separated phases: EARLY_PHASE1, PHASE1, PHASE2, PHASE3, PHASE4, NA."),
    sponsor_class: str | None = Query(None, description="Comma-separated lead-sponsor classes filter."),
    status: str = Query(
        "RECRUITING,ACTIVE_NOT_RECRUITING,ENROLLING_BY_INVITATION,NOT_YET_RECRUITING",
        description="Comma-separated overall statuses for the upcoming-completions list (default: active statuses).",
    ),
    include_completions: bool = Query(True, description="Include the upcoming primary-completion list."),
    include_results_deadlines: bool = Query(True, description="Include the results-deadline list (closed studies, no results)."),
    fdaaa_applicable_only: bool = Query(
        True,
        description="When true (default), exclude studies where FDAAA 801 does not apply from the results-deadline list.",
    ),
    limit: int = Query(25, ge=1, le=100, description="Maximum records returned per list (default 25)."),
    max_studies_scan: int = Query(300, ge=1, le=1000, description="Maximum upstream study records scanned per list (default 300)."),
    as_of: date | None = Query(
        None, description="Reference date for D-day math (YYYY-MM-DD). Default: today in U.S. Eastern Time."
    ),
    sc: SourceClient = Depends(get_source_client),
) -> dict[str, Any]:
    today = _reference_date(as_of)
    payload = _handle_errors(
        upcoming_completions_core,
        sc,
        today,
        days_ahead=days_ahead,
        sponsor=sponsor,
        sponsor_scope=sponsor_scope,
        condition=condition,
        phases=_split_csv(phase),
        sponsor_classes=_split_csv(sponsor_class),
        statuses=_split_csv(status),
        include_completions=include_completions,
        include_results_deadlines=include_results_deadlines,
        fdaaa_applicable_only=fdaaa_applicable_only,
        limit=limit,
        max_studies_scan=max_studies_scan,
    )
    return _envelope("upcoming_completion_radar", payload)
