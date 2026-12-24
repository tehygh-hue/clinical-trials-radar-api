"""ClinicalTrials.gov Sponsor Compliance & Delay Radar — core logic.

Everything here is stateless: fetch study records from the official ClinicalTrials.gov
API v2 (keyless, public domain), normalize them, compute FDAAA 801 results-deadline
timing (D-day / overdue days), and score them deterministically.

Endpoints (orchestrated by ``app.main``):

  * ``overdue_results_core``      -> GET /v1/overdue-results
  * ``sponsor_risk_core``         -> GET /v1/sponsor-risk
  * ``upcoming_completions_core`` -> GET /v1/upcoming-completions

Scoring model v1.0 (deterministic, auditable):

  per study   ``delay_risk_score = min(100, deadline_points + phase_boost + violation_boost
                                       + sponsor_class_boost + enrollment_boost)``
  per sponsor ``compliance_risk_score = min(100, overdue_exposure + missing_results_ratio
                                            + overdue_severity + violation_signal)``
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Iterable

from .sources import SourceClient

CT_API_URL = "https://clinicaltrials.gov/api/v2/studies"
CT_STUDY_BASE = "https://clinicaltrials.gov/study/"

# --------------------------------------------------------------------------- #
# vocabularies accepted from the ClinicalTrials.gov API v2
# --------------------------------------------------------------------------- #
ALLOWED_PHASES: tuple[str, ...] = ("EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4", "NA")
ALLOWED_STATUSES: tuple[str, ...] = (
    "RECRUITING",
    "NOT_YET_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "ACTIVE_NOT_RECRUITING",
    "COMPLETED",
    "TERMINATED",
    "WITHDRAWN",
    "SUSPENDED",
    "UNKNOWN",
)
# WITHDRAWN studies have no results obligation, so they are NOT part of the default closed set
# (reviewer note 2026-12-24: NCT01938144, WITHDRAWN with enrollment 0, was ranked as overdue).
CLOSED_STATUSES: tuple[str, ...] = ("COMPLETED", "TERMINATED")
ACTIVE_STATUSES: tuple[str, ...] = (
    "RECRUITING",
    "ACTIVE_NOT_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "NOT_YET_RECRUITING",
)
ALLOWED_SPONSOR_CLASSES: tuple[str, ...] = (
    "NIH",
    "FED",
    "OTHER_GOV",
    "INDIV",
    "INDUSTRY",
    "NETWORK",
    "AMBIG",
    "OTHER",
    "UNKNOWN",
)
SPONSOR_SCOPES: tuple[str, ...] = ("lead", "any")

# Upstream scan order for /v1/overdue-results (ClinicalTrials.gov `sort` parameter).
OVERDUE_SCAN_SORTS: dict[str, str] = {
    "enrollment": "EnrollmentCount:desc",  # largest trials first -> most material overdue studies
    "recent": "PrimaryCompletionDate:desc",  # most recently completed first
    "oldest": "PrimaryCompletionDate:asc",  # longest-overdue first
}

# Fields requested from GET /studies?fields=... (piece names from /studies/metadata).
STUDY_FIELDS: tuple[str, ...] = (
    "NCTId",
    "BriefTitle",
    "OfficialTitle",
    "Acronym",
    "OverallStatus",
    "WhyStopped",
    "StatusVerifiedDate",
    "StartDate",
    "PrimaryCompletionDate",
    "PrimaryCompletionDateType",
    "CompletionDate",
    "CompletionDateType",
    "StudyFirstPostDate",
    "StudyFirstSubmitDate",
    "ResultsFirstPostDate",
    "ResultsFirstSubmitDate",
    "DispFirstSubmitDate",
    "DispFirstPostDate",
    "LastUpdatePostDate",
    "LastUpdateSubmitDate",
    "DelayedPosting",
    "ResultsWaived",
    "LeadSponsorName",
    "LeadSponsorClass",
    "CollaboratorName",
    "ResponsiblePartyType",
    "StudyType",
    "Phase",
    "EnrollmentCount",
    "EnrollmentType",
    "Condition",
    "InterventionName",
    "InterventionType",
    "IsFDARegulatedDrug",
    "IsFDARegulatedDevice",
    "FDAAA801Violation",
    "ViolationAnnotation",
    "HasResults",
)

# FDAAA 801: results information is due not later than 1 year after the primary
# completion date. A certification/extension can move the deadline to 2 years after the
# certification/extension first submitted date (we take the later of the two dates).
RESULTS_DEADLINE_YEARS = 1
CERTIFICATION_DEADLINE_YEARS = 2
# FDAAA 801 applies to applicable clinical trials completed on or after 2008-01-18.
FDAAA_EFFECTIVE_DATE = date(2008, 1, 18)
PHASE1_PHASES = frozenset({"EARLY_PHASE1", "PHASE1"})

PAGE_SIZE = 100

# --------------------------------------------------------------------------- #
# bands / actions
# --------------------------------------------------------------------------- #
BAND_CRITICAL = 85
BAND_HIGH = 60
BAND_MEDIUM = 40
BAND_LOW = 20

BANDS: tuple[str, ...] = ("critical", "high", "medium", "low", "informational")

ACTION_BY_BAND: dict[str, tuple[str, str]] = {
    "critical": ("ACT_NOW", "P0"),
    "high": ("REVIEW_NOW", "P1"),
    "medium": ("PLAN_ACTION", "P2"),
    "low": ("MONITOR", "P3"),
    "informational": ("INFORMATIONAL", "P4"),
}

RECOMMENDED_ACTION_BY_BAND: dict[str, str] = {
    "critical": "ESCALATE",
    "high": "INVESTIGATE",
    "medium": "REVIEW",
    "low": "MONITOR",
    "informational": "TRACK",
}

# --------------------------------------------------------------------------- #
# per-study delay_risk_score model (v1.0)
# --------------------------------------------------------------------------- #
# (days_until_results_due lower bound, upper bound, points); negative = overdue
DEADLINE_POINTS_OVERDUE: tuple[tuple[int, int | None, int], ...] = (
    (731, None, 70),
    (366, 730, 60),
    (181, 365, 50),
    (91, 180, 40),
    (1, 90, 30),
)
DEADLINE_POINTS_DUE: tuple[tuple[int, int, int], ...] = (
    (0, 7, 35),
    (8, 14, 28),
    (15, 30, 20),
    (31, 60, 10),
    (61, 90, 5),
)

PHASE_POINTS: dict[str, int] = {
    "PHASE3": 15,
    "PHASE4": 12,
    "PHASE2": 8,
    "PHASE1": 4,
    "EARLY_PHASE1": 4,
    "NA": 2,
}
SPONSOR_CLASS_POINTS: dict[str, int] = {
    "INDUSTRY": 8,
    "NIH": 3,
    "FED": 3,
    "OTHER_GOV": 3,
}
ENROLLMENT_POINTS: tuple[tuple[int, int | None, int], ...] = (
    (500, None, 8),
    (100, 499, 5),
    (1, 99, 2),
)
VIOLATION_BOOST = 20
STUDY_SCORE_CAP = 100

# --------------------------------------------------------------------------- #
# sponsor compliance_risk_score model (v1.0)
# --------------------------------------------------------------------------- #
SPONSOR_OVERDUE_RATIO_MAX = 55
SPONSOR_MISSING_RATIO_MAX = 25
SPONSOR_SEVERITY_BANDS: tuple[tuple[int, int | None, int], ...] = (
    (730, None, 20),
    (365, 729, 15),
    (180, 364, 10),
    (90, 179, 6),
    (1, 89, 3),
)
SPONSOR_VIOLATION_POINTS_ANY = 5
SPONSOR_VIOLATION_POINTS_MULTI = 10
SPONSOR_VIOLATION_MULTI_THRESHOLD = 3
SPONSOR_SCORE_CAP = 100

SCORING_MODEL: dict[str, Any] = {
    "version": "1.0",
    "per_study_delay_risk_score": {
        "formula": (
            "delay_risk_score = min(100, deadline_points + phase_boost + violation_boost "
            "+ sponsor_class_boost + enrollment_boost)"
        ),
        "deadline_points_days_until_results_due": {
            "overdue_731_plus": 70,
            "overdue_366_730": 60,
            "overdue_181_365": 50,
            "overdue_91_180": 40,
            "overdue_1_90": 30,
            "due_0_7": 35,
            "due_8_14": 28,
            "due_15_30": 20,
            "due_31_60": 10,
            "due_61_90": 5,
            "due_91_plus": 0,
        },
        "phase_boost": PHASE_POINTS,
        "violation_boost": {"fdaaa801_violation_true": VIOLATION_BOOST},
        "sponsor_class_boost": SPONSOR_CLASS_POINTS,
        "enrollment_boost": {"500_plus": 8, "100_499": 5, "1_99": 2},
        "cap": STUDY_SCORE_CAP,
    },
    "sponsor_compliance_risk_score": {
        "formula": (
            "compliance_risk_score = min(100, no_results_past_one_year_deadline_exposure + missing_results_ratio "
            "+ no_results_past_one_year_deadline_severity + violation_signal)"
        ),
        "no_results_past_one_year_deadline_exposure": "round(55 * no_results_past_one_year_deadline_total / closed_studies_total)",
        "missing_results_ratio": "round(25 * missing_results_total / closed_studies_total)",
        "no_results_past_one_year_deadline_severity_from_max_overdue_days": {
            "730_plus": 20,
            "365_729": 15,
            "180_364": 10,
            "90_179": 6,
            "1_89": 3,
            "none": 0,
        },
        "violation_signal": {"1_2_studies": 5, "3_plus_studies": 10},
        "cap": SPONSOR_SCORE_CAP,
        "count_semantics": (
            "Counts with the no_results_past_one_year_deadline_ prefix are timing indicators "
            "(studies with no posted results more than 1 year after primary completion date), not legal "
            "violation findings. Only violation_flagged_studies_* counts official FDAAA 801 violation annotations."
        ),
    },
    "fdaaa_applicability": {
        "effective_date": FDAAA_EFFECTIVE_DATE.isoformat(),
        "default_filter": (
            "By default studies with isFdaRegulatedDrug=false AND isFdaRegulatedDevice=false, Phase 1 / Early "
            "Phase 1 drug studies, withdrawn studies and studies with primary completion date before 2008-01-18 "
            "are excluded. Studies without oversightModule applicability flags are labelled applicability=unknown "
            "and are kept out of the sponsor compliance score."
        ),
    },
    "bands": "critical 85-100 · high 60-84 · medium 40-59 · low 20-39 · informational 0-19",
    "actions": "critical ACT_NOW · high REVIEW_NOW · medium PLAN_ACTION · low MONITOR · informational INFORMATIONAL",
    "deadline_rule": (
        "FDAAA 801 standard deadline = primary completion date + 1 year; with a certification/"
        "extension (dispFirstSubmitDate/dispFirstPostDate) the later of standard deadline and "
        "certification date + 2 years applies."
    ),
}

DISCLAIMER = (
    "Informational compliance-risk signals derived from the official ClinicalTrials.gov API v2 "
    "(U.S. National Library of Medicine, public domain). Not legal advice. A missing results "
    "record on ClinicalTrials.gov does not by itself establish an FDAAA 801 violation — verify "
    "applicability, certification/extension status and the study record (nct_url) before acting."
)

# --------------------------------------------------------------------------- #
# input errors
# --------------------------------------------------------------------------- #
class InputError(ValueError):
    """Invalid user-supplied query parameter (mapped to HTTP 422)."""


# --------------------------------------------------------------------------- #
# text / date helpers
# --------------------------------------------------------------------------- #
_WS_RE = re.compile(r"\s+")
_PARTIAL_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    return _WS_RE.sub(" ", str(value)).strip()


def parse_partial_date(value: Any) -> tuple[date | None, str | None]:
    """Parse a ClinicalTrials.gov partial date into ``(end_of_period_date, precision)``.

    ClinicalTrials.gov publishes some dates at month precision (``"2024-12"``). We evaluate
    partial dates at the END of their period (latest day) so deadlines and overdue counts
    are never overstated. Returns ``(None, None)`` for missing/invalid values.
    """
    if not isinstance(value, str):
        return None, None
    m = _PARTIAL_DATE_RE.match(value.strip())
    if not m:
        return None, None
    year = int(m.group(1))
    month_s, day_s = m.group(2), m.group(3)
    try:
        if day_s is not None:
            return date(year, int(month_s), int(day_s)), "day"
        if month_s is not None:
            month = int(month_s)
            if not 1 <= month <= 12:
                return None, None
            if month == 12:
                nxt = date(year + 1, 1, 1)
            else:
                nxt = date(year, month + 1, 1)
            return nxt - timedelta(days=1), "month"
        return date(year, 12, 31), "year"
    except ValueError:
        return None, None


def add_years(value: date, years: int) -> date:
    """Shift a date by whole calendar years (Feb 29 -> Feb 28 in non-leap years)."""
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v is not None]
    return []


def _dig(data: Any, *keys: str) -> Any:
    cur = data
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def normalize_tokens(values: Iterable[str] | None, allowed: tuple[str, ...], label: str) -> list[str]:
    """Uppercase, validate and de-duplicate a comma-separated filter list."""
    out: list[str] = []
    for raw in values or []:
        token = clean_text(raw).upper()
        if not token:
            continue
        if token not in allowed:
            raise InputError(
                f"Unknown {label} value: {token!r}. Allowed values: {', '.join(allowed)}."
            )
        if token not in out:
            out.append(token)
    return out


def _as_optional_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    return None


# --------------------------------------------------------------------------- #
# normalization
# --------------------------------------------------------------------------- #
def normalize_study(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Flatten a ClinicalTrials.gov API v2 study record into the radar's internal shape."""
    if not isinstance(raw, dict):
        return None
    ps = raw.get("protocolSection") or {}
    idm = ps.get("identificationModule") or {}
    stm = ps.get("statusModule") or {}
    spm = ps.get("sponsorCollaboratorsModule") or {}
    ovm = ps.get("oversightModule") or {}
    dm = ps.get("designModule") or {}
    cm = ps.get("conditionsModule") or {}
    aim = ps.get("armsInterventionsModule") or {}

    nct_id = clean_text(idm.get("nctId")).upper()
    if not nct_id:
        return None

    lead = spm.get("leadSponsor") or {}
    collaborators = [
        clean_text(_dig(c, "name")) for c in (spm.get("collaborators") or []) if _dig(c, "name")
    ]

    phases = [clean_text(p).upper() for p in _as_str_list(dm.get("phases")) if clean_text(p)]
    conditions = [clean_text(c) for c in _as_str_list(cm.get("conditions")) if clean_text(c)]

    interventions: list[str] = []
    for item in aim.get("interventions") or []:
        name = clean_text(_dig(item, "name"))
        if name and name not in interventions:
            interventions.append(name)

    vio_events: list[dict[str, Any]] = []
    for ev in _dig(raw, "annotationSection", "annotationModule", "violationAnnotation", "violationEvents") or []:
        if not isinstance(ev, dict):
            continue
        vio_events.append(
            {
                "type": clean_text(ev.get("type")) or None,
                "description": clean_text(ev.get("description")) or None,
                "issued_date": ev.get("issuedDate"),
                "posted_date": ev.get("postedDate"),
                "release_date": ev.get("releaseDate"),
                "creation_date": ev.get("creationDate"),
            }
        )

    enrollment_count: int | None = None
    raw_count = _dig(dm, "enrollmentInfo", "count")
    if isinstance(raw_count, (int, float)) and not isinstance(raw_count, bool):
        enrollment_count = int(raw_count)

    primary_comp = stm.get("primaryCompletionDateStruct") or {}
    completion = stm.get("completionDateStruct") or {}

    rec: dict[str, Any] = {
        "nct_id": nct_id,
        "brief_title": clean_text(idm.get("briefTitle")) or clean_text(idm.get("officialTitle")),
        "official_title": clean_text(idm.get("officialTitle")) or None,
        "acronym": clean_text(idm.get("acronym")) or None,
        "nct_url": CT_STUDY_BASE + nct_id,
        "overall_status": clean_text(stm.get("overallStatus")) or None,
        "why_stopped": clean_text(stm.get("whyStopped")) or None,
        "study_type": clean_text(dm.get("studyType")) or None,
        "phases": phases,
        "conditions": conditions,
        "interventions": interventions,
        "lead_sponsor_name": clean_text(lead.get("name")) or None,
        "lead_sponsor_class": clean_text(lead.get("class")) or None,
        "collaborators": collaborators,
        "responsible_party_type": clean_text(_dig(spm, "responsibleParty", "type")) or None,
        "enrollment_count": enrollment_count,
        "enrollment_type": clean_text(_dig(dm, "enrollmentInfo", "type")) or None,
        "start_date": (stm.get("startDateStruct") or {}).get("date"),
        "primary_completion_date": primary_comp.get("date"),
        "primary_completion_date_type": clean_text(primary_comp.get("type")) or None,
        "completion_date": completion.get("date"),
        "completion_date_type": clean_text(completion.get("type")) or None,
        "study_first_post_date": (stm.get("studyFirstPostDateStruct") or {}).get("date"),
        "study_first_submit_date": stm.get("studyFirstSubmitDate"),
        "last_update_post_date": (stm.get("lastUpdatePostDateStruct") or {}).get("date"),
        "last_update_submit_date": stm.get("lastUpdateSubmitDate"),
        "status_verified_date": stm.get("statusVerifiedDate"),
        "has_results": bool(raw.get("hasResults", False)),
        "results_waived": bool(stm.get("resultsWaived", False)),
        "delayed_posting": bool(stm.get("delayedPosting", False)),
        "results_first_submit_date": stm.get("resultsFirstSubmitDate"),
        "results_first_post_date": (stm.get("resultsFirstPostDateStruct") or {}).get("date"),
        "disp_first_submit_date": stm.get("dispFirstSubmitDate"),
        "disp_first_post_date": (stm.get("dispFirstPostDateStruct") or {}).get("date"),
        "fdaaa801_violation": bool(ovm.get("fdaaa801Violation", False)),
        "violation_events": vio_events,
        "is_fda_regulated_drug": _as_optional_bool(ovm.get("isFdaRegulatedDrug")),
        "is_fda_regulated_device": _as_optional_bool(ovm.get("isFdaRegulatedDevice")),
    }
    return rec


