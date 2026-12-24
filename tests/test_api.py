"""pytest suite for the ClinicalTrials.gov Sponsor Compliance & Delay Radar API.

- Mocked tests replay real ClinicalTrials.gov API v2 responses captured in tests/fixtures/
  (no network needed; run with ``-m 'not live'``).
- Live tests (marked ``live``) hit the real clinicaltrials.gov API v2.
"""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from app import radar as R
from app.main import API_NAME, app, get_source_client
from app.sources import SourceClient, TTLCache, clear_cache

FIX = Path(__file__).parent / "fixtures"
AS_OF = "2026-12-23"
TODAY = date(2026, 12, 23)

EMPTY = {"studies": [], "totalCount": 0}


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# mock ClinicalTrials.gov API v2 router
# --------------------------------------------------------------------------- #
class Recorder:
    """httpx.MockTransport handler that replays fixtures and records request params."""

    def __init__(self, overrides: list[tuple[Callable[[httpx.QueryParams], bool], Any]] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.pairs: list[list[tuple[str, str]]] = []
        self.overrides = overrides or []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        self.calls.append(dict(params.multi_items()))
        self.pairs.append(list(params.multi_items()))
        for pred, resp in self.overrides:
            if pred(params):
                return resp() if callable(resp) else resp
        return httpx.Response(200, json=self.route(params))

    @staticmethod
    def route(params: httpx.QueryParams) -> dict[str, Any]:
        adv = params.get("filter.advanced", "") or ""
        if "AREA[FDAAA801Violation]true" in adv:
            return fixture("violations.json")
        if params.get("pageSize") == "1" and params.get("fields") == "NCTId":
            if "AREA[HasResults]false" in adv:
                return fixture("sponsor_overdue_count.json")
            return fixture("sponsor_closed_count.json")
        if "RANGE[2025-12-23,2026-03-23]" in adv:
            return fixture("results_deadline_due.json")
        if "RANGE[2026-12-23,2027-03-23]" in adv:
            return fixture("upcoming_completions.json")
        if "RANGE[MIN,2026-12-23]" in adv and (
            params.get("query.lead") == "Pfizer" or params.get("query.spons") == "Pfizer"
        ):
            return fixture("sponsor_missing_scan.json")
        if "RANGE[MIN,2025-12-23]" in adv:
            return fixture("overdue_scan.json")
        return EMPTY


@pytest.fixture
def client_factory():
    """Build a TestClient whose SourceClient talks to an httpx.MockTransport."""
    clients: list[TestClient] = []

    def _make(handler: Callable[[httpx.Request], httpx.Response]) -> TestClient:
        def override():
            http = httpx.Client(transport=httpx.MockTransport(handler), timeout=10.0)
            try:
                yield SourceClient(http, cache=TTLCache())
            finally:
                http.close()

        app.dependency_overrides[get_source_client] = override
        client = TestClient(app)
        clients.append(client)
        return client

    yield _make
    app.dependency_overrides.clear()


@pytest.fixture
def api(client_factory) -> TestClient:
    return client_factory(Recorder())


def by_nct(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["nct_id"]: r for r in records}


def raw_study(name: str, nct_id: str) -> dict[str, Any]:
    """A real raw study record from a fixture."""
    for s in fixture(name)["studies"]:
        if s["protocolSection"]["identificationModule"]["nctId"] == nct_id:
            return copy.deepcopy(s)
    raise KeyError(nct_id)


# --------------------------------------------------------------------------- #
# unit tests — date helpers
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "value,expected_date,precision",
    [
        ("2024-12-15", date(2024, 12, 15), "day"),
        ("2024-12", date(2024, 12, 31), "month"),
        ("2024-02", date(2024, 2, 29), "month"),
        ("2023-02", date(2023, 2, 28), "month"),
        ("2023-12", date(2023, 12, 31), "month"),
        ("2024", date(2024, 12, 31), "year"),
    ],
)
def test_parse_partial_date_valid(value, expected_date, precision):
    assert R.parse_partial_date(value) == (expected_date, precision)


@pytest.mark.parametrize("value", [None, "", "abc", "2024-13", "2024-12-32", "2024-1", 1234, "2024/12/01"])
def test_parse_partial_date_invalid(value):
    assert R.parse_partial_date(value) == (None, None)


def test_add_years_handles_leap_day_and_negative():
    assert R.add_years(date(2024, 2, 29), 1) == date(2025, 2, 28)
    assert R.add_years(date(2026, 12, 23), -1) == date(2025, 12, 23)
    assert R.add_years(date(2025, 12, 23), 1) == date(2026, 12, 23)
    assert R.add_years(date(2024, 2, 29), 4) == date(2028, 2, 29)


def test_clean_text_and_helpers():
    assert R.clean_text("  a   b \n c ") == "a b c"
    assert R.clean_text(None) == ""
    assert R._as_str_list("x") == ["x"]
    assert R._as_str_list(["x", None, "y"]) == ["x", "y"]
    assert R._as_str_list(None) == []
    assert R._median([3, 1, 2]) == 2
    assert R._median([1, 2, 3, 4]) == 2.5
    assert R._median([]) is None


# --------------------------------------------------------------------------- #
# unit tests — token validation & filters
# --------------------------------------------------------------------------- #
def test_normalize_tokens_uppercases_and_dedupes():
    assert R.normalize_tokens(["phase3", " PHASE3 ", "phase2"], R.ALLOWED_PHASES, "phase") == ["PHASE3", "PHASE2"]
    assert R.normalize_tokens([], R.ALLOWED_PHASES, "phase") == []


def test_normalize_tokens_rejects_unknown():
    with pytest.raises(R.InputError) as exc:
        R.normalize_tokens(["PHASE9"], R.ALLOWED_PHASES, "phase")
    assert "Unknown phase value" in str(exc.value)


def test_build_advanced_filter_combinations():
    assert R.build_advanced_filter(study_type="INTERVENTIONAL") == "AREA[StudyType]INTERVENTIONAL"
    assert (
        R.build_advanced_filter(study_type="INTERVENTIONAL", has_results=False)
        == "AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false"
    )
    assert (
        R.build_advanced_filter(
            study_type="INTERVENTIONAL", has_results=False, pcd_range=("MIN", "2025-12-23")
        )
        == "AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false AND AREA[PrimaryCompletionDate]RANGE[MIN,2025-12-23]"
    )
    assert (
        R.build_advanced_filter(phases=["PHASE3"])
        == "AREA[StudyType]INTERVENTIONAL AND AREA[Phase]PHASE3"
    )
    assert (
        R.build_advanced_filter(phases=["PHASE2", "PHASE3"], sponsor_classes=["INDUSTRY", "NIH"])
        == "AREA[StudyType]INTERVENTIONAL AND AREA[Phase](PHASE2 OR PHASE3) AND AREA[LeadSponsorClass](INDUSTRY OR NIH)"
    )
    assert (
        R.build_advanced_filter(study_type=None, violation_only=True)
        == "AREA[FDAAA801Violation]true"
    )
    assert R.build_advanced_filter(study_type="INTERVENTIONAL", has_results=True).endswith("AREA[HasResults]true")


def test_build_query_params_sponsor_scope_and_condition():
    params = R.build_query_params(
        advanced="AREA[StudyType]INTERVENTIONAL",
        statuses=["COMPLETED", "TERMINATED", "WITHDRAWN"],
        sort="PrimaryCompletionDate:desc",
        sponsor="Pfizer",
        sponsor_scope="lead",
    )
    d = dict(params)
    assert d["filter.overallStatus"] == "COMPLETED,TERMINATED,WITHDRAWN"
    assert d["sort"] == "PrimaryCompletionDate:desc"
    assert d["query.lead"] == "Pfizer"
    assert "query.spons" not in d
    assert d["fields"] == ",".join(R.STUDY_FIELDS)

    params_any = R.build_query_params(
        advanced="x", statuses=["COMPLETED"], sort="EnrollmentCount:desc",
        sponsor="Pfizer", sponsor_scope="any", condition="diabetes",
    )
    d2 = dict(params_any)
    assert d2["query.spons"] == "Pfizer"
    assert "query.lead" not in d2
    assert d2["query.cond"] == "diabetes"


def test_validated_scan_sort():
    assert R._validated_scan_sort("enrollment") == ("enrollment", "EnrollmentCount:desc")
    assert R._validated_scan_sort("recent") == ("recent", "PrimaryCompletionDate:desc")
    assert R._validated_scan_sort("oldest") == ("oldest", "PrimaryCompletionDate:asc")
    assert R._validated_scan_sort(None) == ("enrollment", "EnrollmentCount:desc")
    with pytest.raises(R.InputError):
        R._validated_scan_sort("newest")


def test_validated_scope():
    assert R._validated_scope("lead") == "lead"
    assert R._validated_scope("ANY") == "any"
    assert R._validated_scope(None) == "lead"
    with pytest.raises(R.InputError):
        R._validated_scope("all")


