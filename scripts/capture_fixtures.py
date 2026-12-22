"""Capture real ClinicalTrials.gov API v2 responses into tests/fixtures/.

Usage (from the project root, needs outbound network):

    python3 scripts/capture_fixtures.py

Each fixture is a real upstream response for the exact query the app sends on
2026-12-23 (the test reference date ``AS_OF``): up to 300 records are scanned with
the app's own fetch loop and a 40-record sample (first 20 + 20 spread over the rest)
is stored with the real ``totalCount`` so the offline test suite stays small but
keeps the full date spread.
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import radar as R  # noqa: E402
from app.sources import SourceClient  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
AS_OF = date(2026, 12, 23)
SCAN = 300
KEEP = 40


def _sample(studies: list[dict], keep: int = KEEP) -> list[dict]:
    if len(studies) <= keep:
        return studies
    head = studies[: keep // 2]
    rest = studies[keep // 2 :]
    step = max(1, len(rest) // (keep - len(head)))
    tail = rest[::step][: keep - len(head)]
    return head + tail


def main() -> None:
    FIX.mkdir(parents=True, exist_ok=True)
    http = httpx.Client(timeout=60.0, headers={"User-Agent": "fixture-capture"})
    sc = SourceClient(http)

    def save(name: str, data: dict) -> None:
        (FIX / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {name}: {len(data.get('studies', []))} studies, totalCount={data.get('totalCount')}")

    def scan(name: str, params: list[tuple[str, str]], count: int = SCAN, keep: int = KEEP) -> None:
        studies, meta = R._fetch_studies(sc, params, count)
        save(name, {"studies": _sample(studies, keep), "totalCount": meta["upstream_total"]})

    def count_params(base: list[tuple[str, str]]) -> list[tuple[str, str]]:
        kept = [(k, v) for k, v in base if k not in ("fields", "sort", "pageSize", "countTotal")]
        return kept + [("pageSize", "1"), ("countTotal", "true"), ("fields", "NCTId")]

    # 1) /v1/overdue-results default scan (enrollment sort)
    overdue_adv = R.build_advanced_filter(
        study_type="INTERVENTIONAL",
        has_results=False,
        pcd_range=("MIN", R.add_years(AS_OF, -R.RESULTS_DEADLINE_YEARS).isoformat()),
    )
    overdue_params = R.build_query_params(advanced=overdue_adv, statuses=list(R.CLOSED_STATUSES), sort=R.OVERDUE_SCAN_SORTS["enrollment"])
    scan("overdue_scan.json", overdue_params)

    # 2) /v1/sponsor-risk — closed total count, missing-results scan, overdue count (Pfizer)
    closed_adv = R.build_advanced_filter(study_type="INTERVENTIONAL")
    closed_params = R.build_query_params(
        advanced=closed_adv, statuses=list(R.CLOSED_STATUSES), sort="PrimaryCompletionDate:desc",
        sponsor="Pfizer", sponsor_scope="lead",
    )
    save("sponsor_closed_count.json", sc.studies(count_params(closed_params)))

    missing_adv = R.build_advanced_filter(
        study_type="INTERVENTIONAL", has_results=False, pcd_range=("MIN", AS_OF.isoformat())
    )
    missing_params = R.build_query_params(
        advanced=missing_adv, statuses=list(R.CLOSED_STATUSES), sort="PrimaryCompletionDate:desc",
        sponsor="Pfizer", sponsor_scope="lead",
    )
    scan("sponsor_missing_scan.json", missing_params)

    sponsor_overdue_params = R.build_query_params(
        advanced=overdue_adv, statuses=list(R.CLOSED_STATUSES), sort="PrimaryCompletionDate:desc",
        sponsor="Pfizer", sponsor_scope="lead",
    )
    save("sponsor_overdue_count.json", sc.studies(count_params(sponsor_overdue_params)))

    # 3) /v1/upcoming-completions — completion window + results-deadline window
    window_end = AS_OF + timedelta(days=90)
    comp_adv = R.build_advanced_filter(
        study_type="INTERVENTIONAL", has_results=None, pcd_range=(AS_OF.isoformat(), window_end.isoformat())
    )
    comp_params = R.build_query_params(advanced=comp_adv, statuses=list(R.ACTIVE_STATUSES), sort="PrimaryCompletionDate:asc")
    scan("upcoming_completions.json", comp_params)

    pcd_lo = R.add_years(AS_OF, -R.RESULTS_DEADLINE_YEARS)
    pcd_hi = pcd_lo + timedelta(days=90)
    dl_adv = R.build_advanced_filter(
        study_type="INTERVENTIONAL", has_results=False, pcd_range=(pcd_lo.isoformat(), pcd_hi.isoformat())
    )
    dl_params = R.build_query_params(advanced=dl_adv, statuses=list(R.CLOSED_STATUSES), sort="PrimaryCompletionDate:asc")
    scan("results_deadline_due.json", dl_params)

    # 4) FDAAA 801 violation-annotated studies (all of them)
    vio_adv = R.build_advanced_filter(study_type="INTERVENTIONAL", violation_only=True)
    vio_params = R.build_query_params(advanced=vio_adv, statuses=list(R.CLOSED_STATUSES), sort="PrimaryCompletionDate:desc")
    studies, meta = R._fetch_studies(sc, vio_params, 100)
    save("violations.json", {"studies": studies, "totalCount": meta["upstream_total"]})

    http.close()


if __name__ == "__main__":
    main()