# --------------------------------------------------------------------------- #
# timing annotation (FDAAA 801 results deadline, D-day, overdue days)
# --------------------------------------------------------------------------- #
def annotate_timing(rec: dict[str, Any], today: date) -> dict[str, Any]:
    """Compute D-day, results deadlines, overdue days and results status in place."""
    pcd_end, precision = parse_partial_date(rec.get("primary_completion_date"))
    rec["primary_completion_date_precision"] = precision
    rec["primary_completion_date_end"] = pcd_end.isoformat() if pcd_end else None
    rec["days_to_primary_completion"] = (pcd_end - today).days if pcd_end else None

    standard_due = add_years(pcd_end, RESULTS_DEADLINE_YEARS) if pcd_end else None

    cert_submit, _ = parse_partial_date(rec.get("disp_first_submit_date"))
    cert_post, _ = parse_partial_date(rec.get("disp_first_post_date"))
    cert_anchor = cert_submit or cert_post
    extended_due = add_years(cert_anchor, CERTIFICATION_DEADLINE_YEARS) if cert_anchor else None

    candidates = [d for d in (standard_due, extended_due) if d is not None]
    effective_due = max(candidates) if candidates else None

    rec["results_due_date"] = standard_due.isoformat() if standard_due else None
    rec["certification_extension"] = {
        "first_submitted": rec.get("disp_first_submit_date"),
        "first_posted": rec.get("disp_first_post_date"),
        "extended_due_date": extended_due.isoformat() if extended_due else None,
        "active": bool(
            extended_due is not None and extended_due >= today and not rec.get("has_results")
        ),
    }
    rec["effective_results_due_date"] = effective_due.isoformat() if effective_due else None
    if effective_due is not None:
        days_until = (effective_due - today).days
        rec["days_until_results_due"] = days_until
        rec["overdue_days"] = max(0, -days_until)
    else:
        rec["days_until_results_due"] = None
        rec["overdue_days"] = None

    if rec.get("has_results"):
        status = "posted"
    elif rec.get("results_waived"):
        status = "waived"
    elif cert_anchor is not None:
        status = "certification_or_extension"
    elif pcd_end is None:
        status = "unknown_no_primary_completion_date"
    else:
        status = "not_submitted"
    rec["results_status"] = status
    return rec