# --------------------------------------------------------------------------- #
# unit tests — normalization
# --------------------------------------------------------------------------- #
def test_normalize_study_real_record():
    raw = raw_study("overdue_scan.json", "NCT02987270")
    rec = R.normalize_study(raw)
    assert rec is not None
    assert rec["nct_id"] == "NCT02987270"
    assert rec["overall_status"] == "COMPLETED"
    assert rec["study_type"] == "INTERVENTIONAL"
    assert rec["phases"] == ["PHASE3"]
    assert rec["lead_sponsor_name"] == "Simon Kariuki"
    assert rec["lead_sponsor_class"] == "OTHER"
    assert rec["enrollment_count"] == 90000
    assert rec["primary_completion_date"] == "2015-08"
    assert rec["primary_completion_date_type"] == "ACTUAL"
    assert rec["has_results"] is False
    assert rec["results_waived"] is False
    assert rec["fdaaa801_violation"] is False
    assert rec["nct_url"] == "https://clinicaltrials.gov/study/NCT02987270"
    assert rec["collaborators"] == ["Centers for Disease Control and Prevention"]
    assert rec["conditions"] == ["Malaria,Falciparum"]
    assert "Dihydroartemisinin-piperaquine" in rec["interventions"]


def test_normalize_study_violation_annotation():
    raw = raw_study("violations.json", "NCT04857359")
    rec = R.normalize_study(raw)
    assert rec["fdaaa801_violation"] is True
    assert len(rec["violation_events"]) == 1
    ev = rec["violation_events"][0]
    assert ev["type"] == "VIOLATION_IDENTIFIED"
    assert ev["issued_date"] == "2026-10-07"
    assert ev["posted_date"] == "2026-10-27"
    assert "Failure to Submit" in ev["description"]


def test_normalize_study_returns_none_without_nct_id():
    assert R.normalize_study({}) is None
    assert R.normalize_study({"protocolSection": {"identificationModule": {}}}) is None
    assert R.normalize_study("garbage") is None  # type: ignore[arg-type]


def test_normalize_study_tolerates_missing_modules():
    rec = R.normalize_study({"protocolSection": {"identificationModule": {"nctId": "nct00000001"}}})
    assert rec["nct_id"] == "NCT00000001"
    assert rec["phases"] == []
    assert rec["enrollment_count"] is None
    assert rec["primary_completion_date"] is None
    assert rec["has_results"] is False


# --------------------------------------------------------------------------- #
# unit tests — timing annotation (FDAAA 801 deadline rules)
# --------------------------------------------------------------------------- #
def _base_rec(**overrides: Any) -> dict[str, Any]:
    rec = {
        "nct_id": "NCT00000001",
        "brief_title": "t",
        "official_title": None,
        "acronym": None,
        "nct_url": "https://clinicaltrials.gov/study/NCT00000001",
        "overall_status": "COMPLETED",
        "why_stopped": None,
        "study_type": "INTERVENTIONAL",
        "phases": ["PHASE3"],
        "conditions": [],
        "interventions": [],
        "lead_sponsor_name": "Acme",
        "lead_sponsor_class": "INDUSTRY",
        "collaborators": [],
        "responsible_party_type": "SPONSOR",
        "enrollment_count": 100,
        "enrollment_type": "ACTUAL",
        "start_date": None,
        "primary_completion_date": "2024-06-15",
        "primary_completion_date_type": "ACTUAL",
        "completion_date": None,
        "completion_date_type": None,
        "study_first_post_date": None,
        "study_first_submit_date": None,
        "last_update_post_date": None,
        "last_update_submit_date": None,
        "status_verified_date": None,
        "has_results": False,
        "results_waived": False,
        "delayed_posting": False,
        "results_first_submit_date": None,
        "results_first_post_date": None,
        "disp_first_submit_date": None,
        "disp_first_post_date": None,
        "fdaaa801_violation": False,
        "violation_events": [],
        "is_fda_regulated_drug": True,
        "is_fda_regulated_device": False,
    }
    rec.update(overrides)
    return rec


def test_fdaaa_applicability_rules():
    # both flags false -> not applicable
    r = R.fdaaa_applicability(_base_rec(is_fda_regulated_drug=False, is_fda_regulated_device=False))
    assert r["status"] == "not_applicable"
    # missing both flags (older records) -> unknown
    r = R.fdaaa_applicability(_base_rec(is_fda_regulated_drug=None, is_fda_regulated_device=None))
    assert r["status"] == "unknown"
    # Phase 1 / Early Phase 1 drug-only studies -> not applicable
    assert R.fdaaa_applicability(_base_rec(phases=["PHASE1"]))["status"] == "not_applicable"
    assert R.fdaaa_applicability(_base_rec(phases=["EARLY_PHASE1"]))["status"] == "not_applicable"
    # Phase 1/2 mixed and Phase 2+ drug studies stay applicable
    assert R.fdaaa_applicability(_base_rec(phases=["PHASE1", "PHASE2"]))["status"] == "applicable"
    assert R.fdaaa_applicability(_base_rec(phases=["PHASE2"]))["status"] == "applicable"
    # completed before the FDAAA effective date -> not applicable
    assert R.fdaaa_applicability(_base_rec(primary_completion_date="2008-01-17"))["status"] == "not_applicable"
    assert R.fdaaa_applicability(_base_rec(primary_completion_date="2008-01-18"))["status"] == "applicable"
    # device-regulated study (phase NA) -> applicable
    dev = _base_rec(is_fda_regulated_drug=False, is_fda_regulated_device=True, phases=["NA"])
    assert R.fdaaa_applicability(dev)["status"] == "applicable"
    # Phase 1 but device-regulated -> applicable (device trials are not the Phase 1 drug exclusion)
    devp1 = _base_rec(is_fda_regulated_drug=True, is_fda_regulated_device=True, phases=["PHASE1"])
    assert R.fdaaa_applicability(devp1)["status"] == "applicable"
    # WITHDRAWN -> not applicable regardless of flags
    wd = _base_rec(overall_status="WITHDRAWN")
    assert R.fdaaa_applicability(wd)["status"] == "not_applicable"
    # missing primary completion date -> unknown
    unk = _base_rec(primary_completion_date=None)
    assert R.fdaaa_applicability(unk)["status"] == "unknown"
    # annotate_fdaaa fills the label + reasons
    rec = R.annotate_fdaaa(_base_rec())
    assert rec["fdaaa_applicability"] == "applicable"
    assert rec["fdaaa_applicability_reasons"]


def test_normalize_study_reads_fdaa_flags():
    raw = raw_study("overdue_scan.json", "NCT05438901")  # isFdaRegulatedDrug=false, isFdaRegulatedDevice=false
    rec = R.normalize_study(raw)
    assert rec["is_fda_regulated_drug"] is False
    assert rec["is_fda_regulated_device"] is False
    raw2 = raw_study("overdue_scan.json", "NCT02048007")  # drug=true
    rec2 = R.normalize_study(raw2)
    assert rec2["is_fda_regulated_drug"] is True
    assert rec2["is_fda_regulated_device"] is False
    raw3 = raw_study("overdue_scan.json", "NCT02361008")  # oversightModule empty
    rec3 = R.normalize_study(raw3)
    assert rec3["is_fda_regulated_drug"] is None
    assert rec3["is_fda_regulated_device"] is None


def test_overdue_excludes_withdrawn_by_default(client_factory):
    scan = copy.deepcopy(fixture("overdue_scan.json"))
    # NCT02361008 (first study, unknown applicability, overdue) -> WITHDRAWN
    scan["studies"][0]["protocolSection"]["statusModule"]["overallStatus"] = "WITHDRAWN"
    rec = Recorder(overrides=[(lambda p: "RANGE[MIN,2025-12-23]" in (p.get("filter.advanced") or ""), httpx.Response(200, json=scan))])
    api = client_factory(rec)

    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 40}).json()
    call = rec.calls[0]
    assert "WITHDRAWN" not in call["filter.overallStatus"]
    assert call["filter.overallStatus"] == "COMPLETED,TERMINATED"
    assert "NCT02361008" not in {r["nct_id"] for r in body["overdue_results"]}
    assert body["summary"]["no_results_past_one_year_deadline_matched"] == 18
    # default FDAAA filter is sent to the upstream query
    adv = call["filter.advanced"]
    assert "(AREA[IsFDARegulatedDrug]true OR AREA[IsFDARegulatedDevice]true)" in adv
    assert "NOT AREA[Phase](PHASE1 OR EARLY_PHASE1)" in adv
    assert "AREA[PrimaryCompletionDate]RANGE[2008-01-18,MAX]" in adv

    # explicit status=WITHDRAWN: still excluded by the FDAAA applicability filter unless opted out
    body_w = api.get("/v1/overdue-results", params={"as_of": AS_OF, "status": "WITHDRAWN", "limit": 40}).json()
    assert "NCT02361008" not in {r["nct_id"] for r in body_w["overdue_results"]}
    body_off = api.get(
        "/v1/overdue-results",
        params={"as_of": AS_OF, "status": "COMPLETED,TERMINATED,WITHDRAWN", "fdaaa_applicable_only": "false", "limit": 40},
    ).json()
    recs_off = {r["nct_id"]: r for r in body_off["overdue_results"]}
    assert body_off["summary"]["no_results_past_one_year_deadline_matched"] == 40
    assert recs_off["NCT02361008"]["fdaaa_applicability"] == "not_applicable"
    assert "WITHDRAWN" in recs_off["NCT02361008"]["fdaaa_applicability_reasons"][0]


