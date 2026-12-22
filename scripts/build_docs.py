"""Regenerate docs/openapi.json and docs/SAMPLE_OUTPUT.md from the live app.

Usage (from the project root):
    python3 scripts/build_docs.py

1. Dumps the FastAPI OpenAPI 3.1 schema to docs/openapi.json (static copy shared by
   API.market / RapidAPI / Zyla; operationIds become MCP tool names).
2. Runs the full pytest suite (mocked + live smoke) and records the summary line.
3. Captures real request/response pairs for every endpoint (live ClinicalTrials.gov
   API v2 calls) into docs/SAMPLE_OUTPUT.md.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.sources import clear_cache  # noqa: E402

DOCS = ROOT / "docs"
AS_OF = "2026-12-23"


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _run_pytest() -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    lines = [ln for ln in out.strip().splitlines() if ln.strip()]
    summary = lines[-1] if lines else "(no pytest output)"
    if proc.returncode != 0:
        print(out)
        raise SystemExit(f"pytest failed with exit code {proc.returncode}")
    return summary


def _get(client: TestClient, path: str, params: dict | None = None) -> dict:
    r = client.get(path, params=params or {})
    if r.status_code != 200:
        raise SystemExit(f"live call failed: GET {path} -> {r.status_code} {r.text[:300]}")
    return r.json()


def _table(rows: list[dict], header: list[str], keys: list[str]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    for r in rows:
        cells = []
        for k in keys:
            v = r.get(k)
            if isinstance(v, list):
                v = ", ".join(str(x) for x in v)
            elif isinstance(v, dict):
                if k == "lead_sponsor":
                    v = v.get("name")
                elif k == "enrollment":
                    v = f"{v.get('count')} ({v.get('type')})" if v.get("count") is not None else "—"
            cells.append(str(v if v is not None else "—").replace("|", "\\|")[:120])
        out.append("| " + " | ".join(cells) + " |")
    return out


def main() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    clear_cache()
    client = TestClient(app)

    # ---- static OpenAPI (for API.market / RapidAPI / Zyla import)
    spec = client.get("/openapi.json").json()
    (DOCS / "openapi.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # ---- full pytest (mocked + live)
    pytest_summary = _run_pytest()

    # ---- live request/response pairs
    health = client.get("/health").json()
    index = client.get("/").json()

    overdue = _get(client, "/v1/overdue-results", {"as_of": AS_OF, "limit": 5})
    overdue_window = _get(
        client,
        "/v1/overdue-results",
        {"as_of": AS_OF, "min_overdue_days": 365, "max_overdue_days": 730, "scan_sort": "recent", "limit": 3},
    )
    overdue_viol = _get(client, "/v1/overdue-results", {"as_of": AS_OF, "violation_only": "true", "limit": 3})

    sponsor_risk = _get(client, "/v1/sponsor-risk", {"sponsor": "Pfizer", "as_of": AS_OF, "limit": 5})
    sponsor_small = _get(
        client, "/v1/sponsor-risk", {"sponsor": "Mayo Clinic", "as_of": AS_OF, "limit": 3, "max_studies_scan": 200}
    )

    upcoming = _get(client, "/v1/upcoming-completions", {"as_of": AS_OF, "days_ahead": 90, "limit": 5})

    err_phase = client.get("/v1/overdue-results", params={"as_of": AS_OF, "phase": "PHASE9"}).json()
    err_window = client.get(
        "/v1/overdue-results", params={"as_of": AS_OF, "min_overdue_days": 100, "max_overdue_days": 10}
    ).json()
    err_scope = client.get("/v1/overdue-results", params={"as_of": AS_OF, "sponsor_scope": "all"}).json()
    err_days = client.get("/v1/upcoming-completions", params={"as_of": AS_OF, "days_ahead": 400}).json()

    md: list[str] = []
    md.append("# SAMPLE_OUTPUT — ClinicalTrials.gov Sponsor Compliance & Delay Radar API")
    md.append("")
    md.append(f"- Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    md.append(f"- API version: **{health['version']}** · service: `{health['service']}`")
    md.append(f"- Reference date (`as_of`): **{AS_OF}** (today in U.S. Eastern Time is the default; `as_of` overrides it)")
    md.append(f"- pytest result (mock + live): `{pytest_summary}`")
    md.append("")
    md.append(
        "All responses below were produced live: FastAPI `TestClient` → real ClinicalTrials.gov API v2 "
        "(captured 2026-12-23 UTC, no API keys). ClinicalTrials.gov changes daily, so counts, studies and "
        "scores will differ when you re-run; the scoring formula and response shape do not."
    )
    md.append("")

    md.append("## 1. GET /health")
    md.append("")
    md.append("```json")
    md.append(_j(health))
    md.append("```")
    md.append("")

    md.append("## 2. GET / — service index (scoring model, endpoint list)")
    md.append("")
    md.append("```bash")
    md.append('curl -s "$BASE_URL/"')
    md.append("```")
    md.append("")
    md.append("```json")
    md.append(_j(index))
    md.append("```")
    md.append("")

    md.append("## 3. GET /v1/overdue-results?as_of=2026-12-23&limit=5 — highest delay-risk overdue studies")
    md.append("")
    md.append("```bash")
    md.append('curl -s "$BASE_URL/v1/overdue-results?limit=5"')
    md.append("```")
    md.append("")
    md.append("Summary and evidence:")
    md.append("")
    md.append("```json")
    md.append(_j({"summary": overdue["summary"], "evidence": overdue["evidence"]}))
    md.append("```")
    md.append("")
    md.append("Top record (full shape returned for every study; the other four are summarized in the table below):")
    md.append("")
    md.append("```json")
    md.append(_j(overdue["overdue_results"][0]))
    md.append("```")
    md.append("")
    md.append("Delay-risk table for the same response:")
    md.append("")
    md.extend(
        _table(
            overdue["overdue_results"],
            ["score", "band", "nct", "status", "phase", "pcd", "overdue_days", "enrollment", "sponsor"],
            ["delay_risk_score", "delay_risk_band", "nct_id", "overall_status", "phases", "primary_completion_date",
             "overdue_days", "enrollment", "lead_sponsor"],
        )
    )
    md.append("")

    md.append("## 4. GET /v1/overdue-results?min_overdue_days=365&max_overdue_days=730&scan_sort=recent&limit=3")
    md.append("")
    md.append("Narrow the overdue window (1–2 years overdue) and scan the most recently completed studies first:")
    md.append("")
    md.append("```bash")
    md.append('curl -s "$BASE_URL/v1/overdue-results?min_overdue_days=365&max_overdue_days=730&scan_sort=recent&limit=3"')
    md.append("```")
    md.append("")
    md.append("```json")
    md.append(_j({"query": overdue_window["query"], "summary": overdue_window["summary"]}))
    md.append("```")
    md.append("")
    md.extend(
        _table(
            overdue_window["overdue_results"],
            ["score", "band", "nct", "phase", "pcd", "overdue_days", "sponsor", "title"],
            ["delay_risk_score", "delay_risk_band", "nct_id", "phases", "primary_completion_date", "overdue_days",
             "lead_sponsor", "brief_title"],
        )
    )
    md.append("")
    md.append("Full record of the top study in the window:")
    md.append("")
    md.append("```json")
    md.append(_j(overdue_window["overdue_results"][0]))
    md.append("```")
    md.append("")

    md.append("## 5. GET /v1/overdue-results?violation_only=true&limit=3 — FDAAA 801 violation-annotated studies")
    md.append("")
    md.append("```bash")
    md.append('curl -s "$BASE_URL/v1/overdue-results?violation_only=true&limit=3"')
    md.append("```")
    md.append("")
    md.append("```json")
    md.append(_j({"summary": overdue_viol["summary"]}))
    md.append("```")
    md.append("")
    md.append("Full record of the top violation-annotated study:")
    md.append("")
    md.append("```json")
    md.append(_j(overdue_viol["overdue_results"][0]))
    md.append("```")
    md.append("")

    md.append("## 6. GET /v1/sponsor-risk?sponsor=Pfizer&limit=5 — sponsor compliance_risk_score")
    md.append("")
    md.append("```bash")
    md.append('curl -s "$BASE_URL/v1/sponsor-risk?sponsor=Pfizer&limit=5"')
    md.append("```")
    md.append("")
    md.append("Sponsor identity, summary, risk breakdown and evidence:")
    md.append("")
    md.append("```json")
    md.append(_j({"sponsor": sponsor_risk["sponsor"], "summary": sponsor_risk["summary"], "risk": sponsor_risk["risk"]}))
    md.append("```")
    md.append("")
    md.append("Evidence (three upstream queries: closed total, missing-results scan, overdue count):")
    md.append("")
    md.append("```json")
    md.append(_j(sponsor_risk["evidence"]))
    md.append("```")
    md.append("")
    md.append("Top overdue studies for the sponsor:")
    md.append("")
    md.extend(
        _table(
            sponsor_risk["overdue_studies"],
            ["score", "band", "nct", "status", "phase", "pcd", "overdue_days", "enrollment", "title"],
            ["delay_risk_score", "delay_risk_band", "nct_id", "overall_status", "phases", "primary_completion_date",
             "overdue_days", "enrollment", "brief_title"],
        )
    )
    md.append("")
    md.append("Full record of the sponsor's highest-risk overdue study:")
    md.append("")
    md.append("```json")
    md.append(_j(sponsor_risk["overdue_studies"][0]))
    md.append("```")
    md.append("")

    md.append("## 7. GET /v1/sponsor-risk?sponsor=Mayo%20Clinic&limit=3 — a non-industry sponsor")
    md.append("")
    md.append("```json")
    md.append(_j({"sponsor": sponsor_small["sponsor"], "summary": sponsor_small["summary"], "risk": sponsor_small["risk"]}))
    md.append("```")
    md.append("")

    md.append("## 8. GET /v1/upcoming-completions?days_ahead=90&limit=5 — D-day calendar")
    md.append("")
    md.append("```bash")
    md.append('curl -s "$BASE_URL/v1/upcoming-completions?days_ahead=90&limit=5"')
    md.append("```")
    md.append("")
    md.append("```json")
    md.append(_j({"summary": upcoming["summary"], "evidence": upcoming["evidence"]}))
    md.append("```")
    md.append("")
    md.append("Upcoming primary completions (D-day ascending):")
    md.append("")
    md.extend(
        _table(
            upcoming["upcoming_completions"],
            ["d_day", "nct", "status", "phase", "pcd", "results_due", "score", "sponsor", "title"],
            ["days_to_primary_completion", "nct_id", "overall_status", "phases", "primary_completion_date",
             "results_due_date", "delay_risk_score", "lead_sponsor", "brief_title"],
        )
    )
    md.append("")
    md.append("Full record of the first upcoming completion:")
    md.append("")
    md.append("```json")
    md.append(_j(upcoming["upcoming_completions"][0]))
    md.append("```")
    md.append("")
    md.append("Results deadlines due (closed studies without results, 1-year FDAAA 801 deadline in the window):")
    md.append("")
    md.extend(
        _table(
            upcoming["results_deadlines_due"],
            ["days_left", "due_date", "score", "band", "nct", "phase", "pcd", "sponsor", "title"],
            ["days_until_results_due", "effective_results_due_date", "delay_risk_score", "delay_risk_band", "nct_id",
             "phases", "primary_completion_date", "lead_sponsor", "brief_title"],
        )
    )
    md.append("")
    md.append("Full record of the top results deadline:")
    md.append("")
    md.append("```json")
    md.append(_j(upcoming["results_deadlines_due"][0]))
    md.append("```")
    md.append("")

    md.append("## 9. Error responses")
    md.append("")
    md.append("`GET /v1/overdue-results?phase=PHASE9` (unknown phase token) → HTTP 422:")
    md.append("")
    md.append("```json")
    md.append(_j(err_phase))
    md.append("```")
    md.append("")
    md.append("`GET /v1/overdue-results?min_overdue_days=100&max_overdue_days=10` (max below min) → HTTP 422:")
    md.append("")
    md.append("```json")
    md.append(_j(err_window))
    md.append("```")
    md.append("")
    md.append("`GET /v1/overdue-results?sponsor_scope=all` (unknown scope) → HTTP 422:")
    md.append("")
    md.append("```json")
    md.append(_j(err_scope))
    md.append("```")
    md.append("")
    md.append("`GET /v1/upcoming-completions?days_ahead=400` (out of range) → HTTP 422:")
    md.append("")
    md.append("```json")
    md.append(_j(err_days))
    md.append("```")
    md.append("")
    md.append(
        "Validation failures return HTTP **422** (`detail` string or Pydantic error list); when `RAPIDAPI_PROXY_SECRET` is "
        "configured, a missing/invalid `X-RapidAPI-Proxy-Secret` returns **401**; if the ClinicalTrials.gov API is "
        "unavailable (HTTP 5xx/429 after retries) the API returns **503**; a query the ClinicalTrials.gov API rejects "
        "(HTTP 400) is surfaced as **422**."
    )
    md.append("")

    md.append("## 10. Reproduce")
    md.append("")
    md.append("```bash")
    md.append("cd monetization_2500/rapidapi-07-clinical-trials-radar")
    md.append("python3 -m pytest -q                  # mocked + live tests")
    md.append("python3 -m pytest -q -m 'not live'    # mocked only (offline)")
    md.append("uvicorn app.main:app --reload --port 8000")
    md.append("curl -s http://127.0.0.1:8000/health")
    md.append('curl -s "http://127.0.0.1:8000/v1/overdue-results?limit=5"')
    md.append('curl -s "http://127.0.0.1:8000/v1/sponsor-risk?sponsor=Pfizer"')
    md.append('curl -s "http://127.0.0.1:8000/v1/upcoming-completions?days_ahead=90&limit=5"')
    md.append("python3 scripts/build_docs.py        # docs/openapi.json + docs/SAMPLE_OUTPUT.md 재생성")
    md.append("python3 scripts/capture_fixtures.py  # tests/fixtures 재캡처 (선택)")
    md.append("```")
    md.append("")

    (DOCS / "SAMPLE_OUTPUT.md").write_text("\n".join(md), encoding="utf-8")

    print("wrote docs/openapi.json and docs/SAMPLE_OUTPUT.md")
    print("pytest:", pytest_summary)
    print("overdue summary:", json.dumps({k: overdue["summary"][k] for k in ["studies_scanned", "overdue_studies_matched", "upstream_overdue_candidates"]}))
    print("sponsor risk:", sponsor_risk["summary"]["compliance_risk_score"], sponsor_risk["summary"]["risk_band"])
    print("upcoming:", upcoming["summary"]["upcoming_completion_count"], upcoming["summary"]["results_deadline_count"])


if __name__ == "__main__":
    main()