# --------------------------------------------------------------------------- #
# FDAAA 801 applicability check (reviewer note 2026-12-24)
# --------------------------------------------------------------------------- #
def fdaaa_applicability(rec: dict[str, Any]) -> dict[str, Any]:
    """Decide whether FDAAA 801 results reporting applies to a study record.

    Returns ``{"status": "applicable" | "not_applicable" | "unknown", "reasons": [...]}``.
    Rules (default filter excludes not_applicable; unknown is labelled and kept out of the
    sponsor compliance score):
      * WITHDRAWN studies -> not_applicable (no results to post).
      * isFdaRegulatedDrug=false AND isFdaRegulatedDevice=false -> not_applicable.
      * Both flags missing (older records) -> unknown.
      * Phase 1 / Early Phase 1 drug-only studies (device not regulated) -> not_applicable.
      * Primary completion date before FDAAA effective date (2008-01-18) -> not_applicable.
      * Missing primary completion date -> unknown.
    """
    reasons: list[str] = []
    status = (rec.get("overall_status") or "").upper()
    if status == "WITHDRAWN":
        return {
            "status": "not_applicable",
            "reasons": ["study is WITHDRAWN — no results obligation"],
        }

    drug = rec.get("is_fda_regulated_drug")
    device = rec.get("is_fda_regulated_device")
    if drug is False and device is False:
        return {
            "status": "not_applicable",
            "reasons": ["isFdaRegulatedDrug=false and isFdaRegulatedDevice=false"],
        }
    if drug is None and device is None:
        return {
            "status": "unknown",
            "reasons": ["oversightModule.isFdaRegulatedDrug/isFdaRegulatedDevice not reported (older record)"],
        }
    if drug is not True and device is not True:
        return {
            "status": "unknown",
            "reasons": ["FDAAA drug/device applicability flag is not reported as true"],
        }

    pcd_end, _ = parse_partial_date(rec.get("primary_completion_date"))
    if pcd_end is None:
        return {
            "status": "unknown",
            "reasons": ["primary completion date missing — cannot evaluate the FDAAA 801 effective date"],
        }
    if pcd_end < FDAAA_EFFECTIVE_DATE:
        return {
            "status": "not_applicable",
            "reasons": [f"primary completion date {pcd_end.isoformat()} is before {FDAAA_EFFECTIVE_DATE.isoformat()} (FDAAA 801 effective date)"],
        }

    phases = set(rec.get("phases") or [])
    if phases and phases <= PHASE1_PHASES and device is not True:
        return {
            "status": "not_applicable",
            "reasons": [f"Phase 1 / Early Phase 1 drug study ({', '.join(sorted(phases))})"],
        }

    if device is True:
        reasons.append("isFdaRegulatedDevice=true")
    if drug is True:
        reasons.append("isFdaRegulatedDrug=true")
    reasons.append(f"primary completion date {pcd_end.isoformat()} on/after {FDAAA_EFFECTIVE_DATE.isoformat()}")
    return {"status": "applicable", "reasons": reasons}


def annotate_fdaaa(rec: dict[str, Any]) -> dict[str, Any]:
    """Attach ``fdaaa_applicability`` (status + reasons + flags echoed) in place."""
    result = fdaaa_applicability(rec)
    rec["fdaaa_applicability"] = result["status"]
    rec["fdaaa_applicability_reasons"] = result["reasons"]
    return rec


# --------------------------------------------------------------------------- #
# scoring — per study delay_risk_score
# --------------------------------------------------------------------------- #
def band_for(score: int) -> str:
    if score >= BAND_CRITICAL:
        return "critical"
    if score >= BAND_HIGH:
        return "high"
    if score >= BAND_MEDIUM:
        return "medium"
    if score >= BAND_LOW:
        return "low"
    return "informational"


def deadline_points(days_until_results_due: int | None) -> tuple[int, str]:
    """Points from the FDAAA 801 results deadline position (negative = overdue)."""
    if days_until_results_due is None:
        return 0, "no primary completion date — deadline cannot be computed"
    if days_until_results_due < 0:
        overdue = -days_until_results_due
        for lo, hi, pts in DEADLINE_POINTS_OVERDUE:
            if overdue >= lo and (hi is None or overdue <= hi):
                return pts, f"results overdue by {overdue} day(s)"
        return 0, f"results overdue by {overdue} day(s)"
    for lo, hi, pts in DEADLINE_POINTS_DUE:
        if lo <= days_until_results_due <= hi:
            return pts, f"results deadline in {days_until_results_due} day(s)"
    return 0, f"results deadline in {days_until_results_due} day(s) (over 90 days out)"


def phase_boost(phases: list[str] | None) -> tuple[int, list[str]]:
    best = 0
    reasons: list[str] = []
    for phase in phases or []:
        pts = PHASE_POINTS.get(phase, 0)
        if pts > best:
            best = pts
            reasons = [f"phase {phase}"]
        elif pts == best and pts > 0 and f"phase {phase}" not in reasons:
            reasons.append(f"phase {phase}")
    return best, reasons


def sponsor_class_boost(sponsor_class: str | None) -> tuple[int, list[str]]:
    pts = SPONSOR_CLASS_POINTS.get(clean_text(sponsor_class).upper(), 0)
    if pts:
        return pts, [f"lead sponsor class {clean_text(sponsor_class).upper()}"]
    return 0, []


def enrollment_boost(enrollment_count: int | None) -> tuple[int, list[str]]:
    if enrollment_count is None or enrollment_count <= 0:
        return 0, []
    for lo, hi, pts in ENROLLMENT_POINTS:
        if enrollment_count >= lo and (hi is None or enrollment_count <= hi):
            return pts, [f"enrollment {enrollment_count}"]
    return 0, []