def test_openapi_response_examples(api):
    spec = api.get("/openapi.json").json()
    for path, methods in spec["paths"].items():
        for method, info in methods.items():
            if method not in ("get", "post"):
                continue
            content = info["responses"]["200"]["content"]["application/json"]
            assert "example" in content, (path, method)
            assert isinstance(content["example"], dict)
    health = spec["paths"]["/health"]["get"]["responses"]["200"]["content"]["application/json"]["example"]
    assert health == {
        "status": "ok",
        "service": "clinical-trials-compliance-radar",
        "version": "1.0.0",
        "sources": ["clinicaltrials.gov/api/v2/studies"],
    }
    ex = spec["paths"]["/v1/overdue-results"]["get"]["responses"]["200"]["content"]["application/json"]["example"]
    assert ex["overdue_results"][0]["nct_id"]
    assert ex["overdue_results"][0]["fdaaa_applicability"] == "applicable"
    sp = spec["paths"]["/v1/sponsor-risk"]["get"]["responses"]["200"]["content"]["application/json"]["example"]
    assert sp["summary"]["count_semantics"]
    assert "sponsor_not_found" in sp["summary"]


def test_annotate_timing_overdue_day_precision():
    rec = R.annotate_timing(_base_rec(), TODAY)
    assert rec["primary_completion_date_precision"] == "day"
    assert rec["days_to_primary_completion"] == (date(2024, 6, 15) - TODAY).days
    assert rec["results_due_date"] == "2025-06-15"
    assert rec["effective_results_due_date"] == "2025-06-15"
    assert rec["days_until_results_due"] == (date(2025, 6, 15) - TODAY).days
    assert rec["overdue_days"] == (TODAY - date(2025, 6, 15)).days
    assert rec["results_status"] == "not_submitted"
    assert rec["certification_extension"]["active"] is False


def test_annotate_timing_month_precision_uses_end_of_month():
    rec = R.annotate_timing(_base_rec(primary_completion_date="2025-12"), TODAY)
    assert rec["primary_completion_date_precision"] == "month"
    assert rec["primary_completion_date_end"] == "2025-12-31"
    assert rec["results_due_date"] == "2026-12-31"
    assert rec["days_until_results_due"] == 8
    assert rec["overdue_days"] == 0


def test_annotate_timing_deadline_day_is_not_overdue():
    rec = R.annotate_timing(_base_rec(primary_completion_date="2025-12-23"), TODAY)
    assert rec["results_due_date"] == "2026-12-23"
    assert rec["days_until_results_due"] == 0
    assert rec["overdue_days"] == 0


def test_annotate_timing_certification_extends_deadline():
    rec = R.annotate_timing(
        _base_rec(primary_completion_date="2025-03-01", disp_first_submit_date="2025-06-01"), TODAY
    )
    # standard deadline 2026-03-01; certification deadline 2027-06-01 -> later wins
    assert rec["results_due_date"] == "2026-03-01"
    assert rec["certification_extension"]["extended_due_date"] == "2027-06-01"
    assert rec["certification_extension"]["active"] is True
    assert rec["effective_results_due_date"] == "2027-06-01"
    assert rec["days_until_results_due"] == (date(2027, 6, 1) - TODAY).days
    assert rec["overdue_days"] == 0
    assert rec["results_status"] == "certification_or_extension"


def test_annotate_timing_certification_earlier_than_standard_keeps_standard():
    rec = R.annotate_timing(
        _base_rec(primary_completion_date="2024-06-15", disp_first_submit_date="2022-01-01"), TODAY
    )
    # extended deadline 2024-01-01 is earlier than the standard 2025-06-15 deadline
    assert rec["certification_extension"]["extended_due_date"] == "2024-01-01"
    assert rec["effective_results_due_date"] == "2025-06-15"
    assert rec["overdue_days"] == (TODAY - date(2025, 6, 15)).days
    assert rec["results_status"] == "certification_or_extension"


def test_annotate_timing_certification_submitted_date_used_when_posted_missing():
    rec = R.annotate_timing(_base_rec(primary_completion_date="2025-03-01", disp_first_post_date="2025-06-01"), TODAY)
    assert rec["certification_extension"]["extended_due_date"] == "2027-06-01"
    assert rec["results_status"] == "certification_or_extension"


def test_annotate_timing_waived_and_posted_and_missing_pcd():
    waived = R.annotate_timing(_base_rec(results_waived=True), TODAY)
    assert waived["results_status"] == "waived"
    posted = R.annotate_timing(_base_rec(has_results=True), TODAY)
    assert posted["results_status"] == "posted"
    nopcd = R.annotate_timing(_base_rec(primary_completion_date=None), TODAY)
    assert nopcd["days_to_primary_completion"] is None
    assert nopcd["days_until_results_due"] is None
    assert nopcd["overdue_days"] is None
    assert nopcd["results_status"] == "unknown_no_primary_completion_date"


# --------------------------------------------------------------------------- #
# unit tests — per-study delay_risk_score
# --------------------------------------------------------------------------- #
def test_band_boundaries():
    assert R.band_for(100) == "critical"
    assert R.band_for(85) == "critical"
    assert R.band_for(84) == "high"
    assert R.band_for(60) == "high"
    assert R.band_for(59) == "medium"
    assert R.band_for(40) == "medium"
    assert R.band_for(39) == "low"
    assert R.band_for(20) == "low"
    assert R.band_for(19) == "informational"
    assert R.band_for(0) == "informational"


@pytest.mark.parametrize(
    "days,points",
    [
        (-1, 30),
        (-90, 30),
        (-91, 40),
        (-180, 40),
        (-181, 50),
        (-365, 50),
        (-366, 60),
        (-730, 60),
        (-731, 70),
        (-5000, 70),
        (0, 35),
        (7, 35),
        (8, 28),
        (14, 28),
        (15, 20),
        (30, 20),
        (31, 10),
        (60, 10),
        (61, 5),
        (90, 5),
        (91, 0),
        (400, 0),
    ],
)
def test_deadline_points_table(days, points):
    assert R.deadline_points(days)[0] == points


def test_deadline_points_none():
    assert R.deadline_points(None)[0] == 0
    assert "cannot be computed" in R.deadline_points(None)[1]


@pytest.mark.parametrize(
    "phases,points",
    [
        (["PHASE3"], 15),
        (["PHASE4"], 12),
        (["PHASE2"], 8),
        (["PHASE1"], 4),
        (["EARLY_PHASE1"], 4),
        (["NA"], 2),
        (["PHASE1", "PHASE2"], 8),  # best phase wins
        ([], 0),
        (None, 0),
        (["BOGUS"], 0),
    ],
)
def test_phase_boost(phases, points):
    assert R.phase_boost(phases)[0] == points


@pytest.mark.parametrize(
    "cls,points",
    [("INDUSTRY", 8), ("industry", 8), ("NIH", 3), ("FED", 3), ("OTHER_GOV", 3), ("OTHER", 0), ("UNKNOWN", 0), (None, 0)],
)
def test_sponsor_class_boost(cls, points):
    assert R.sponsor_class_boost(cls)[0] == points


@pytest.mark.parametrize(
    "count,points",
    [(None, 0), (0, 0), (1, 2), (99, 2), (100, 5), (499, 5), (500, 8), (100000, 8)],
)
def test_enrollment_boost(count, points):
    assert R.enrollment_boost(count)[0] == points


def test_score_delay_risk_components_and_cap():
    rec = _base_rec(
        primary_completion_date="2024-01-01",
        enrollment_count=600,
        phases=["PHASE3"],
        lead_sponsor_class="INDUSTRY",
        fdaaa801_violation=True,
    )
    R.annotate_timing(rec, TODAY)
    risk = R.score_delay_risk(rec)
    # overdue ~ 600+ days -> 60 pts; +15 phase +20 violation +8 industry +8 enrollment = 111 -> capped 100
    comp = risk["components"]
    assert comp["deadline_points"]["points"] == 60
    assert comp["phase_boost"]["points"] == 15
    assert comp["violation_boost"]["points"] == 20
    assert comp["sponsor_class_boost"]["points"] == 8
    assert comp["enrollment_boost"]["points"] == 8
    assert comp["raw_total"] == 111
    assert comp["capped"] is True
    assert rec["delay_risk_score"] == 100
    assert rec["delay_risk_band"] == "critical"
    assert any("overdue" in r for r in risk["reasons"])


