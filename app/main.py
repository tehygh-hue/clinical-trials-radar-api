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
from fastapi import Depends, FastAPI, Header, HTTPException, Query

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

- **FDAAA 801 results-deadline radar** — completed / terminated / withdrawn interventional studies that
  have `hasResults = false` and are past the standard "results due 1 year after primary completion date"
  window, with `overdue_days`, `days_until_results_due` and D-day (`days_to_primary_completion`).
- **Certification / extension aware** — when a study carries a certification/extension
  (`dispFirstSubmitDate` / `dispFirstPostDate`) the later of the standard deadline and the
  certification date + 2 years is used as the effective deadline (`effective_results_due_date`).
- **Sponsor-level `compliance_risk_score` (0–100)** — a deterministic, auditable aggregate across a
  sponsor's closed trials: overdue exposure + missing-results ratio + overdue severity + FDAAA 801
  violation signal, with `components`, `reasons` and `action_required` steps.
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
- `overdue_candidates_total` is an exact upstream count of closed, no-results studies past the 1-year
  window; it is adjusted locally only for studies in the scanned sample (waiver / extension), so the
  sponsor score is based on the best available aggregate count.
- Severity components (max overdue days, violation flags) are computed from the scanned sample
  (`max_studies_scan`, default 300 most recently completed studies). Raise `max_studies_scan` for a
  deeper, slower scan — the response reports `truncated` and the exact `upstream_total_count`.
- The ClinicalTrials.gov API is free and public; no login or API key is needed upstream.
  Independent tool, not affiliated with the U.S. National Library of Medicine or NIH.
"""

app = FastAPI(
    title="ClinicalTrials.gov Sponsor Compliance & Delay Radar API",
    version=__version__,
    description=DESCRIPTION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    contact={"name": "ClinicalTrials.gov Sponsor Compliance & Delay Radar API"},
    license_info={"name": "Commercial API - RapidAPI / API.market listing"},
    servers=[{"url": "/", "description": "Current host (RapidAPI / API.market gateway or direct deployment)"}],
    openapi_tags=[
        {"name": "health", "description": "Liveness and service info"},
        {"name": "overdue-results", "description": "Closed interventional studies with missing / overdue results (FDAAA 801 risk signal)"},
        {"name": "sponsor-risk", "description": "Sponsor-level compliance risk score (0-100) and overdue study list"},
        {"name": "upcoming-completions", "description": "D-day calendar of upcoming primary completions and results deadlines"},
    ],
)


def verify_proxy_secret(
    x_rapidapi_proxy_secret: str | None = Header(default=None, alias="X-RapidAPI-Proxy-Secret"),
) -> None:
    """Optional RapidAPI gateway check.

    When ``RAPIDAPI_PROXY_SECRET`` is set in the environment, business endpoints require the
    matching ``X-RapidAPI-Proxy-Secret`` header (RapidAPI sends it automatically).
    When the variable is unset the check is disabled.
    """
    expected = os.environ.get("RAPIDAPI_PROXY_SECRET")
    if not expected:
        return
    if not x_rapidapi_proxy_secret or x_rapidapi_proxy_secret != expected:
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
        "COMPLETED,TERMINATED,WITHDRAWN",
        description="Comma-separated overall statuses to include (default COMPLETED,TERMINATED,WITHDRAWN).",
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
        "COMPLETED,TERMINATED,WITHDRAWN",
        description="Comma-separated overall statuses that count as closed studies (default COMPLETED,TERMINATED,WITHDRAWN).",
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
        limit=limit,
        max_studies_scan=max_studies_scan,
    )
    return _envelope("upcoming_completion_radar", payload)