def score_delay_risk(rec: dict[str, Any]) -> dict[str, Any]:
    """Compute ``delay_risk_score`` (0-100), band, components and reasons for a study."""
    dl_pts, dl_basis = deadline_points(rec.get("days_until_results_due"))
    ph_pts, ph_reasons = phase_boost(rec.get("phases"))
    viol = bool(rec.get("fdaaa801_violation") or rec.get("violation_events"))
    vi_pts = VIOLATION_BOOST if viol else 0
    sc_pts, sc_reasons = sponsor_class_boost(rec.get("lead_sponsor_class"))
    en_pts, en_reasons = enrollment_boost(rec.get("enrollment_count"))

    raw_total = dl_pts + ph_pts + vi_pts + sc_pts + en_pts
    score = min(STUDY_SCORE_CAP, raw_total)
    band = band_for(score)

    reasons = [r for r in [dl_basis, *ph_reasons, *(["FDAAA 801 violation flagged"] if viol else []), *sc_reasons, *en_reasons] if r]

    rec["delay_risk_score"] = score
    rec["delay_risk_band"] = band
    rec["delay_risk"] = {
        "delay_risk_score": score,
        "delay_risk_band": band,
        "components": {
            "deadline_points": {"points": dl_pts, "basis": dl_basis},
            "phase_boost": {"points": ph_pts, "phases": rec.get("phases") or [], "reasons": ph_reasons},
            "violation_boost": {"points": vi_pts, "fdaaa801_violation": viol},
            "sponsor_class_boost": {
                "points": sc_pts,
                "lead_sponsor_class": rec.get("lead_sponsor_class"),
                "reasons": sc_reasons,
            },
            "enrollment_boost": {"points": en_pts, "enrollment_count": rec.get("enrollment_count"), "reasons": en_reasons},
            "raw_total": raw_total,
            "capped": raw_total > STUDY_SCORE_CAP,
        },
        "reasons": reasons,
    }
    return rec["delay_risk"]


# --------------------------------------------------------------------------- #
# scoring — sponsor compliance_risk_score
# --------------------------------------------------------------------------- #
def sponsor_severity_points(max_overdue_days: int) -> int:
    for lo, hi, pts in SPONSOR_SEVERITY_BANDS:
        if max_overdue_days >= lo and (hi is None or max_overdue_days <= hi):
            return pts
    return 0


_SPONSOR_BAND_SUMMARY = {
    "critical": "Immediate escalation: this sponsor shows a broad, long-running results-reporting gap across closed trials.",
    "high": "Review now: assign an owner to the overdue studies and confirm certification/extension status.",
    "medium": "Plan action: audit the overdue study set and set up recurring compliance monitoring.",
    "low": "Monitor: a small overdue set exists — re-check periodically.",
    "informational": "Informational only: no material overdue-results signal in the scanned set.",
}

_SPONSOR_BAND_STEPS: dict[str, list[str]] = {
    "critical": [
        "Pull the sponsor's overdue studies from `overdue_studies` and confirm which are FDAAA 801 applicable clinical trials (FDA-regulated interventional studies).",
        "Check certification/extension (dispFirstSubmitDate/dispFirstPostDate) and whether any extension deadline has already passed.",
        "Escalate to regulatory counsel: FDA civil money penalties can accrue for failures to submit results after a Notice of Noncompliance.",
        "Re-run this endpoint weekly with `as_of` pinned to confirm results posting and track the score trend.",
    ],
    "high": [
        "Review the highest `delay_risk_score` studies first (Phase 3/4, FDA-regulated, large enrollment).",
        "Verify whether results are submitted/in QC and whether a certification or extension is active.",
        "Set an internal tickler for each `effective_results_due_date`.",
        "Re-run this endpoint weekly to confirm the overdue set is shrinking.",
    ],
    "medium": [
        "Audit the overdue study list against internal submission records.",
        "Confirm none of the studies has an active certification/extension or a results waiver.",
        "Schedule a recurring check (weekly or monthly) with `as_of` pinned.",
    ],
    "low": [
        "Spot-check the small overdue set against internal records.",
        "Re-check periodically; no immediate escalation indicated.",
    ],
    "informational": [
        "No action required based on the scanned set; re-run periodically.",
    ],
}


def build_sponsor_action(band: str, score: int, sponsor_not_found: bool = False) -> dict[str, Any]:
    if sponsor_not_found:
        return {
            "code": "VERIFY_SPONSOR",
            "priority": "P3",
            "summary": (
                "sponsor_not_found=true: no closed interventional studies matched this sponsor name — check "
                "the spelling or try sponsor_scope=any before treating the zero score as a clean record."
            ),
            "steps": [
                "Verify the sponsor name spelling against ClinicalTrials.gov (sponsor_not_found=true).",
                "Re-run with sponsor_scope=any to also search collaborators.",
                "Confirm the sponsor has FDAAA-applicable closed interventional studies on ClinicalTrials.gov.",
            ],
        }
    code, priority = ACTION_BY_BAND[band]
    return {
        "code": code,
        "priority": priority,
        "summary": _SPONSOR_BAND_SUMMARY[band],
        "steps": _SPONSOR_BAND_STEPS[band],
    }


def score_sponsor(
    *,
    closed_total: int,
    missing_total: int,
    overdue_candidates: int,
    max_overdue_days: int,
    violation_scanned: int,
) -> dict[str, Any]:
    """Compute the sponsor-level ``compliance_risk_score`` (0-100) with auditable components."""
    if closed_total > 0:
        deadline_past_exposure = round(SPONSOR_OVERDUE_RATIO_MAX * overdue_candidates / closed_total)
        missing_ratio = round(SPONSOR_MISSING_RATIO_MAX * missing_total / closed_total)
    else:
        deadline_past_exposure = 0
        missing_ratio = 0

    severity = sponsor_severity_points(max_overdue_days)
    if violation_scanned >= SPONSOR_VIOLATION_MULTI_THRESHOLD:
        violation_pts = SPONSOR_VIOLATION_POINTS_MULTI
    elif violation_scanned > 0:
        violation_pts = SPONSOR_VIOLATION_POINTS_ANY
    else:
        violation_pts = 0

    raw_total = deadline_past_exposure + missing_ratio + severity + violation_pts
    score = min(SPONSOR_SCORE_CAP, raw_total)
    band = band_for(score)

    reasons: list[str] = []
    if closed_total > 0:
        reasons.append(
            f"{overdue_candidates} of {closed_total} FDAAA-applicable closed interventional studies have no posted results "
            f"1 year after primary completion date ({round(100 * overdue_candidates / closed_total, 1)}%)"
        )
        reasons.append(
            f"{missing_total} of {closed_total} closed studies have no posted results "
            f"({round(100 * missing_total / closed_total, 1)}%)"
        )
    else:
        reasons.append("no closed interventional studies matched the sponsor query")
    if max_overdue_days > 0:
        reasons.append(f"longest overdue study in the scanned sample is {max_overdue_days} day(s) past its results deadline")
    if violation_scanned > 0:
        reasons.append(f"{violation_scanned} scanned study(ies) carry an FDAAA 801 violation annotation")

    return {
        "compliance_risk_score": score,
        "risk_band": band,
        "components": {
            "no_results_past_one_year_deadline_exposure": {
                "points": deadline_past_exposure,
                "no_results_past_one_year_deadline_count": overdue_candidates,
                "closed_studies_total": closed_total,
                "ratio": round(overdue_candidates / closed_total, 4) if closed_total else 0.0,
                "max_points": SPONSOR_OVERDUE_RATIO_MAX,
                "basis": "timing indicator — no posted results 1 year after primary completion date, not a legal violation finding",
            },
            "missing_results_ratio": {
                "points": missing_ratio,
                "missing_results_total": missing_total,
                "closed_studies_total": closed_total,
                "ratio": round(missing_total / closed_total, 4) if closed_total else 0.0,
                "max_points": SPONSOR_MISSING_RATIO_MAX,
            },
            "no_results_past_one_year_deadline_severity": {
                "points": severity,
                "max_days_past_results_deadline_scanned": max_overdue_days,
                "basis": "max days past the results deadline among the scanned missing-results studies",
            },
            "violation_signal": {
                "points": violation_pts,
                "violation_flagged_studies_scanned": violation_scanned,
            },
            "raw_total": raw_total,
            "capped": raw_total > SPONSOR_SCORE_CAP,
        },
        "reasons": reasons,
    }


# --------------------------------------------------------------------------- #
# public record builder
# --------------------------------------------------------------------------- #
def recommended_action(rec: dict[str, Any]) -> dict[str, Any]:
    band = rec.get("delay_risk_band") or "informational"
    code = RECOMMENDED_ACTION_BY_BAND[band]
    overdue = rec.get("overdue_days") or 0
    if overdue > 0:
        summary = (
            f"Results overdue by {overdue} day(s) past the {rec.get('effective_results_due_date')} deadline "
            "with no results posted — verify FDAAA 801 applicability and submission status."
        )
    elif rec.get("days_until_results_due") is not None:
        summary = (
            f"Results deadline in {rec.get('days_until_results_due')} day(s) "
            f"({rec.get('effective_results_due_date')}) with no results posted — confirm the sponsor is preparing the submission."
        )
    else:
        summary = "No primary completion date — results deadline cannot be computed."
    return {"code": code, "summary": summary}