def test_score_delay_risk_due_soon_and_informational():
    due_soon = _base_rec(primary_completion_date="2025-12-20", enrollment_count=50, phases=["PHASE3"])
    R.annotate_timing(due_soon, TODAY)  # deadline 2026-12-20 -> 3 days overdue
    R.score_delay_risk(due_soon)
    # 30 (overdue 1-90) + 15 (phase3) + 8 (industry) + 2 (enrollment <100) = 55
    assert due_soon["delay_risk_score"] == 55
    assert due_soon["delay_risk_band"] == "medium"

    far = _base_rec(primary_completion_date="2026-11-01", enrollment_count=0, phases=["NA"], lead_sponsor_class="OTHER")
    R.annotate_timing(far, TODAY)  # deadline 2027-11-01 -> 313 days out -> 0 pts
    R.score_delay_risk(far)
    assert far["delay_risk_score"] == 2  # NA phase only
    assert far["delay_risk_band"] == "informational"


def test_score_delay_risk_due_soon_window():
    rec = _base_rec(primary_completion_date="2025-12-28", enrollment_count=0, phases=["NA"], lead_sponsor_class="OTHER")
    R.annotate_timing(rec, TODAY)  # deadline 2026-12-28 -> 5 days
    R.score_delay_risk(rec)
    # 35 (due 0-7) + 2 (NA) = 37 -> low
    assert rec["delay_risk_score"] == 37
    assert rec["delay_risk_band"] == "low"


# --------------------------------------------------------------------------- #
# unit tests — sponsor compliance_risk_score
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "days,points",
    [(0, 0), (1, 3), (89, 3), (90, 6), (179, 6), (180, 10), (364, 10), (365, 15), (729, 15), (730, 20), (5000, 20)],
)
def test_sponsor_severity_points(days, points):
    assert R.sponsor_severity_points(days) == points


def test_score_sponsor_components():
    risk = R.score_sponsor(
        closed_total=100, missing_total=24, overdue_candidates=12, max_overdue_days=400, violation_scanned=1
    )
    c = risk["components"]
    assert c["no_results_past_one_year_deadline_exposure"]["points"] == round(55 * 12 / 100)  # 7
    assert c["missing_results_ratio"]["points"] == round(25 * 24 / 100)  # 6
    assert c["no_results_past_one_year_deadline_severity"]["points"] == 15  # 400 days -> 365-729 band
    assert c["violation_signal"]["points"] == 5
    assert c["raw_total"] == 7 + 6 + 15 + 5
    assert risk["compliance_risk_score"] == 33
    assert risk["risk_band"] == "low"
    assert risk["risk_band"] == R.band_for(risk["compliance_risk_score"])


def test_score_sponsor_zero_closed():
    risk = R.score_sponsor(closed_total=0, missing_total=0, overdue_candidates=0, max_overdue_days=0, violation_scanned=0)
    assert risk["compliance_risk_score"] == 0
    assert risk["risk_band"] == "informational"
    assert risk["components"]["no_results_past_one_year_deadline_exposure"]["points"] == 0
    assert risk["reasons"] == ["no closed interventional studies matched the sponsor query"]


def test_score_sponsor_caps_at_100_and_violation_tiers():
    risk = R.score_sponsor(
        closed_total=10, missing_total=10, overdue_candidates=10, max_overdue_days=1000, violation_scanned=3
    )
    assert risk["components"]["violation_signal"]["points"] == 10
    assert risk["components"]["raw_total"] == 55 + 25 + 20 + 10
    assert risk["compliance_risk_score"] == 100
    assert risk["components"]["capped"] is True
    assert risk["risk_band"] == "critical"


def test_build_sponsor_action_bands():
    for band, (code, priority) in R.ACTION_BY_BAND.items():
        action = R.build_sponsor_action(band, 50)
        assert action["code"] == code
        assert action["priority"] == priority
        assert action["steps"]


# --------------------------------------------------------------------------- #
# API tests — health, root, OpenAPI
# --------------------------------------------------------------------------- #
def test_health(api):
    r = api.get("/health")
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "service": "clinical-trials-compliance-radar",
        "version": "1.0.0",
        "sources": ["clinicaltrials.gov/api/v2/studies"],
    }


def test_service_index(api):
    r = api.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["service"] == API_NAME
    assert body["endpoints"] == [
        "GET /health",
        "GET /v1/overdue-results",
        "GET /v1/sponsor-risk",
        "GET /v1/upcoming-completions",
    ]
    assert body["scoring"]["version"] == "1.0"
    assert "per_study_delay_risk_score" in body["scoring"]
    assert "sponsor_compliance_risk_score" in body["scoring"]
    assert body["default_closed_statuses"] == list(R.CLOSED_STATUSES)


def test_openapi_operation_ids(api):
    spec = api.get("/openapi.json").json()
    ops = {}
    for path, methods in spec["paths"].items():
        for method, info in methods.items():
            ops[info.get("operationId")] = (method, path)
    assert ops["health_check"] == ("get", "/health")
    assert ops["service_index"] == ("get", "/")
    assert ops["overdue_results_radar"] == ("get", "/v1/overdue-results")
    assert ops["sponsor_compliance_risk"] == ("get", "/v1/sponsor-risk")
    assert ops["upcoming_completion_radar"] == ("get", "/v1/upcoming-completions")
    assert spec.get("openapi", "").startswith("3.1")


def test_static_openapi_doc_matches_app():
    static = FIX.parent.parent / "docs" / "openapi.json"
    if not static.exists():
        pytest.skip("docs/openapi.json not generated yet (run scripts/build_docs.py)")
    spec = json.loads(static.read_text(encoding="utf-8"))
    ids = {info.get("operationId") for methods in spec["paths"].values() for info in methods.values()}
    assert {
        "health_check",
        "service_index",
        "overdue_results_radar",
        "sponsor_compliance_risk",
        "upcoming_completion_radar",
    } <= ids


# --------------------------------------------------------------------------- #
# API tests — /v1/overdue-results (mocked)
# --------------------------------------------------------------------------- #
def test_overdue_envelope_and_summary(api):
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["api_version"] == "1.0.0"
    assert body["service"] == "clinical-trials-compliance-radar"
    assert body["endpoint"] == "overdue_results_radar"
    assert len(body["request_id"]) == 12
    assert body["generated_at"].endswith("Z")
    assert body["as_of"] == AS_OF

    s = body["summary"]
    assert s["studies_scanned"] == 40
    # 21 studies are not FDAAA-applicable (isFdaRegulatedDrug=false AND isFdaRegulatedDevice=false) -> excluded
    assert s["missing_results_studies_in_scan"] == 19
    assert s["no_results_past_one_year_deadline_matched"] == 19
    assert s["records_returned"] == 5
    assert s["upstream_no_results_past_one_year_deadline_candidates"] == 209326
    assert s["truncated"] is True
    assert s["highest_delay_risk_score"] == 93
    assert s["delay_risk_band_counts"] == {"critical": 5, "high": 14, "medium": 0, "low": 0, "informational": 0}
    assert s["critical_count"] == 5
    assert s["high_or_above_count"] == 19
    assert s["max_overdue_days"] == 5836
    assert s["median_overdue_days"] == 4010
    assert s["mean_overdue_days"] == 3980.6
    assert s["violation_flagged_studies"] == 0
    assert s["certification_or_extension_studies"] == 0
    assert s["waived_results_excluded"] == 0
    assert s["excluded_not_fdaaa_applicable"] == 21
    assert s["fdaaa_applicability_counts"] == {"applicable": 1, "unknown": 18, "not_applicable": 21}
    assert "not legal violation" in s["count_semantics"]
    assert s["status_counts"] == {"COMPLETED": 19}
    assert s["phase_counts"]["NA"] == 15
    assert s["top_sponsors"][0]["sponsor_name"] == "Simon Kariuki"
    assert s["top_sponsors"][0]["overdue_studies"] == 1

    assert body["query"]["sponsor"] is None
    # WITHDRAWN is no longer part of the default closed status filter
    assert body["query"]["statuses"] == ["COMPLETED", "TERMINATED"]
    assert body["query"]["fdaaa_applicable_only"] is True
    assert body["query"]["limit"] == 5
    assert body["query"]["scan_sort"] == "enrollment"
    assert body["evidence"]["api_requests"] == 1
    assert body["evidence"]["pages_fetched"] == 1
    assert body["evidence"]["truncated"] is True
    assert body["evidence"]["scan_sorted_by"] == "EnrollmentCount:desc"
    assert body["evidence"]["upstream_total_count"] == 209326
    assert "not_submitted" in body["disclaimer"] or "Not legal advice" in body["disclaimer"]


def test_overdue_top_record_scoring_and_timing(api):
    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 5}).json()
    top = body["overdue_results"][0]
    assert top["nct_id"] == "NCT02987270"
    assert top["overdue_days"] == 3766
    assert top["days_until_results_due"] == -3766
    assert top["primary_completion_date"] == "2015-08"
    assert top["primary_completion_date_precision"] == "month"
    assert top["results_due_date"] == "2016-08-31"
    assert top["effective_results_due_date"] == "2016-08-31"
    assert top["days_to_primary_completion"] == (date(2015, 8, 31) - TODAY).days
    assert top["results_status"] == "not_submitted"
    assert top["has_results"] is False
    assert top["is_fda_regulated_drug"] is None and top["is_fda_regulated_device"] is None
    assert top["fdaaa_applicability"] == "unknown"
    assert top["fdaaa_applicability_reasons"]
    assert top["delay_risk_score"] == 93
    assert top["delay_risk_band"] == "critical"
    c = top["delay_risk"]["components"]
    assert c["deadline_points"]["points"] == 70
    assert c["phase_boost"]["points"] == 15
    assert c["violation_boost"]["points"] == 0
    assert c["sponsor_class_boost"]["points"] == 0
    assert c["enrollment_boost"]["points"] == 8
    assert c["raw_total"] == 93
    assert c["capped"] is False
    assert top["recommended_action"]["code"] == "ESCALATE"
    assert top["nct_url"] == "https://clinicaltrials.gov/study/NCT02987270"
    assert set(top["lead_sponsor"]) == {"name", "class"}
    assert set(top["enrollment"]) == {"count", "type"}


def test_overdue_sorted_by_delay_risk_desc(api):
    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 40}).json()
    recs = body["overdue_results"]
    assert len(recs) == 19
    keys = [(r["delay_risk_score"], r["overdue_days"]) for r in recs]
    assert keys == sorted(keys, key=lambda k: (-k[0], -k[1]))
    assert recs[0]["delay_risk_score"] == 93
    assert recs[1]["nct_id"] == "NCT01014845"


def test_overdue_limit_and_default_limit(api):
    assert len(api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 3}).json()["overdue_results"]) == 3
    # default limit 25, but only 19 FDAAA-applicable overdue studies remain in the fixture
    assert len(api.get("/v1/overdue-results", params={"as_of": AS_OF}).json()["overdue_results"]) == 19


def test_overdue_query_parameters_are_forwarded(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    body = api.get(
        "/v1/overdue-results",
        params={
            "as_of": AS_OF,
            "sponsor": "Pfizer",
            "condition": "glioblastoma",
            "phase": "phase3,phase4",
            "sponsor_class": "INDUSTRY",
            "status": "COMPLETED,WITHDRAWN",
            "min_overdue_days": 30,
            "max_overdue_days": 400,
            "limit": 10,
            "max_studies_scan": 50,
            "scan_sort": "recent",
        },
    )
    assert body.status_code == 200
    assert len(rec.calls) == 1
    call = rec.calls[0]
    adv = call["filter.advanced"]
    assert adv.startswith("AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false")
    assert "AREA[Phase](PHASE3 OR PHASE4)" in adv
    assert "AREA[LeadSponsorClass]INDUSTRY" in adv
    # min_overdue_days=30 -> cutoff 2025-11-23; max_overdue_days=400 -> lower bound 2024-11-18
    assert "AREA[PrimaryCompletionDate]RANGE[2024-11-18,2025-11-23]" in adv
    assert call["filter.overallStatus"] == "COMPLETED,WITHDRAWN"
    assert call["query.lead"] == "Pfizer"
    assert call["query.cond"] == "glioblastoma"
    assert call["sort"] == "PrimaryCompletionDate:desc"
    assert call["pageSize"] == "50"
    assert call["countTotal"] == "true"
    assert call["fields"] == ",".join(R.STUDY_FIELDS)
    q = body.json()["query"]
    assert q["scan_sort"] == "recent"
    assert q["min_overdue_days"] == 30
    assert q["max_overdue_days"] == 400
    assert q["phases"] == ["PHASE3", "PHASE4"]
    assert q["sponsor_classes"] == ["INDUSTRY"]


def test_overdue_scan_sort_oldest(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    api.get("/v1/overdue-results", params={"as_of": AS_OF, "scan_sort": "oldest", "max_studies_scan": 30})
    assert rec.calls[0]["sort"] == "PrimaryCompletionDate:asc"


def test_overdue_invalid_scan_sort_is_422(api):
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF, "scan_sort": "newest"})
    assert r.status_code == 422
    assert "scan_sort" in r.json()["detail"]


@pytest.mark.parametrize("scan_sort", ["enrollment", "recent", "oldest"])
def test_overdue_scan_sort_options(api, scan_sort):
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF, "scan_sort": scan_sort, "limit": 2})
    assert r.status_code == 200
    assert r.json()["query"]["scan_sort"] == scan_sort


def test_overdue_scan_choice_changes_cutoff_and_range(api):
    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "min_overdue_days": 365}).json()
    assert body["evidence"]["upstream_pcd_range"] == ["MIN", "2024-12-23"]
    assert body["summary"]["no_results_past_one_year_deadline_matched"] == 0  # mock route returns EMPTY for this range
    body2 = api.get("/v1/overdue-results", params={"as_of": AS_OF, "max_overdue_days": 365}).json()
    assert body2["evidence"]["upstream_pcd_range"] == ["2024-12-23", "2025-12-23"]


def test_overdue_max_less_than_min_is_422(api):
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF, "min_overdue_days": 100, "max_overdue_days": 10})
    assert r.status_code == 422
    assert "max_overdue_days" in r.json()["detail"]


@pytest.mark.parametrize(
    "params",
    [
        {"phase": "PHASE9"},
        {"status": "COMMENT"},
        {"sponsor_class": "PHARMA"},
        {"sponsor_scope": "everything"},
        {"limit": 0},
        {"limit": 101},
        {"max_studies_scan": 0},
        {"max_studies_scan": 1001},
        {"min_overdue_days": -1},
        {"max_overdue_days": 0},
    ],
)
def test_overdue_query_validation_422(api, params):
    r = api.get("/v1/overdue-results", params={**params, "as_of": AS_OF})
    assert r.status_code == 422


def test_overdue_violation_only(api):
    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "violation_only": "true"}).json()
    recs = body["overdue_results"]
    ncts = {r["nct_id"] for r in recs}
    # 4 of the 11 violation-annotated studies have hasResults=false and are past the results deadline
    assert ncts == {"NCT04857359", "NCT05116813", "NCT02045901", "NCT02326454"}
    assert body["summary"]["violation_flagged_studies"] == 4
    for r in recs:
        assert r["fdaaa801_violation"] is True
        assert r["delay_risk"]["components"]["violation_boost"]["points"] == 20
        assert "VIOLATION_IDENTIFIED" in [e["type"] for e in r["violation_events"]]
    top = recs[0]
    assert top["nct_id"] == "NCT02045901"
    assert top["violation_events"][0]["issued_date"] == "2026-10-19"
    # overdue ~3190 days (70) + PHASE4 (12) + violation (20) + INDUSTRY (8) + enrollment 131 (5) = 115 -> 100
    assert top["delay_risk_score"] == 100
    assert top["delay_risk_band"] == "critical"


def test_overdue_include_waived(client_factory):
    base = fixture("overdue_scan.json")
    waived = copy.deepcopy(base)
    waived["studies"][0]["protocolSection"]["statusModule"]["resultsWaived"] = True
    waived["studies"][0]["protocolSection"]["statusModule"]["overallStatus"] = "COMPLETED"

    rec = Recorder(overrides=[(lambda p: "RANGE[MIN,2025-12-23]" in (p.get("filter.advanced") or ""), httpx.Response(200, json=waived))])
    api = client_factory(rec)

    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 40}).json()
    assert body["summary"]["waived_results_excluded"] == 1
    assert body["summary"]["no_results_past_one_year_deadline_matched"] == 18
    assert all(not r["results_waived"] for r in body["overdue_results"])

    body2 = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 40, "include_waived": "true"}).json()
    assert body2["summary"]["no_results_past_one_year_deadline_matched"] == 19
    waived_recs = [r for r in body2["overdue_results"] if r["results_waived"]]
    assert len(waived_recs) == 1
    assert waived_recs[0]["results_status"] == "waived"


def test_overdue_certification_extension_defers_overdue(client_factory):
    base = fixture("overdue_scan.json")
    ext = copy.deepcopy(base)
    # move the PCD to within a year and add a fresh certification -> not overdue at all
    st = ext["studies"][0]["protocolSection"]["statusModule"]
    st["primaryCompletionDateStruct"] = {"date": "2025-12-01", "type": "ACTUAL"}
    st["dispFirstSubmitDate"] = "2025-12-10"
    rec = Recorder(overrides=[(lambda p: "RANGE[MIN,2025-12-23]" in (p.get("filter.advanced") or ""), httpx.Response(200, json=ext))])
    api = client_factory(rec)
    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 40}).json()
    # the modified study has an extended deadline 2027-12-10 -> not overdue -> excluded (18 of 19 remain)
    assert body["summary"]["no_results_past_one_year_deadline_matched"] == 18
    modified_nct = ext["studies"][0]["protocolSection"]["identificationModule"]["nctId"]
    assert modified_nct not in {r["nct_id"] for r in body["overdue_results"]}