def public_record(rec: dict[str, Any]) -> dict[str, Any]:
    """Study record returned by the endpoints (decision fields only, stable shape)."""
    return {
        "nct_id": rec["nct_id"],
        "brief_title": rec["brief_title"],
        "official_title": rec["official_title"],
        "acronym": rec["acronym"],
        "nct_url": rec["nct_url"],
        "overall_status": rec["overall_status"],
        "why_stopped": rec["why_stopped"],
        "study_type": rec["study_type"],
        "phases": rec["phases"],
        "conditions": rec["conditions"],
        "interventions": rec["interventions"],
        "lead_sponsor": {"name": rec["lead_sponsor_name"], "class": rec["lead_sponsor_class"]},
        "collaborators": rec["collaborators"],
        "responsible_party_type": rec["responsible_party_type"],
        "enrollment": {"count": rec["enrollment_count"], "type": rec["enrollment_type"]},
        "primary_completion_date": rec["primary_completion_date"],
        "primary_completion_date_type": rec["primary_completion_date_type"],
        "primary_completion_date_precision": rec["primary_completion_date_precision"],
        "days_to_primary_completion": rec["days_to_primary_completion"],
        "results_due_date": rec["results_due_date"],
        "certification_extension": rec["certification_extension"],
        "effective_results_due_date": rec["effective_results_due_date"],
        "days_until_results_due": rec["days_until_results_due"],
        "overdue_days": rec["overdue_days"],
        "results_status": rec["results_status"],
        "has_results": rec["has_results"],
        "results_waived": rec["results_waived"],
        "results_first_submit_date": rec["results_first_submit_date"],
        "results_first_post_date": rec["results_first_post_date"],
        "last_update_post_date": rec["last_update_post_date"],
        "status_verified_date": rec["status_verified_date"],
        "fdaaa801_violation": rec["fdaaa801_violation"],
        "violation_events": rec["violation_events"],
        "is_fda_regulated_drug": rec.get("is_fda_regulated_drug"),
        "is_fda_regulated_device": rec.get("is_fda_regulated_device"),
        "fdaaa_applicability": rec.get("fdaaa_applicability"),
        "fdaaa_applicability_reasons": rec.get("fdaaa_applicability_reasons", []),
        "delay_risk_score": rec["delay_risk_score"],
        "delay_risk_band": rec["delay_risk_band"],
        "delay_risk": rec["delay_risk"],
        "recommended_action": recommended_action(rec),
    }


# --------------------------------------------------------------------------- #
# upstream query helpers
# --------------------------------------------------------------------------- #
def build_advanced_filter(
    *,
    study_type: str | None = "INTERVENTIONAL",
    has_results: bool | None = None,
    pcd_range: tuple[str, str] | None = None,
    phases: list[str] | None = None,
    sponsor_classes: list[str] | None = None,
    violation_only: bool = False,
    fdaaa_applicable_only: bool = False,
) -> str:
    """Compose the Essie ``filter.advanced`` expression used against ClinicalTrials.gov v2."""
    clauses: list[str] = []
    if study_type:
        clauses.append(f"AREA[StudyType]{study_type}")
    if has_results is False:
        clauses.append("AREA[HasResults]false")
    elif has_results is True:
        clauses.append("AREA[HasResults]true")
    if violation_only:
        clauses.append("AREA[FDAAA801Violation]true")
    if phases:
        if len(phases) == 1:
            clauses.append(f"AREA[Phase]{phases[0]}")
        else:
            clauses.append("AREA[Phase](" + " OR ".join(phases) + ")")
    if sponsor_classes:
        if len(sponsor_classes) == 1:
            clauses.append(f"AREA[LeadSponsorClass]{sponsor_classes[0]}")
        else:
            clauses.append("AREA[LeadSponsorClass](" + " OR ".join(sponsor_classes) + ")")
    if pcd_range:
        lo, hi = pcd_range
        clauses.append(f"AREA[PrimaryCompletionDate]RANGE[{lo or 'MIN'},{hi or 'MAX'}]")
    if fdaaa_applicable_only:
        # Only studies where FDAAA 801 can plausibly apply: FDA-regulated drug or device,
        # not a Phase 1 / Early Phase 1 study, and completed on/after the 2008-01-18 effective date.
        clauses.append("(AREA[IsFDARegulatedDrug]true OR AREA[IsFDARegulatedDevice]true)")
        clauses.append("NOT AREA[Phase](PHASE1 OR EARLY_PHASE1)")
        clauses.append(f"AREA[PrimaryCompletionDate]RANGE[{FDAAA_EFFECTIVE_DATE.isoformat()},MAX]")
    return " AND ".join(clauses)


def build_query_params(
    *,
    advanced: str,
    statuses: list[str],
    sort: str,
    sponsor: str | None = None,
    sponsor_scope: str = "lead",
    condition: str | None = None,
) -> list[tuple[str, str]]:
    params: list[tuple[str, str]] = [
        ("filter.advanced", advanced),
        ("filter.overallStatus", ",".join(statuses)),
        ("sort", sort),
        ("fields", ",".join(STUDY_FIELDS)),
    ]
    if sponsor:
        key = "query.lead" if sponsor_scope == "lead" else "query.spons"
        params.append((key, sponsor))
    if condition:
        params.append(("query.cond", condition))
    return params