def test_overdue_pagination_and_truncation(client_factory):
    base = fixture("overdue_scan.json")
    page1_studies = base["studies"][:20]
    page2_studies = base["studies"][20:30]

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        if p.get("pageToken") == "TOKEN2":
            return httpx.Response(200, json={"studies": page2_studies, "totalCount": 120})
        return httpx.Response(200, json={"studies": page1_studies, "nextPageToken": "TOKEN2", "totalCount": 120})

    rec = Recorder()
    api = client_factory(lambda req: (rec(req), handler(req))[1])
    body = api.get("/v1/overdue-results", params={"as_of": AS_OF, "max_studies_scan": 30, "limit": 40}).json()
    assert body["evidence"]["pages_fetched"] == 2
    assert body["summary"]["studies_scanned"] == 30
    assert body["evidence"]["truncated"] is True
    assert body["evidence"]["upstream_total_count"] == 120
    assert [c.get("pageSize") for c in rec.calls] == ["30", "10"]
    assert rec.calls[1].get("pageToken") == "TOKEN2"


def test_overdue_empty_result(client_factory):
    api = client_factory(Recorder(overrides=[(lambda p: True, httpx.Response(200, json=EMPTY))]))
    body = api.get("/v1/overdue-results", params={"as_of": AS_OF}).json()
    assert body["overdue_results"] == []
    assert body["summary"]["no_results_past_one_year_deadline_matched"] == 0
    assert body["summary"]["highest_delay_risk_score"] == 0
    assert body["evidence"]["truncated"] is False


def test_overdue_upstream_500_returns_503(client_factory):
    api = client_factory(lambda req: httpx.Response(500, text="boom"))
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF})
    assert r.status_code == 503
    assert "ClinicalTrials.gov API" in r.json()["detail"]


def test_overdue_upstream_400_returns_422(client_factory):
    api = client_factory(lambda req: httpx.Response(400, text="Error parsing query in advanced filter: Unknown area name"))
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF})
    assert r.status_code == 422
    assert "rejected the query" in r.json()["detail"]


def test_overdue_upstream_429_retry_then_success(client_factory):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, text="rate limited")
        return httpx.Response(200, json=fixture("overdue_scan.json"))

    api = client_factory(handler)
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF, "limit": 2})
    assert r.status_code == 200
    assert calls["n"] == 2


def test_overdue_upstream_invalid_json_returns_503(client_factory):
    api = client_factory(lambda req: httpx.Response(200, content=b"<html>nope</html>"))
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF})
    assert r.status_code == 503


def test_overdue_upstream_unexpected_shape_returns_503(client_factory):
    api = client_factory(lambda req: httpx.Response(200, json={"ok": True}))
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF})
    assert r.status_code == 503


def test_proxy_secret_guard(client_factory, monkeypatch):
    monkeypatch.setenv("RAPIDAPI_PROXY_SECRET", "s3cret")
    api = client_factory(Recorder())
    assert api.get("/health").status_code == 200
    assert api.get("/").status_code == 200
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF})
    assert r.status_code == 401
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF}, headers={"X-RapidAPI-Proxy-Secret": "wrong"})
    assert r.status_code == 401
    r = api.get("/v1/overdue-results", params={"as_of": AS_OF}, headers={"X-RapidAPI-Proxy-Secret": "s3cret"})
    assert r.status_code == 200
    r = api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "as_of": AS_OF})
    assert r.status_code == 401
    r = api.get("/v1/upcoming-completions", params={"as_of": AS_OF})
    assert r.status_code == 401


# --------------------------------------------------------------------------- #
# API tests — /v1/sponsor-risk (mocked)
# --------------------------------------------------------------------------- #
def test_sponsor_risk_summary_and_score(api):
    r = api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "as_of": AS_OF, "limit": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["endpoint"] == "sponsor_compliance_risk"
    assert body["sponsor"] == {
        "query": "Pfizer",
        "resolved_name": "Pfizer",
        "class": "INDUSTRY",
        "matched_names": ["Pfizer", "Seagen, a wholly owned subsidiary of Pfizer"],
        "sponsor_not_found": False,
    }

    s = body["summary"]
    assert s["compliance_risk_score"] == 31
    assert s["risk_band"] == "low"
    assert s["sponsor_not_found"] is False
    assert s["action_required"]["code"] == "MONITOR"
    assert s["fdaaa_applicable_only"] is True
    assert s["closed_studies_total"] == 3050
    assert s["results_posted_count"] == 1846
    assert s["missing_results_total"] == 1204
    assert s["no_results_past_one_year_deadline_total"] == 1148
    assert s["not_yet_due_total"] == 56
    assert s["results_posting_rate"] == 0.6052
    assert s["no_results_past_one_year_deadline_rate"] == 0.3764
    assert s["scanned_studies"] == 40
    # fixture has 30 studies that fail the FDAAA applicability filter (both flags false or Phase 1)
    assert s["fdaaa_applicable_studies_scanned"] == 10
    assert s["not_fdaaa_applicable_scanned"] == 30
    assert s["unknown_fdaaa_applicability_scanned"] == 0
    assert s["no_results_past_one_year_deadline_studies_scanned"] == 0
    assert s["no_results_past_one_year_deadline_studies_returned"] == 0
    assert s["max_days_past_results_deadline_scanned"] == 0
    assert s["delay_risk_band_counts"] == {"critical": 0, "high": 0, "medium": 0, "low": 0, "informational": 0}
    assert s["highest_delay_risk_score"] == 0
    assert "not legal violation" in s["count_semantics"]

    risk = body["risk"]
    assert risk["compliance_risk_score"] == 31
    assert risk["risk_band"] == "low"
    c = risk["components"]
    assert c["no_results_past_one_year_deadline_exposure"]["points"] == 21
    assert c["no_results_past_one_year_deadline_exposure"]["ratio"] == 0.3764
    assert c["no_results_past_one_year_deadline_exposure"]["no_results_past_one_year_deadline_count"] == 1148
    assert c["missing_results_ratio"]["points"] == 10
    assert c["no_results_past_one_year_deadline_severity"]["points"] == 0
    assert c["no_results_past_one_year_deadline_severity"]["max_days_past_results_deadline_scanned"] == 0
    assert c["violation_signal"]["points"] == 0
    assert c["raw_total"] == 31
    assert c["capped"] is False
    assert len(risk["reasons"]) >= 2


def test_sponsor_risk_overdue_studies_and_unknown_excluded_from_score(client_factory):
    # Build a scan with:
    #  - NCT07431853: FDA-regulated PHASE2 drug study made overdue (applicable -> scored and returned)
    #  - NCT02361008: oversight flags missing (unknown applicability) made overdue -> labelled, returned,
    #    but kept out of the sponsor compliance score (reviewer note 2026-12-23)
    scan = copy.deepcopy(fixture("sponsor_missing_scan.json"))
    for st in scan["studies"]:
        nct = st["protocolSection"]["identificationModule"]["nctId"]
        if nct == "NCT07431853":
            st["protocolSection"]["statusModule"]["primaryCompletionDateStruct"] = {"date": "2020-01-01", "type": "ACTUAL"}
    unknown = copy.deepcopy(raw_study("overdue_scan.json", "NCT02361008"))
    unknown["protocolSection"]["statusModule"]["primaryCompletionDateStruct"] = {"date": "2014-12", "type": "ACTUAL"}
    scan["studies"].append(unknown)

    def override_pred(p):
        return "RANGE[MIN,2026-12-23]" in (p.get("filter.advanced") or "")

    rec = Recorder(overrides=[(override_pred, httpx.Response(200, json=scan))])
    api = client_factory(rec)
    body = api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "as_of": AS_OF, "limit": 5}).json()
    s = body["summary"]
    assert s["unknown_fdaaa_applicability_scanned"] == 1
    assert s["fdaaa_applicable_studies_scanned"] == 10
    # overdue list keeps the labelled unknown-applicability study (2), but the score counts only 1 applicable
    assert s["no_results_past_one_year_deadline_studies_scanned"] == 2
    assert s["max_days_past_results_deadline_scanned"] > 365  # only the applicable study counts
    recs = body["overdue_studies"]
    assert [r["nct_id"] for r in recs] == ["NCT07431853", "NCT02361008"]
    assert recs[0]["fdaaa_applicability"] == "applicable"
    assert recs[0]["is_fda_regulated_drug"] is True
    assert recs[0]["is_fda_regulated_device"] is False
    assert recs[1]["fdaaa_applicability"] == "unknown"
    assert recs[1]["fdaaa_applicability_reasons"]
    top = recs[0]
    assert top["overdue_days"] >= 1
    assert top["delay_risk_band"] in {"high", "critical"}
    assert top["lead_sponsor"] == {"name": "Pfizer", "class": "INDUSTRY"}
    # severity comes only from the applicable study, never the unknown one
    max_days = s["max_days_past_results_deadline_scanned"]
    assert max_days == top["overdue_days"]

    # opt out of the applicability filter: unknown/inapplicable studies still never enter the score
    body2 = api.get(
        "/v1/sponsor-risk",
        params={"sponsor": "Pfizer", "as_of": AS_OF, "limit": 3, "fdaaa_applicable_only": "false"},
    ).json()
    assert body2["summary"]["max_days_past_results_deadline_scanned"] == max_days

    # applicability filter also excludes inapplicable studies sent by the upstream (e.g. both flags false)
    assert body["query"]["fdaaa_applicable_only"] is True
    adv_missing = rec.calls[1]["filter.advanced"]
    assert "(AREA[IsFDARegulatedDrug]true OR AREA[IsFDARegulatedDevice]true)" in adv_missing
    assert "NOT AREA[Phase](PHASE1 OR EARLY_PHASE1)" in adv_missing
    assert "AREA[PrimaryCompletionDate]RANGE[2008-01-18,MAX]" in adv_missing
    assert rec.calls[1]["filter.overallStatus"] == "COMPLETED,TERMINATED"


def test_sponsor_risk_three_upstream_queries(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "as_of": AS_OF, "limit": 3})
    assert len(rec.calls) == 3
    # 1) closed total count (FDAAA-applicable studies only, WITHDRAWN excluded)
    c1 = rec.calls[0]
    assert c1["filter.advanced"].startswith("AREA[StudyType]INTERVENTIONAL")
    assert "(AREA[IsFDARegulatedDrug]true OR AREA[IsFDARegulatedDevice]true)" in c1["filter.advanced"]
    assert "NOT AREA[Phase](PHASE1 OR EARLY_PHASE1)" in c1["filter.advanced"]
    assert "AREA[PrimaryCompletionDate]RANGE[2008-01-18,MAX]" in c1["filter.advanced"]
    assert c1["pageSize"] == "1" and c1["fields"] == "NCTId" and c1["countTotal"] == "true"
    assert c1["query.lead"] == "Pfizer"
    assert c1["filter.overallStatus"] == "COMPLETED,TERMINATED"
    # 2) missing-results scan
    c2 = rec.calls[1]
    assert "AREA[HasResults]false" in c2["filter.advanced"]
    assert "AREA[PrimaryCompletionDate]RANGE[MIN,2026-12-23]" in c2["filter.advanced"]
    assert c2["sort"] == "PrimaryCompletionDate:desc"
    assert c2["fields"] == ",".join(R.STUDY_FIELDS)
    # 3) overdue candidates count
    c3 = rec.calls[2]
    assert "AREA[PrimaryCompletionDate]RANGE[MIN,2025-12-23]" in c3["filter.advanced"]
    assert c3["pageSize"] == "1" and c3["fields"] == "NCTId"


def test_sponsor_risk_scope_any_uses_query_spons(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "sponsor_scope": "any", "as_of": AS_OF, "max_studies_scan": 10})
    assert all(c.get("query.spons") == "Pfizer" for c in rec.calls)
    assert all("query.lead" not in c for c in rec.calls)


def test_sponsor_risk_phase_and_class_filters_forwarded(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    api.get(
        "/v1/sponsor-risk",
        params={"sponsor": "Pfizer", "phase": "PHASE3", "sponsor_class": "INDUSTRY", "as_of": AS_OF, "max_studies_scan": 10},
    )
    for c in rec.calls:
        assert "AREA[Phase]PHASE3" in c["filter.advanced"]
        assert "AREA[LeadSponsorClass]INDUSTRY" in c["filter.advanced"]


def test_sponsor_risk_requires_sponsor(api):
    r = api.get("/v1/sponsor-risk", params={"as_of": AS_OF})
    assert r.status_code == 422
    r = api.get("/v1/sponsor-risk", params={"sponsor": "x", "as_of": AS_OF})
    assert r.status_code == 422


def test_sponsor_risk_invalid_filters_422(api):
    r = api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "phase": "PHASE9", "as_of": AS_OF})
    assert r.status_code == 422
    r = api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "sponsor_scope": "all", "as_of": AS_OF})
    assert r.status_code == 422


def test_sponsor_risk_no_closed_studies(client_factory):
    api = client_factory(Recorder(overrides=[(lambda p: True, httpx.Response(200, json=EMPTY))]))
    body = api.get("/v1/sponsor-risk", params={"sponsor": "Nowhere Bio", "as_of": AS_OF}).json()
    assert body["summary"]["compliance_risk_score"] == 0
    assert body["summary"]["risk_band"] == "informational"
    assert body["summary"]["sponsor_not_found"] is True
    assert body["summary"]["action_required"]["code"] == "VERIFY_SPONSOR"
    assert "sponsor_not_found" in body["summary"]["action_required"]["summary"]
    assert body["summary"]["closed_studies_total"] == 0
    assert body["summary"]["results_posting_rate"] is None
    assert body["summary"]["no_results_past_one_year_deadline_rate"] is None
    assert body["overdue_studies"] == []
    assert body["sponsor"]["resolved_name"] == "Nowhere Bio"
    assert body["sponsor"]["class"] is None
    assert body["sponsor"]["sponsor_not_found"] is True