def _fetch_studies(
    sc: SourceClient, base_params: list[tuple[str, str]], max_studies: int
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch up to ``max_studies`` studies, following ``nextPageToken`` cursor pages."""
    studies: list[dict[str, Any]] = []
    pages = 0
    token: str | None = None
    upstream_total: int | None = None
    while len(studies) < max_studies:
        params = list(base_params)
        params.append(("pageSize", str(min(PAGE_SIZE, max_studies - len(studies)))))
        if pages == 0:
            params.append(("countTotal", "true"))
        if token:
            params.append(("pageToken", token))
        data = sc.studies(params)
        pages += 1
        if pages == 1:
            raw_total = data.get("totalCount")
            upstream_total = raw_total if isinstance(raw_total, int) else None
        batch = data.get("studies")
        if not isinstance(batch, list) or not batch:
            break
        studies.extend(batch[: max_studies - len(studies)])
        token = data.get("nextPageToken")
        if not token:
            break
    truncated = bool(
        (upstream_total is not None and upstream_total > len(studies)) or (token and len(studies) >= max_studies)
    )
    meta = {
        "pages_fetched": pages,
        "upstream_total": upstream_total,
        "studies_scanned": len(studies),
        "truncated": truncated,
    }
    return studies, meta


def _count_only(sc: SourceClient, base_params: list[tuple[str, str]]) -> int | None:
    """Single cheap request returning the exact upstream ``totalCount`` for a query."""
    # Replace `fields`/`sort`/`pageSize` from the scan query with a minimal count request.
    params = [(k, v) for k, v in base_params if k not in ("fields", "sort", "pageSize", "countTotal")]
    params.append(("pageSize", "1"))
    params.append(("countTotal", "true"))
    params.append(("fields", "NCTId"))
    data = sc.studies(params)
    total = data.get("totalCount")
    return total if isinstance(total, int) else None


def _median(values: list[int]) -> float | int | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return round((ordered[mid - 1] + ordered[mid]) / 2, 1)


def _band_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    counts = {b: 0 for b in BANDS}
    for r in records:
        band = r.get("delay_risk_band")
        if band in counts:
            counts[band] += 1
    return counts


def _top_sponsors(records: list[dict[str, Any]], n: int = 5) -> list[dict[str, Any]]:
    """Sponsors with the most overdue studies in the scanned set."""
    agg: dict[str, dict[str, Any]] = {}
    for r in records:
        name = r.get("lead_sponsor_name") or "(unknown sponsor)"
        entry = agg.setdefault(
            name,
            {
                "sponsor_name": name,
                "sponsor_class": r.get("lead_sponsor_class"),
                "overdue_studies": 0,
                "max_overdue_days": 0,
                "highest_delay_risk_score": 0,
                "violation_flagged_studies": 0,
            },
        )
        entry["overdue_studies"] += 1
        entry["max_overdue_days"] = max(entry["max_overdue_days"], r.get("overdue_days") or 0)
        entry["highest_delay_risk_score"] = max(entry["highest_delay_risk_score"], r.get("delay_risk_score") or 0)
        if r.get("fdaaa801_violation"):
            entry["violation_flagged_studies"] += 1
    ordered = sorted(
        agg.values(),
        key=lambda e: (-e["overdue_studies"], -e["highest_delay_risk_score"], e["sponsor_name"]),
    )
    return ordered[:n]


def _top_sponsors_upcoming(records: list[dict[str, Any]], n: int = 5) -> list[dict[str, Any]]:
    """Sponsors with the most upcoming primary completions in the scanned set."""
    agg: dict[str, dict[str, Any]] = {}
    for r in records:
        name = r.get("lead_sponsor_name") or "(unknown sponsor)"
        d_day = r.get("days_to_primary_completion")
        entry = agg.setdefault(
            name,
            {
                "sponsor_name": name,
                "sponsor_class": r.get("lead_sponsor_class"),
                "upcoming_studies": 0,
                "next_primary_completion_date": r.get("primary_completion_date"),
                "next_primary_completion_days": d_day,
                "highest_delay_risk_score": 0,
            },
        )
        entry["upcoming_studies"] += 1
        if d_day is not None and (
            entry["next_primary_completion_days"] is None or d_day < entry["next_primary_completion_days"]
        ):
            entry["next_primary_completion_days"] = d_day
            entry["next_primary_completion_date"] = r.get("primary_completion_date")
        entry["highest_delay_risk_score"] = max(entry["highest_delay_risk_score"], r.get("delay_risk_score") or 0)
    ordered = sorted(
        agg.values(),
        key=lambda e: (-e["upcoming_studies"], e["next_primary_completion_days"] or 0, e["sponsor_name"]),
    )
    return ordered[:n]


def _phase_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in records:
        phases = r.get("phases") or []
        key = phases[0] if phases else "NONE"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _status_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in records:
        key = r.get("overall_status") or "UNKNOWN"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _scan_meta_evidence(sc: SourceClient, meta: dict[str, Any], advanced: str, statuses: list[str], sort: str, today: date) -> dict[str, Any]:
    return {
        "sources_checked": [CT_API_URL],
        "source_name": "ClinicalTrials.gov API v2 (U.S. National Library of Medicine, public domain)",
        "as_of_date": today.isoformat(),
        "api_requests": sc.requests,
        "cache_hits": sc.cache_hits,
        "pages_fetched": meta["pages_fetched"],
        "upstream_total_count": meta["upstream_total"],
        "studies_scanned": meta["studies_scanned"],
        "truncated": meta["truncated"],
        "scan_sorted_by": sort,
        "upstream_filter_advanced": advanced,
        "upstream_status_filter": statuses,
        "scoring_model": "v1.0",
    }


def _validated_common(
    *,
    phases: list[str] | None,
    sponsor_classes: list[str] | None,
    statuses: list[str] | None,
    default_statuses: tuple[str, ...],
) -> tuple[list[str], list[str], list[str]]:
    phase_list = normalize_tokens(phases, ALLOWED_PHASES, "phase")
    class_list = normalize_tokens(sponsor_classes, ALLOWED_SPONSOR_CLASSES, "sponsor_class")
    status_list = normalize_tokens(statuses or list(default_statuses), ALLOWED_STATUSES, "status")
    return phase_list, class_list, status_list


def _validated_scope(scope: str | None) -> str:
    value = clean_text(scope).lower() or "lead"
    if value not in SPONSOR_SCOPES:
        raise InputError(f"Unknown sponsor_scope value: {scope!r}. Allowed values: lead, any.")
    return value


def _validated_scan_sort(value: str | None) -> tuple[str, str]:
    """Return (scan_sort_key, upstream `sort` expression) for /v1/overdue-results."""
    key = clean_text(value).lower() or "enrollment"
    if key not in OVERDUE_SCAN_SORTS:
        raise InputError(
            f"Unknown scan_sort value: {value!r}. Allowed values: {', '.join(OVERDUE_SCAN_SORTS)}."
        )
    return key, OVERDUE_SCAN_SORTS[key]


# --------------------------------------------------------------------------- #
# /v1/overdue-results
# --------------------------------------------------------------------------- #
def overdue_results_core(
    sc: SourceClient,
    today: date,
    *,
    sponsor: str | None = None,
    sponsor_scope: str = "lead",
    condition: str | None = None,
    phases: list[str] | None = None,
    sponsor_classes: list[str] | None = None,
    statuses: list[str] | None = None,
    min_overdue_days: int = 0,
    max_overdue_days: int | None = None,
    include_waived: bool = False,
    violation_only: bool = False,
    fdaaa_applicable_only: bool = True,
    scan_sort: str = "enrollment",
    limit: int = 25,
    max_studies_scan: int = 300,
) -> dict[str, Any]:
    phase_list, class_list, status_list = _validated_common(
        phases=phases,
        sponsor_classes=sponsor_classes,
        statuses=statuses,
        default_statuses=CLOSED_STATUSES,
    )
    scope = _validated_scope(sponsor_scope)
    scan_sort_key, sort = _validated_scan_sort(scan_sort)
    sponsor_clean = clean_text(sponsor) or None
    condition_clean = clean_text(condition) or None

    if max_overdue_days is not None and max_overdue_days < max(1, min_overdue_days):
        raise InputError("max_overdue_days must be greater than or equal to min_overdue_days.")

    # Upstream PCD range: a study is overdue by >= d days when its primary completion date
    # (evaluated at end of period) is <= (today - 1 year) - d days.
    cutoff_hi = add_years(today, -RESULTS_DEADLINE_YEARS) - timedelta(days=min_overdue_days)
    cutoff_lo_str = (
        (add_years(today, -RESULTS_DEADLINE_YEARS) - timedelta(days=max_overdue_days)).isoformat()
        if max_overdue_days is not None
        else "MIN"
    )

    advanced = build_advanced_filter(
        study_type="INTERVENTIONAL",
        has_results=False,
        pcd_range=(cutoff_lo_str, cutoff_hi.isoformat()),
        phases=phase_list,
        sponsor_classes=class_list,
        violation_only=violation_only,
        fdaaa_applicable_only=fdaaa_applicable_only,
    )
    params = build_query_params(
        advanced=advanced,
        statuses=status_list,
        sort=sort,
        sponsor=sponsor_clean,
        sponsor_scope=scope,
        condition=condition_clean,
    )

    raw_studies, meta = _fetch_studies(sc, params, max_studies_scan)

    threshold = max(1, min_overdue_days)
    matched: list[dict[str, Any]] = []
    waived_excluded = 0
    missing_in_scan = 0
    excluded_not_fdaaa = 0
    applicability_counts: dict[str, int] = {"applicable": 0, "unknown": 0, "not_applicable": 0}
    for raw in raw_studies:
        rec = normalize_study(raw)
        if rec is None:
            continue
        annotate_timing(rec, today)
        annotate_fdaaa(rec)
        applicability_counts[rec["fdaaa_applicability"]] = applicability_counts.get(rec["fdaaa_applicability"], 0) + 1
        if rec["has_results"]:
            continue  # safety: upstream already filters HasResults=false
        if rec["results_status"] == "waived":
            waived_excluded += 1
            if not include_waived:
                continue
        if fdaaa_applicable_only and rec["fdaaa_applicability"] == "not_applicable":
            excluded_not_fdaaa += 1
            continue
        missing_in_scan += 1
        overdue = rec.get("overdue_days")
        if overdue is None or overdue < threshold:
            continue
        if max_overdue_days is not None and overdue > max_overdue_days:
            continue
        score_delay_risk(rec)
        matched.append(rec)

    matched.sort(key=lambda r: (-r["delay_risk_score"], -(r["overdue_days"] or 0), r["nct_id"]))
    records = [public_record(r) for r in matched[:limit]]

    band_counts = _band_counts(matched)
    overdue_values = [r["overdue_days"] or 0 for r in matched]
    highest = max((r["delay_risk_score"] for r in matched), default=0)

    summary = {
        "studies_scanned": meta["studies_scanned"],
        "missing_results_studies_in_scan": missing_in_scan,
        "no_results_past_one_year_deadline_matched": len(matched),
        "records_returned": len(records),
        "upstream_no_results_past_one_year_deadline_candidates": meta["upstream_total"],
        "truncated": meta["truncated"],
        "highest_delay_risk_score": highest,
        "delay_risk_band_counts": band_counts,
        "critical_count": band_counts["critical"],
        "high_or_above_count": band_counts["critical"] + band_counts["high"],
        "max_overdue_days": max(overdue_values) if overdue_values else 0,
        "mean_overdue_days": round(sum(overdue_values) / len(overdue_values), 1) if overdue_values else 0,
        "median_overdue_days": _median(overdue_values),
        "violation_flagged_studies": sum(1 for r in matched if r.get("fdaaa801_violation")),
        "certification_or_extension_studies": sum(
            1 for r in matched if r.get("results_status") == "certification_or_extension"
        ),
        "waived_results_excluded": waived_excluded,
        "excluded_not_fdaaa_applicable": excluded_not_fdaaa,
        "fdaaa_applicability_counts": applicability_counts,
        "count_semantics": (
            "no_results_past_one_year_deadline_* counts are timing indicators (no posted results 1 year after "
            "primary completion date), not legal violation findings. Only violation_flagged_studies counts "
            "official FDAAA 801 violation annotations."
        ),
        "phase_counts": _phase_counts(matched),
        "status_counts": _status_counts(matched),
        "top_sponsors": _top_sponsors(matched, 5),
    }

    evidence = _scan_meta_evidence(sc, meta, advanced, status_list, sort, today)
    evidence["cache_hits"] = sc.cache_hits
    evidence["scan_sort"] = scan_sort_key
    evidence["overdue_window_days"] = {"min_overdue_days": min_overdue_days, "max_overdue_days": max_overdue_days}
    evidence["upstream_pcd_range"] = [cutoff_lo_str, cutoff_hi.isoformat()]
    evidence["upstream_sponsor_query"] = sponsor_clean
    evidence["upstream_sponsor_scope"] = scope if sponsor_clean else None
    evidence["upstream_condition_query"] = condition_clean

    return {
        "query": {
            "sponsor": sponsor_clean,
            "sponsor_scope": scope,
            "condition": condition_clean,
            "phases": phase_list,
            "sponsor_classes": class_list,
            "statuses": status_list,
            "min_overdue_days": min_overdue_days,
            "max_overdue_days": max_overdue_days,
            "include_waived": include_waived,
            "violation_only": violation_only,
            "fdaaa_applicable_only": fdaaa_applicable_only,
            "scan_sort": scan_sort_key,
            "limit": limit,
            "max_studies_scan": max_studies_scan,
        },
        "as_of": today.isoformat(),
        "summary": summary,
        "overdue_results": records,
        "evidence": evidence,
        "disclaimer": DISCLAIMER,
    }


# --------------------------------------------------------------------------- #
# /v1/sponsor-risk
# --------------------------------------------------------------------------- #
def matched_names_preview(closed_total: int, raw_studies: list[dict[str, Any]]) -> bool:
    """True when the upstream query returned any study for the sponsor."""
    return bool(raw_studies) or closed_total > 0


def sponsor_risk_core(
    sc: SourceClient,
    today: date,
    *,
    sponsor: str,
    sponsor_scope: str = "lead",
    phases: list[str] | None = None,
    sponsor_classes: list[str] | None = None,
    statuses: list[str] | None = None,
    fdaaa_applicable_only: bool = True,
    limit: int = 25,
    max_studies_scan: int = 300,
) -> dict[str, Any]:
    sponsor_clean = clean_text(sponsor)
    if not sponsor_clean:
        raise InputError("sponsor is required — pass a sponsor name such as `Pfizer`.")
    phase_list, class_list, status_list = _validated_common(
        phases=phases,
        sponsor_classes=sponsor_classes,
        statuses=statuses,
        default_statuses=CLOSED_STATUSES,
    )
    scope = _validated_scope(sponsor_scope)

    # 1) total closed interventional studies for the sponsor (exact upstream count;
    #    filtered to FDAAA-applicable studies by default so inapplicable studies do not dilute or inflate the score)
    closed_adv = build_advanced_filter(
        study_type="INTERVENTIONAL",
        phases=phase_list,
        sponsor_classes=class_list,
        fdaaa_applicable_only=fdaaa_applicable_only,
    )
    closed_params = build_query_params(
        advanced=closed_adv, statuses=status_list, sort="PrimaryCompletionDate:desc",
        sponsor=sponsor_clean, sponsor_scope=scope,
    )
    closed_total = _count_only(sc, closed_params) or 0

    # 2) missing-results scan: closed studies, hasResults=false, primaryCompletionDate <= today
    missing_adv = build_advanced_filter(
        study_type="INTERVENTIONAL",
        has_results=False,
        pcd_range=("MIN", today.isoformat()),
        phases=phase_list,
        sponsor_classes=class_list,
        fdaaa_applicable_only=fdaaa_applicable_only,
    )
    sort = "PrimaryCompletionDate:desc"
    missing_params = build_query_params(
        advanced=missing_adv, statuses=status_list, sort=sort,
        sponsor=sponsor_clean, sponsor_scope=scope,
    )
    raw_studies, meta = _fetch_studies(sc, missing_params, max_studies_scan)
    missing_total = meta["upstream_total"] or 0

    # 3) exact upstream count of overdue candidates (PCD <= today - 1 year, no results)
    overdue_adv = build_advanced_filter(
        study_type="INTERVENTIONAL",
        has_results=False,
        pcd_range=("MIN", add_years(today, -RESULTS_DEADLINE_YEARS).isoformat()),
        phases=phase_list,
        sponsor_classes=class_list,
        fdaaa_applicable_only=fdaaa_applicable_only,
    )
    overdue_params = build_query_params(
        advanced=overdue_adv, statuses=status_list, sort="PrimaryCompletionDate:desc",
        sponsor=sponsor_clean, sponsor_scope=scope,
    )
    overdue_candidates = _count_only(sc, overdue_params) or 0

    # normalize + timing + FDAAA applicability + scoring on the scan sample
    scanned: list[dict[str, Any]] = []
    applicability_counts: dict[str, int] = {"applicable": 0, "unknown": 0, "not_applicable": 0}
    for raw in raw_studies:
        rec = normalize_study(raw)
        if rec is None:
            continue
        annotate_timing(rec, today)
        annotate_fdaaa(rec)
        applicability_counts[rec["fdaaa_applicability"]] = applicability_counts.get(rec["fdaaa_applicability"], 0) + 1
        if rec["has_results"]:
            continue
        score_delay_risk(rec)
        scanned.append(rec)

    # Studies with unknown applicability (older records) are labelled but kept out of the sponsor score.
    applicable_scanned = [r for r in scanned if r.get("fdaaa_applicability") == "applicable"]
    unknown_applicability_scanned = [r for r in scanned if r.get("fdaaa_applicability") == "unknown"]
    not_applicable_scanned = [r for r in scanned if r.get("fdaaa_applicability") == "not_applicable"]

    score_pool = applicable_scanned
    if fdaaa_applicable_only:
        # inapplicable studies are dropped; unknown-applicability studies stay in the list (labelled)
        # but are excluded from the sponsor compliance score below
        overdue_recs = [
            r
            for r in scanned
            if r.get("fdaaa_applicability") != "not_applicable"
            and r.get("results_status") != "waived"
            and (r.get("overdue_days") or 0) >= 1
        ]
    else:
        # explicit opt-out: show all non-waived past-deadline studies, but the score still uses applicable only
        overdue_recs = [
            r for r in scanned if r.get("results_status") != "waived" and (r.get("overdue_days") or 0) >= 1
        ]
    overdue_recs.sort(key=lambda r: (-r["delay_risk_score"], -(r["overdue_days"] or 0), r["nct_id"]))

    score_overdue = [
        r for r in score_pool if r.get("results_status") != "waived" and (r.get("overdue_days") or 0) >= 1
    ]
    max_overdue_days = max((r["overdue_days"] or 0 for r in score_overdue), default=0)
    violation_scanned = sum(1 for r in score_pool if r.get("fdaaa801_violation"))

    sponsor_not_found = bool(
        closed_total == 0
        and missing_total == 0
        and overdue_candidates == 0
        and not scanned
        and not matched_names_preview(closed_total, raw_studies)
    )

    risk = score_sponsor(
        closed_total=closed_total,
        missing_total=missing_total,
        overdue_candidates=overdue_candidates,
        max_overdue_days=max_overdue_days,
        violation_scanned=violation_scanned,
    )
    band = risk["risk_band"]

    # resolved sponsor name: most frequent lead sponsor name in the scanned sample
    name_counter: dict[str, int] = {}
    class_counter: dict[str, int] = {}
    for r in scanned:
        if r.get("lead_sponsor_name"):
            name_counter[r["lead_sponsor_name"]] = name_counter.get(r["lead_sponsor_name"], 0) + 1
        if r.get("lead_sponsor_class"):
            class_counter[r["lead_sponsor_class"]] = class_counter.get(r["lead_sponsor_class"], 0) + 1
    matched_names = [k for k, _ in sorted(name_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
    resolved_name = matched_names[0] if matched_names else sponsor_clean
    resolved_class = (
        sorted(class_counter.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if class_counter else None
    )

    band_counts = _band_counts(overdue_recs)
    records = [public_record(r) for r in overdue_recs[:limit]]

    summary = {
        "compliance_risk_score": risk["compliance_risk_score"],
        "risk_band": band,
        "sponsor_not_found": sponsor_not_found,
        "action_required": build_sponsor_action(band, risk["compliance_risk_score"], sponsor_not_found=sponsor_not_found),
        "fdaaa_applicable_only": fdaaa_applicable_only,
        "closed_studies_total": closed_total,
        "results_posted_count": max(0, closed_total - missing_total),
        "missing_results_total": missing_total,
        "no_results_past_one_year_deadline_total": overdue_candidates,
        "not_yet_due_total": max(0, missing_total - overdue_candidates),
        "results_posting_rate": round((closed_total - missing_total) / closed_total, 4) if closed_total else None,
        "no_results_past_one_year_deadline_rate": round(overdue_candidates / closed_total, 4) if closed_total else None,
        "scanned_studies": len(scanned),
        "fdaaa_applicable_studies_scanned": len(applicable_scanned),
        "unknown_fdaaa_applicability_scanned": len(unknown_applicability_scanned),
        "not_fdaaa_applicable_scanned": len(not_applicable_scanned),
        "fdaaa_applicability_counts": applicability_counts,
        "no_results_past_one_year_deadline_studies_scanned": len(overdue_recs),
        "no_results_past_one_year_deadline_studies_returned": len(records),
        "results_waived_scanned": sum(1 for r in scanned if r.get("results_status") == "waived"),
        "certification_or_extension_scanned": sum(
            1 for r in scanned if r.get("results_status") == "certification_or_extension"
        ),
        "violation_flagged_studies_scanned": violation_scanned,
        "max_days_past_results_deadline_scanned": max_overdue_days,
        "delay_risk_band_counts": band_counts,
        "highest_delay_risk_score": max((r["delay_risk_score"] for r in overdue_recs), default=0),
        "top_overdue_sponsor_names": matched_names,
        "count_semantics": (
            "no_results_past_one_year_deadline_* counts are timing indicators (no posted results 1 year after "
            "primary completion date), not legal violation findings. violation_flagged_studies_scanned counts "
            "official FDAAA 801 violation annotations."
        ),
    }

    evidence = {
        "sources_checked": [CT_API_URL],
        "source_name": "ClinicalTrials.gov API v2 (U.S. National Library of Medicine, public domain)",
        "as_of_date": today.isoformat(),
        "api_requests": sc.requests,
        "cache_hits": sc.cache_hits,
        "queries": {
            "closed_total": {"filter_advanced": closed_adv, "status_filter": status_list, "total_count": closed_total},
            "missing_results_scan": {
                "filter_advanced": missing_adv,
                "status_filter": status_list,
                "sort": sort,
                "pages_fetched": meta["pages_fetched"],
                "upstream_total_count": meta["upstream_total"],
                "studies_scanned": meta["studies_scanned"],
                "truncated": meta["truncated"],
            },
            "no_results_past_one_year_deadline_count": {
                "filter_advanced": overdue_adv,
                "status_filter": status_list,
                "total_count": overdue_candidates,
            },
        },
        "scoring_model": "v1.0",
    }

    return {
        "query": {
            "sponsor": sponsor_clean,
            "sponsor_scope": scope,
            "phases": phase_list,
            "sponsor_classes": class_list,
            "statuses": status_list,
            "fdaaa_applicable_only": fdaaa_applicable_only,
            "limit": limit,
            "max_studies_scan": max_studies_scan,
        },
        "as_of": today.isoformat(),
        "sponsor": {
            "query": sponsor_clean,
            "resolved_name": resolved_name,
            "class": resolved_class,
            "matched_names": matched_names,
            "sponsor_not_found": sponsor_not_found,
        },
        "summary": summary,
        "risk": risk,
        "overdue_studies": records,
        "evidence": evidence,
        "disclaimer": DISCLAIMER,
    }


# --------------------------------------------------------------------------- #
# /v1/upcoming-completions
# --------------------------------------------------------------------------- #
def upcoming_completions_core(
    sc: SourceClient,
    today: date,
    *,
    days_ahead: int = 90,
    sponsor: str | None = None,
    sponsor_scope: str = "lead",
    condition: str | None = None,
    phases: list[str] | None = None,
    sponsor_classes: list[str] | None = None,
    statuses: list[str] | None = None,
    include_completions: bool = True,
    include_results_deadlines: bool = True,
    fdaaa_applicable_only: bool = True,
    limit: int = 25,
    max_studies_scan: int = 300,
) -> dict[str, Any]:
    phase_list, class_list, status_list = _validated_common(
        phases=phases,
        sponsor_classes=sponsor_classes,
        statuses=statuses,
        default_statuses=ACTIVE_STATUSES,
    )
    scope = _validated_scope(sponsor_scope)
    sponsor_clean = clean_text(sponsor) or None
    condition_clean = clean_text(condition) or None

    window_end = today + timedelta(days=days_ahead)

    # ---- list A: active studies whose primary completion date lands in the window ----
    completions_all: list[dict[str, Any]] = []
    comp_meta: dict[str, Any] = {"pages_fetched": 0, "upstream_total": None, "studies_scanned": 0, "truncated": False}
    comp_adv = ""
    if include_completions:
        comp_adv = build_advanced_filter(
            study_type="INTERVENTIONAL",
            has_results=None,
            pcd_range=(today.isoformat(), window_end.isoformat()),
            phases=phase_list,
            sponsor_classes=class_list,
        )
        comp_params = build_query_params(
            advanced=comp_adv, statuses=status_list, sort="PrimaryCompletionDate:asc",
            sponsor=sponsor_clean, sponsor_scope=scope, condition=condition_clean,
        )
        comp_raw, comp_meta = _fetch_studies(sc, comp_params, max_studies_scan)
        for raw in comp_raw:
            rec = normalize_study(raw)
            if rec is None:
                continue
            annotate_timing(rec, today)
            annotate_fdaaa(rec)
            d_day = rec.get("days_to_primary_completion")
            if d_day is None or d_day < 0 or d_day > days_ahead:
                continue
            score_delay_risk(rec)
            completions_all.append(rec)
        completions_all.sort(key=lambda r: (r["days_to_primary_completion"], r["nct_id"]))

    # ---- list B: closed studies without results whose 1-year results deadline lands in the window ----
    deadlines_all: list[dict[str, Any]] = []
    dl_meta: dict[str, Any] = {"pages_fetched": 0, "upstream_total": None, "studies_scanned": 0, "truncated": False}
    dl_adv = ""
    if include_results_deadlines:
        # pcd + 1y in [today, today + days_ahead]  <=>  pcd in [today - 1y, today - 1y + days_ahead]
        pcd_lo = add_years(today, -RESULTS_DEADLINE_YEARS)
        pcd_hi = pcd_lo + timedelta(days=days_ahead)
        dl_adv = build_advanced_filter(
            study_type="INTERVENTIONAL",
            has_results=False,
            pcd_range=(pcd_lo.isoformat(), pcd_hi.isoformat()),
            phases=phase_list,
            sponsor_classes=class_list,
            fdaaa_applicable_only=fdaaa_applicable_only,
        )
        dl_params = build_query_params(
            advanced=dl_adv, statuses=list(CLOSED_STATUSES), sort="PrimaryCompletionDate:asc",
            sponsor=sponsor_clean, sponsor_scope=scope, condition=condition_clean,
        )
        dl_raw, dl_meta = _fetch_studies(sc, dl_params, max_studies_scan)
        for raw in dl_raw:
            rec = normalize_study(raw)
            if rec is None:
                continue
            annotate_timing(rec, today)
            annotate_fdaaa(rec)
            if rec.get("has_results") or rec.get("results_status") == "waived":
                continue
            if fdaaa_applicable_only and rec.get("fdaaa_applicability") == "not_applicable":
                continue
            days_until = rec.get("days_until_results_due")
            if days_until is None or days_until < 0 or days_until > days_ahead:
                continue
            score_delay_risk(rec)
            deadlines_all.append(rec)
        deadlines_all.sort(key=lambda r: (-r["delay_risk_score"], r["days_until_results_due"], r["nct_id"]))

    completion_records = [public_record(r) for r in completions_all[:limit]]
    deadline_records = [public_record(r) for r in deadlines_all[:limit]]

    comp_band_counts = _band_counts(completions_all)
    dl_band_counts = _band_counts(deadlines_all)

    summary = {
        "upcoming_completion_count": len(completions_all),
        "upcoming_completions_returned": len(completion_records),
        "upcoming_within_30_days": sum(1 for r in completions_all if (r["days_to_primary_completion"] or 0) <= 30),
        "results_deadline_count": len(deadlines_all),
        "results_deadlines_returned": len(deadline_records),
        "results_due_within_30_days": sum(1 for r in deadlines_all if (r["days_until_results_due"] or 0) <= 30),
        "next_primary_completion_date": (
            completions_all[0]["primary_completion_date"] if completions_all else None
        ),
        "next_primary_completion_days": (
            completions_all[0]["days_to_primary_completion"] if completions_all else None
        ),
        "next_results_deadline": (
            min((r["effective_results_due_date"] for r in deadlines_all if r.get("effective_results_due_date")), default=None)
        ),
        "delay_risk_band_counts": dl_band_counts,
        "upcoming_completion_band_counts": comp_band_counts,
        "critical_count": dl_band_counts["critical"],
        "high_or_above_count": dl_band_counts["critical"] + dl_band_counts["high"],
        "phase_counts_upcoming": _phase_counts(completions_all),
        "phase_counts_results_due": _phase_counts(deadlines_all),
        "top_sponsors_upcoming": _top_sponsors_upcoming(completions_all, 5),
        "truncated": bool(comp_meta["truncated"] or dl_meta["truncated"]),
    }

    evidence = {
        "sources_checked": [CT_API_URL],
        "source_name": "ClinicalTrials.gov API v2 (U.S. National Library of Medicine, public domain)",
        "as_of_date": today.isoformat(),
        "window": {"from": today.isoformat(), "to": window_end.isoformat(), "days_ahead": days_ahead},
        "api_requests": sc.requests,
        "cache_hits": sc.cache_hits,
        "completion_scan": {
            "filter_advanced": comp_adv,
            "status_filter": status_list,
            "sort": "PrimaryCompletionDate:asc",
            **comp_meta,
        },
        "results_deadline_scan": {
            "filter_advanced": dl_adv,
            "status_filter": list(CLOSED_STATUSES),
            "sort": "PrimaryCompletionDate:asc",
            **dl_meta,
        },
        "scoring_model": "v1.0",
    }

    return {
        "query": {
            "days_ahead": days_ahead,
            "sponsor": sponsor_clean,
            "sponsor_scope": scope,
            "condition": condition_clean,
            "phases": phase_list,
            "sponsor_classes": class_list,
            "statuses": status_list,
            "include_completions": include_completions,
            "include_results_deadlines": include_results_deadlines,
            "fdaaa_applicable_only": fdaaa_applicable_only,
            "limit": limit,
            "max_studies_scan": max_studies_scan,
        },
        "as_of": today.isoformat(),
        "summary": summary,
        "upcoming_completions": completion_records,
        "results_deadlines_due": deadline_records,
        "evidence": evidence,
        "disclaimer": DISCLAIMER,
    }