def test_sponsor_risk_as_of_shifts_cutoffs(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    api.get("/v1/sponsor-risk", params={"sponsor": "Pfizer", "as_of": "2026-06-30", "max_studies_scan": 10})
    advs = [c["filter.advanced"] for c in rec.calls]
    assert any("RANGE[MIN,2026-06-30]" in a for a in advs)
    assert any("RANGE[MIN,2025-06-30]" in a for a in advs)


def test_sponsor_risk_violation_signal_contributes(client_factory):
    # route every request to the violation fixture (11 studies, 4 missing results) -> violation_signal > 0
    rec = Recorder(overrides=[(lambda p: True, httpx.Response(200, json=fixture("violations.json")))]).__call__
    api = client_factory(rec)
    body = api.get("/v1/sponsor-risk", params={"sponsor": "Addex", "as_of": AS_OF}).json()
    # 4 violation-annotated studies enter the missing-results scan; 2 of them have known FDAAA applicability
    # (applicable) and 2 have missing oversight flags (unknown -> kept out of the sponsor score)
    assert body["summary"]["fdaaa_applicable_studies_scanned"] == 2
    assert body["summary"]["unknown_fdaaa_applicability_scanned"] == 2
    assert body["summary"]["violation_flagged_studies_scanned"] == 2
    assert body["risk"]["components"]["violation_signal"]["points"] == 5


# --------------------------------------------------------------------------- #
# API tests — /v1/upcoming-completions (mocked)
# --------------------------------------------------------------------------- #
def test_upcoming_envelope_and_summary(api):
    r = api.get("/v1/upcoming-completions", params={"as_of": AS_OF, "days_ahead": 90, "limit": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["endpoint"] == "upcoming_completion_radar"
    s = body["summary"]
    assert s["upcoming_completion_count"] == 40
    assert s["upcoming_completions_returned"] == 5
    assert s["upcoming_within_30_days"] == 40
    # results deadlines: 7 FDAAA-applicable studies remain after the applicability filter
    assert s["results_deadline_count"] == 7
    assert s["results_deadlines_returned"] == 5
    assert s["results_due_within_30_days"] == 7
    assert s["next_primary_completion_date"] == "2026-12-23"
    assert s["next_primary_completion_days"] == 0
    assert s["next_results_deadline"] == "2026-12-23"
    assert s["delay_risk_band_counts"] == {"critical": 0, "high": 2, "medium": 4, "low": 1, "informational": 0}
    assert s["critical_count"] == 0
    assert s["high_or_above_count"] == 2
    assert s["truncated"] is True
    assert body["evidence"]["window"] == {"from": "2026-12-23", "to": "2027-03-23", "days_ahead": 90}


def test_upcoming_completion_records(api):
    body = api.get("/v1/upcoming-completions", params={"as_of": AS_OF, "limit": 5}).json()
    recs = body["upcoming_completions"]
    assert len(recs) == 5
    assert recs[0]["nct_id"] == "NCT02838602"
    assert recs[0]["days_to_primary_completion"] == 0
    assert recs[0]["primary_completion_date"] == "2026-12-23"
    assert recs[0]["results_due_date"] == "2027-12-23"
    assert recs[0]["days_until_results_due"] == 365
    assert recs[0]["overdue_days"] == 0
    assert recs[0]["delay_risk_score"] == 7
    days = [r["days_to_primary_completion"] for r in recs]
    assert days == sorted(days)
    assert all(0 <= d <= 90 for d in days)


def test_upcoming_results_deadline_records(api):
    body = api.get("/v1/upcoming-completions", params={"as_of": AS_OF, "limit": 5}).json()
    recs = body["results_deadlines_due"]
    assert len(recs) == 5
    assert recs[0]["nct_id"] == "NCT03995108"
    assert recs[0]["days_until_results_due"] == 0
    assert recs[0]["effective_results_due_date"] == "2026-12-23"
    assert recs[0]["overdue_days"] == 0
    assert recs[0]["delay_risk_score"] == 60
    assert recs[0]["delay_risk_band"] == "high"
    assert recs[0]["fdaaa_applicability"] == "applicable"
    c = recs[0]["delay_risk"]["components"]
    assert c["deadline_points"]["points"] == 35  # due today (0 days)
    assert c["phase_boost"]["points"] == 15  # PHASE3
    assert c["sponsor_class_boost"]["points"] == 8  # INDUSTRY
    assert c["enrollment_boost"]["points"] == 2  # 31
    assert c["raw_total"] == 60
    assert all(0 <= r["days_until_results_due"] <= 90 for r in recs)
    assert all(r["overdue_days"] == 0 for r in recs)
    assert all(r["has_results"] is False for r in recs)


def test_upcoming_query_parameters_forwarded(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    body = api.get(
        "/v1/upcoming-completions",
        params={
            "as_of": AS_OF,
            "days_ahead": 30,
            "sponsor": "Pfizer",
            "condition": "cough",
            "phase": "PHASE3",
            "sponsor_class": "INDUSTRY",
            "limit": 4,
            "max_studies_scan": 60,
        },
    )
    assert body.status_code == 200
    assert len(rec.calls) == 2
    c1, c2 = rec.calls
    assert "AREA[PrimaryCompletionDate]RANGE[2026-12-23,2027-01-22]" in c1["filter.advanced"]
    assert "AREA[Phase]PHASE3" in c1["filter.advanced"]
    assert "AREA[LeadSponsorClass]INDUSTRY" in c1["filter.advanced"]
    assert c1["filter.overallStatus"] == "RECRUITING,ACTIVE_NOT_RECRUITING,ENROLLING_BY_INVITATION,NOT_YET_RECRUITING"
    assert c1["sort"] == "PrimaryCompletionDate:asc"
    assert c1["query.lead"] == "Pfizer" and c1["query.cond"] == "cough"
    assert c1["pageSize"] == "60"
    # results deadline scan: closed statuses, HasResults=false, pcd window shifted back 1 year
    assert "AREA[HasResults]false" in c2["filter.advanced"]
    assert "AREA[PrimaryCompletionDate]RANGE[2025-12-23,2026-01-22]" in c2["filter.advanced"]
    assert c2["filter.overallStatus"] == "COMPLETED,TERMINATED"
    assert body.json()["evidence"]["window"]["to"] == "2027-01-22"
    assert body.json()["query"]["days_ahead"] == 30


def test_upcoming_include_toggles(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    body = api.get(
        "/v1/upcoming-completions",
        params={"as_of": AS_OF, "include_completions": "false", "limit": 3},
    ).json()
    assert len(rec.calls) == 1
    assert body["upcoming_completions"] == []
    assert body["summary"]["upcoming_completion_count"] == 0
    assert len(body["results_deadlines_due"]) == 3

    rec2 = Recorder()
    api2 = client_factory(rec2)
    body2 = api2.get(
        "/v1/upcoming-completions",
        params={"as_of": AS_OF, "include_results_deadlines": "false", "limit": 3},
    ).json()
    assert len(rec2.calls) == 1
    assert body2["results_deadlines_due"] == []
    assert len(body2["upcoming_completions"]) == 3


def test_upcoming_no_lists_selected_makes_no_upstream_call(client_factory):
    rec = Recorder()
    api = client_factory(rec)
    r = api.get(
        "/v1/upcoming-completions",
        params={"as_of": AS_OF, "include_completions": "false", "include_results_deadlines": "false"},
    )
    assert r.status_code == 200
    assert rec.calls == []
    assert r.json()["evidence"]["api_requests"] == 0


@pytest.mark.parametrize("params", [{"days_ahead": 0}, {"days_ahead": 366}, {"limit": 0}, {"limit": 101}, {"max_studies_scan": 1001}])
def test_upcoming_query_validation(api, params):
    r = api.get("/v1/upcoming-completions", params={**params, "as_of": AS_OF})
    assert r.status_code == 422


def test_upcoming_invalid_status_or_phase_422(api):
    assert api.get("/v1/upcoming-completions", params={"as_of": AS_OF, "status": "NOPE"}).status_code == 422
    assert api.get("/v1/upcoming-completions", params={"as_of": AS_OF, "phase": "NOPE"}).status_code == 422


# --------------------------------------------------------------------------- #
# live smoke tests — real clinicaltrials.gov API v2 (network required)
# --------------------------------------------------------------------------- #
@pytest.fixture
def live_api():
    clear_cache()
    app.dependency_overrides.clear()
    with TestClient(app) as client:
        yield client
    clear_cache()


@pytest.mark.live
def test_live_health(live_api):
    r = live_api.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


@pytest.mark.live
def test_live_overdue_results_smoke(live_api):
    r = live_api.get(
        "/v1/overdue-results", params={"as_of": AS_OF, "limit": 5, "max_studies_scan": 100}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["evidence"]["api_requests"] >= 1
    assert body["summary"]["studies_scanned"] > 0
    assert len(body["overdue_results"]) > 0
    scores = [x["delay_risk_score"] for x in body["overdue_results"]]
    assert scores == sorted(scores, reverse=True)
    for rec in body["overdue_results"]:
        assert rec["nct_id"].startswith("NCT")
        assert 1 <= rec["overdue_days"] == -rec["days_until_results_due"]
        assert 0 <= rec["delay_risk_score"] <= 100
        assert rec["delay_risk_band"] == R.band_for(rec["delay_risk_score"])
        assert rec["has_results"] is False
        assert rec["primary_completion_date_precision"] in ("day", "month", "year", None)


@pytest.mark.live
def test_live_overdue_results_window_and_sort_parameters(live_api):
    r = live_api.get(
        "/v1/overdue-results",
        params={"as_of": AS_OF, "min_overdue_days": 365, "max_overdue_days": 730, "scan_sort": "recent", "limit": 5, "max_studies_scan": 100},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["evidence"]["scan_sorted_by"] == "PrimaryCompletionDate:desc"
    for rec in body["overdue_results"]:
        assert 365 <= rec["overdue_days"] <= 730


@pytest.mark.live
def test_live_overdue_results_violation_only(live_api):
    r = live_api.get(
        "/v1/overdue-results", params={"as_of": AS_OF, "violation_only": "true", "limit": 10, "max_studies_scan": 100}
    )
    assert r.status_code == 200
    body = r.json()
    for rec in body["overdue_results"]:
        assert rec["fdaaa801_violation"] is True


@pytest.mark.live
def test_live_sponsor_risk_smoke(live_api):
    r = live_api.get(
        "/v1/sponsor-risk", params={"sponsor": "Pfizer", "as_of": AS_OF, "limit": 5, "max_studies_scan": 100}
    )
    assert r.status_code == 200
    body = r.json()
    s = body["summary"]
    assert 0 <= s["compliance_risk_score"] <= 100
    assert s["compliance_risk_score"] == min(100, body["risk"]["components"]["raw_total"])
    assert s["risk_band"] == R.band_for(s["compliance_risk_score"])
    assert body["evidence"]["queries"]["closed_total"]["total_count"] == s["closed_studies_total"]
    assert s["closed_studies_total"] >= s["missing_results_total"] >= s["no_results_past_one_year_deadline_total"] >= 0
    assert s["action_required"]["code"] in {v[0] for v in R.ACTION_BY_BAND.values()}
    for rec in body["overdue_studies"]:
        assert rec["overdue_days"] >= 1


@pytest.mark.live
def test_live_upcoming_completions_smoke(live_api):
    r = live_api.get(
        "/v1/upcoming-completions", params={"as_of": AS_OF, "days_ahead": 30, "limit": 5, "max_studies_scan": 100}
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["upcoming_completions"]) > 0
    for rec in body["upcoming_completions"]:
        assert 0 <= rec["days_to_primary_completion"] <= 30
    for rec in body["results_deadlines_due"]:
        assert 0 <= rec["days_until_results_due"] <= 30
        assert rec["overdue_days"] == 0
        assert rec["has_results"] is False


@pytest.mark.live
def test_live_default_as_of_is_today_eastern(live_api):
    r = live_api.get("/v1/overdue-results", params={"limit": 1, "max_studies_scan": 10})
    assert r.status_code == 200
    body = r.json()
    assert len(body["as_of"]) == 10
    assert body["as_of"] > "2025-01-01"
