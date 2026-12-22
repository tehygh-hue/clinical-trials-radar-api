# SAMPLE_OUTPUT — ClinicalTrials.gov Sponsor Compliance & Delay Radar API

- Generated: 2026-12-22T23:55:41+00:00
- API version: **1.0.0** · service: `clinical-trials-compliance-radar`
- Reference date (`as_of`): **2026-12-23** (today in U.S. Eastern Time is the default; `as_of` overrides it)
- pytest result (mock + live): `167 passed in 3.35s`

All responses below were produced live: FastAPI `TestClient` → real ClinicalTrials.gov API v2 (captured 2026-12-23 UTC, no API keys). ClinicalTrials.gov changes daily, so counts, studies and scores will differ when you re-run; the scoring formula and response shape do not.

## 1. GET /health

```json
{
  "status": "ok",
  "service": "clinical-trials-compliance-radar",
  "version": "1.0.0",
  "sources": [
    "clinicaltrials.gov/api/v2/studies"
  ]
}
```

## 2. GET / — service index (scoring model, endpoint list)

```bash
curl -s "$BASE_URL/"
```

```json
{
  "service": "clinical-trials-compliance-radar",
  "name": "ClinicalTrials.gov Sponsor Compliance & Delay Radar API",
  "version": "1.0.0",
  "description": "FDAAA 801 results-deadline radar on the official ClinicalTrials.gov API v2: overdue-results detection, D-day / overdue days by primary completion date, sponsor-level compliance_risk_score (0-100) and MCP-ready JSON for AI agents.",
  "docs": "/docs",
  "openapi": "/openapi.json",
  "endpoints": [
    "GET /health",
    "GET /v1/overdue-results",
    "GET /v1/sponsor-risk",
    "GET /v1/upcoming-completions"
  ],
  "sources": [
    "clinicaltrials.gov/api/v2/studies"
  ],
  "scoring": {
    "version": "1.0",
    "per_study_delay_risk_score": {
      "formula": "delay_risk_score = min(100, deadline_points + phase_boost + violation_boost + sponsor_class_boost + enrollment_boost)",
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
        "due_91_plus": 0
      },
      "phase_boost": {
        "PHASE3": 15,
        "PHASE4": 12,
        "PHASE2": 8,
        "PHASE1": 4,
        "EARLY_PHASE1": 4,
        "NA": 2
      },
      "violation_boost": {
        "fdaaa801_violation_true": 20
      },
      "sponsor_class_boost": {
        "INDUSTRY": 8,
        "NIH": 3,
        "FED": 3,
        "OTHER_GOV": 3
      },
      "enrollment_boost": {
        "500_plus": 8,
        "100_499": 5,
        "1_99": 2
      },
      "cap": 100
    },
    "sponsor_compliance_risk_score": {
      "formula": "compliance_risk_score = min(100, overdue_exposure + missing_results_ratio + overdue_severity + violation_signal)",
      "overdue_exposure": "round(55 * overdue_candidates / closed_studies_total)",
      "missing_results_ratio": "round(25 * missing_results_total / closed_studies_total)",
      "overdue_severity_from_max_overdue_days": {
        "730_plus": 20,
        "365_729": 15,
        "180_364": 10,
        "90_179": 6,
        "1_89": 3,
        "none": 0
      },
      "violation_signal": {
        "1_2_studies": 5,
        "3_plus_studies": 10
      },
      "cap": 100
    },
    "bands": "critical 85-100 · high 60-84 · medium 40-59 · low 20-39 · informational 0-19",
    "actions": "critical ACT_NOW · high REVIEW_NOW · medium PLAN_ACTION · low MONITOR · informational INFORMATIONAL",
    "deadline_rule": "FDAAA 801 standard deadline = primary completion date + 1 year; with a certification/extension (dispFirstSubmitDate/dispFirstPostDate) the later of standard deadline and certification date + 2 years applies."
  },
  "default_closed_statuses": [
    "COMPLETED",
    "TERMINATED",
    "WITHDRAWN"
  ],
  "default_active_statuses": [
    "RECRUITING",
    "ACTIVE_NOT_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "NOT_YET_RECRUITING"
  ],
  "reference_date_timezone": "America/New_York (override with `as_of`)",
  "disclaimer": "Informational compliance-risk signals from the official ClinicalTrials.gov API v2 (public domain). Not legal advice. Independent tool, not affiliated with the U.S. National Library of Medicine or NIH."
}
```

## 3. GET /v1/overdue-results?as_of=2026-12-23&limit=5 — highest delay-risk overdue studies

```bash
curl -s "$BASE_URL/v1/overdue-results?limit=5"
```

Summary and evidence:

```json
{
  "summary": {
    "studies_scanned": 300,
    "missing_results_studies_in_scan": 300,
    "overdue_studies_matched": 300,
    "records_returned": 5,
    "upstream_overdue_candidates": 209326,
    "truncated": true,
    "highest_delay_risk_score": 100,
    "delay_risk_band_counts": {
      "critical": 52,
      "high": 237,
      "medium": 11,
      "low": 0,
      "informational": 0
    },
    "critical_count": 52,
    "high_or_above_count": 289,
    "max_overdue_days": 14350,
    "mean_overdue_days": 2787.1,
    "median_overdue_days": 2436.0,
    "violation_flagged_studies": 0,
    "certification_or_extension_studies": 1,
    "waived_results_excluded": 0,
    "phase_counts": {
      "NA": 251,
      "PHASE4": 23,
      "PHASE3": 21,
      "PHASE2": 3,
      "PHASE1": 2
    },
    "status_counts": {
      "COMPLETED": 295,
      "TERMINATED": 5
    },
    "top_sponsors": [
      {
        "sponsor_name": "University of Pennsylvania",
        "sponsor_class": "OTHER",
        "overdue_studies": 14,
        "max_overdue_days": 4893,
        "highest_delay_risk_score": 80,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "University of California, Los Angeles",
        "sponsor_class": "OTHER",
        "overdue_studies": 12,
        "max_overdue_days": 5197,
        "highest_delay_risk_score": 93,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "Geisinger Clinic",
        "sponsor_class": "OTHER",
        "overdue_studies": 8,
        "max_overdue_days": 1831,
        "highest_delay_risk_score": 80,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "University of California, San Francisco",
        "sponsor_class": "OTHER",
        "overdue_studies": 7,
        "max_overdue_days": 2580,
        "highest_delay_risk_score": 90,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "University of Colorado, Denver",
        "sponsor_class": "OTHER",
        "overdue_studies": 7,
        "max_overdue_days": 3951,
        "highest_delay_risk_score": 80,
        "violation_flagged_studies": 0
      }
    ]
  },
  "evidence": {
    "sources_checked": [
      "https://clinicaltrials.gov/api/v2/studies"
    ],
    "source_name": "ClinicalTrials.gov API v2 (U.S. National Library of Medicine, public domain)",
    "as_of_date": "2026-12-23",
    "api_requests": 3,
    "cache_hits": 0,
    "pages_fetched": 3,
    "upstream_total_count": 209326,
    "studies_scanned": 300,
    "truncated": true,
    "scan_sorted_by": "EnrollmentCount:desc",
    "upstream_filter_advanced": "AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false AND AREA[PrimaryCompletionDate]RANGE[MIN,2025-12-23]",
    "upstream_status_filter": [
      "COMPLETED",
      "TERMINATED",
      "WITHDRAWN"
    ],
    "scoring_model": "v1.0",
    "scan_sort": "enrollment",
    "overdue_window_days": {
      "min_overdue_days": 0,
      "max_overdue_days": null
    },
    "upstream_pcd_range": [
      "MIN",
      "2025-12-23"
    ],
    "upstream_sponsor_query": null,
    "upstream_sponsor_scope": null,
    "upstream_condition_query": null
  }
}
```

Top record (full shape returned for every study; the other four are summarized in the table below):

```json
{
  "nct_id": "NCT01528449",
  "brief_title": "Babesia Testing in Blood Donors",
  "official_title": "Blood Donation Screening for Babesia Microti by Real-time Polymerase Chain Reaction (PCR) and by Indirect Flourescent Antibody (IFA) Assays",
  "acronym": null,
  "nct_url": "https://clinicaltrials.gov/study/NCT01528449",
  "overall_status": "COMPLETED",
  "why_stopped": null,
  "study_type": "INTERVENTIONAL",
  "phases": [
    "PHASE3"
  ],
  "conditions": [
    "Transfusion Transmitted Babesiosis"
  ],
  "interventions": [
    "B.microti diagnostic blood tests"
  ],
  "lead_sponsor": {
    "name": "Imugen",
    "class": "INDUSTRY"
  },
  "collaborators": [
    "American National Red Cross",
    "Memorial Blood Centers, Minnesota",
    "Rhode Island Blood Center"
  ],
  "responsible_party_type": "SPONSOR",
  "enrollment": {
    "count": 90116,
    "type": "ACTUAL"
  },
  "primary_completion_date": "2014-09",
  "primary_completion_date_type": "ACTUAL",
  "primary_completion_date_precision": "month",
  "days_to_primary_completion": -4467,
  "results_due_date": "2015-09-30",
  "certification_extension": {
    "first_submitted": null,
    "first_posted": null,
    "extended_due_date": null,
    "active": false
  },
  "effective_results_due_date": "2015-09-30",
  "days_until_results_due": -4102,
  "overdue_days": 4102,
  "results_status": "not_submitted",
  "has_results": false,
  "results_waived": false,
  "results_first_submit_date": null,
  "results_first_post_date": null,
  "last_update_post_date": "2017-09-12",
  "status_verified_date": "2017-09",
  "fdaaa801_violation": false,
  "violation_events": [],
  "fda_regulated_drug": null,
  "fda_regulated_device": null,
  "delay_risk_score": 100,
  "delay_risk_band": "critical",
  "delay_risk": {
    "delay_risk_score": 100,
    "delay_risk_band": "critical",
    "components": {
      "deadline_points": {
        "points": 70,
        "basis": "results overdue by 4102 day(s)"
      },
      "phase_boost": {
        "points": 15,
        "phases": [
          "PHASE3"
        ],
        "reasons": [
          "phase PHASE3"
        ]
      },
      "violation_boost": {
        "points": 0,
        "fdaaa801_violation": false
      },
      "sponsor_class_boost": {
        "points": 8,
        "lead_sponsor_class": "INDUSTRY",
        "reasons": [
          "lead sponsor class INDUSTRY"
        ]
      },
      "enrollment_boost": {
        "points": 8,
        "enrollment_count": 90116,
        "reasons": [
          "enrollment 90116"
        ]
      },
      "raw_total": 101,
      "capped": true
    },
    "reasons": [
      "results overdue by 4102 day(s)",
      "phase PHASE3",
      "lead sponsor class INDUSTRY",
      "enrollment 90116"
    ]
  },
  "recommended_action": {
    "code": "ESCALATE",
    "summary": "Results overdue by 4102 day(s) past the 2015-09-30 deadline with no results posted — verify FDAAA 801 applicability and submission status."
  }
}
```

Delay-risk table for the same response:

| score | band | nct | status | phase | pcd | overdue_days | enrollment | sponsor |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 100 | critical | NCT01528449 | COMPLETED | PHASE3 | 2014-09 | 4102 | 90116 (ACTUAL) | Imugen |
| 100 | critical | NCT04510207 | COMPLETED | PHASE3 | 2021-06-16 | 1651 | 44101 (ACTUAL) | China National Biotec Group Company Limited |
| 100 | critical | NCT04526990 | COMPLETED | PHASE3 | 2021-08-07 | 1599 | 44247 (ACTUAL) | CanSino Biologics Inc. |
| 100 | critical | NCT04904471 | COMPLETED | PHASE3 | 2022-01-31 | 1422 | 39663 (ACTUAL) | WestVac Biopharma Co., Ltd. |
| 98 | critical | NCT04911790 | COMPLETED | PHASE4 | 2023-01-02 | 1086 | 131650 (ACTUAL) | Sinovac Research and Development Co., Ltd. |

## 4. GET /v1/overdue-results?min_overdue_days=365&max_overdue_days=730&scan_sort=recent&limit=3

Narrow the overdue window (1–2 years overdue) and scan the most recently completed studies first:

```bash
curl -s "$BASE_URL/v1/overdue-results?min_overdue_days=365&max_overdue_days=730&scan_sort=recent&limit=3"
```

```json
{
  "query": {
    "sponsor": null,
    "sponsor_scope": "lead",
    "condition": null,
    "phases": [],
    "sponsor_classes": [],
    "statuses": [
      "COMPLETED",
      "TERMINATED",
      "WITHDRAWN"
    ],
    "min_overdue_days": 365,
    "max_overdue_days": 730,
    "include_waived": false,
    "violation_only": false,
    "scan_sort": "recent",
    "limit": 3,
    "max_studies_scan": 300
  },
  "summary": {
    "studies_scanned": 300,
    "missing_results_studies_in_scan": 300,
    "overdue_studies_matched": 294,
    "records_returned": 3,
    "upstream_overdue_candidates": 15812,
    "truncated": true,
    "highest_delay_risk_score": 88,
    "delay_risk_band_counts": {
      "critical": 3,
      "high": 273,
      "medium": 18,
      "low": 0,
      "informational": 0
    },
    "critical_count": 3,
    "high_or_above_count": 276,
    "max_overdue_days": 372,
    "mean_overdue_days": 368.5,
    "median_overdue_days": 368.0,
    "violation_flagged_studies": 0,
    "certification_or_extension_studies": 0,
    "waived_results_excluded": 0,
    "phase_counts": {
      "NA": 206,
      "PHASE1": 41,
      "PHASE2": 26,
      "PHASE3": 8,
      "PHASE4": 8,
      "EARLY_PHASE1": 5
    },
    "status_counts": {
      "COMPLETED": 265,
      "TERMINATED": 24,
      "WITHDRAWN": 5
    },
    "top_sponsors": [
      {
        "sponsor_name": "Stanford University",
        "sponsor_class": "OTHER",
        "overdue_studies": 4,
        "max_overdue_days": 370,
        "highest_delay_risk_score": 70,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "Hoffmann-La Roche",
        "sponsor_class": "INDUSTRY",
        "overdue_studies": 3,
        "max_overdue_days": 371,
        "highest_delay_risk_score": 74,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "University Hospital, Bordeaux",
        "sponsor_class": "OTHER",
        "overdue_studies": 3,
        "max_overdue_days": 369,
        "highest_delay_risk_score": 73,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "Cairo University",
        "sponsor_class": "OTHER",
        "overdue_studies": 3,
        "max_overdue_days": 368,
        "highest_delay_risk_score": 64,
        "violation_flagged_studies": 0
      },
      {
        "sponsor_name": "Foundation University Islamabad",
        "sponsor_class": "OTHER",
        "overdue_studies": 3,
        "max_overdue_days": 368,
        "highest_delay_risk_score": 64,
        "violation_flagged_studies": 0
      }
    ]
  }
}
```

| score | band | nct | phase | pcd | overdue_days | sponsor | title |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 88 | critical | NCT05656092 | PHASE3 | 2024-12-19 | 369 | Hanmi Pharmaceutical Company Limited | A Study to Evaluate the Effiacy and Safety of HIP0612 in Patients With Gastric Ulcer |
| 85 | critical | NCT05384431 | PHASE3 | 2024-12-20 | 368 | Exerkine Corporation | Can We Achieve 'high-quality' Weight Loss Through Supplementation and Exercise? the TRIM MUSCLE Study |
| 85 | critical | NCT06240481 | PHASE3 | 2024-12-21 | 367 | Colgate Palmolive | Clinical Research Study to Assess the Efficacy of Two Brushing Regimens |

Full record of the top study in the window:

```json
{
  "nct_id": "NCT05656092",
  "brief_title": "A Study to Evaluate the Effiacy and Safety of HIP0612 in Patients With Gastric Ulcer",
  "official_title": "A Multicenter, Randomized, Double-blind, Active-controlled, Phase III Study to Evaluate the Efficacy and Safety of HIP0612 in Patients With Gastric Ulcer",
  "acronym": null,
  "nct_url": "https://clinicaltrials.gov/study/NCT05656092",
  "overall_status": "COMPLETED",
  "why_stopped": null,
  "study_type": "INTERVENTIONAL",
  "phases": [
    "PHASE3"
  ],
  "conditions": [
    "Gastric Ulcer"
  ],
  "interventions": [
    "HIP0612",
    "HPP2202",
    "RLD2204",
    "HPP2201"
  ],
  "lead_sponsor": {
    "name": "Hanmi Pharmaceutical Company Limited",
    "class": "INDUSTRY"
  },
  "collaborators": [],
  "responsible_party_type": "SPONSOR",
  "enrollment": {
    "count": 199,
    "type": "ACTUAL"
  },
  "primary_completion_date": "2024-12-19",
  "primary_completion_date_type": "ACTUAL",
  "primary_completion_date_precision": "day",
  "days_to_primary_completion": -734,
  "results_due_date": "2025-12-19",
  "certification_extension": {
    "first_submitted": null,
    "first_posted": null,
    "extended_due_date": null,
    "active": false
  },
  "effective_results_due_date": "2025-12-19",
  "days_until_results_due": -369,
  "overdue_days": 369,
  "results_status": "not_submitted",
  "has_results": false,
  "results_waived": false,
  "results_first_submit_date": null,
  "results_first_post_date": null,
  "last_update_post_date": "2025-02-19",
  "status_verified_date": "2025-02",
  "fdaaa801_violation": false,
  "violation_events": [],
  "fda_regulated_drug": false,
  "fda_regulated_device": false,
  "delay_risk_score": 88,
  "delay_risk_band": "critical",
  "delay_risk": {
    "delay_risk_score": 88,
    "delay_risk_band": "critical",
    "components": {
      "deadline_points": {
        "points": 60,
        "basis": "results overdue by 369 day(s)"
      },
      "phase_boost": {
        "points": 15,
        "phases": [
          "PHASE3"
        ],
        "reasons": [
          "phase PHASE3"
        ]
      },
      "violation_boost": {
        "points": 0,
        "fdaaa801_violation": false
      },
      "sponsor_class_boost": {
        "points": 8,
        "lead_sponsor_class": "INDUSTRY",
        "reasons": [
          "lead sponsor class INDUSTRY"
        ]
      },
      "enrollment_boost": {
        "points": 5,
        "enrollment_count": 199,
        "reasons": [
          "enrollment 199"
        ]
      },
      "raw_total": 88,
      "capped": false
    },
    "reasons": [
      "results overdue by 369 day(s)",
      "phase PHASE3",
      "lead sponsor class INDUSTRY",
      "enrollment 199"
    ]
  },
  "recommended_action": {
    "code": "ESCALATE",
    "summary": "Results overdue by 369 day(s) past the 2025-12-19 deadline with no results posted — verify FDAAA 801 applicability and submission status."
  }
}
```

## 5. GET /v1/overdue-results?violation_only=true&limit=3 — FDAAA 801 violation-annotated studies

```bash
curl -s "$BASE_URL/v1/overdue-results?violation_only=true&limit=3"
```

```json
{
  "summary": {
    "studies_scanned": 4,
    "missing_results_studies_in_scan": 4,
    "overdue_studies_matched": 4,
    "records_returned": 3,
    "upstream_overdue_candidates": 4,
    "truncated": false,
    "highest_delay_risk_score": 100,
    "delay_risk_band_counts": {
      "critical": 4,
      "high": 0,
      "medium": 0,
      "low": 0,
      "informational": 0
    },
    "critical_count": 4,
    "high_or_above_count": 4,
    "max_overdue_days": 3189,
    "mean_overdue_days": 2049.5,
    "median_overdue_days": 1862.0,
    "violation_flagged_studies": 4,
    "certification_or_extension_studies": 1,
    "waived_results_excluded": 0,
    "phase_counts": {
      "PHASE2": 3,
      "PHASE4": 1
    },
    "status_counts": {
      "TERMINATED": 3,
      "COMPLETED": 1
    },
    "top_sponsors": [
      {
        "sponsor_name": "Addex Pharma S.A.",
        "sponsor_class": "INDUSTRY",
        "overdue_studies": 2,
        "max_overdue_days": 1285,
        "highest_delay_risk_score": 100,
        "violation_flagged_studies": 2
      },
      {
        "sponsor_name": "Duchesnay Inc.",
        "sponsor_class": "INDUSTRY",
        "overdue_studies": 1,
        "max_overdue_days": 3189,
        "highest_delay_risk_score": 100,
        "violation_flagged_studies": 1
      },
      {
        "sponsor_name": "Light Sciences Oncology",
        "sponsor_class": "INDUSTRY",
        "overdue_studies": 1,
        "max_overdue_days": 2439,
        "highest_delay_risk_score": 100,
        "violation_flagged_studies": 1
      }
    ]
  }
}
```

Full record of the top violation-annotated study:

```json
{
  "nct_id": "NCT02045901",
  "brief_title": "A Multicenter Trial of the Efficacy and Safety of Diclegis® for Nausea and Vomiting of Pregnancy in Pregnant Adolescents",
  "official_title": "A Multicenter Trial of the Efficacy and Safety of Diclegis® for Nausea and Vomiting of Pregnancy in Pregnant Adolescents",
  "acronym": "PED-301",
  "nct_url": "https://clinicaltrials.gov/study/NCT02045901",
  "overall_status": "TERMINATED",
  "why_stopped": null,
  "study_type": "INTERVENTIONAL",
  "phases": [
    "PHASE4"
  ],
  "conditions": [
    "Morning Sickness"
  ],
  "interventions": [
    "Diclegis",
    "Placebo (Sugar Pill)"
  ],
  "lead_sponsor": {
    "name": "Duchesnay Inc.",
    "class": "INDUSTRY"
  },
  "collaborators": [
    "Premier Research"
  ],
  "responsible_party_type": "SPONSOR",
  "enrollment": {
    "count": 131,
    "type": "ACTUAL"
  },
  "primary_completion_date": "2017-03-31",
  "primary_completion_date_type": "ACTUAL",
  "primary_completion_date_precision": "day",
  "days_to_primary_completion": -3554,
  "results_due_date": "2018-03-31",
  "certification_extension": {
    "first_submitted": null,
    "first_posted": null,
    "extended_due_date": null,
    "active": false
  },
  "effective_results_due_date": "2018-03-31",
  "days_until_results_due": -3189,
  "overdue_days": 3189,
  "results_status": "not_submitted",
  "has_results": false,
  "results_waived": false,
  "results_first_submit_date": null,
  "results_first_post_date": null,
  "last_update_post_date": "2021-11-23",
  "status_verified_date": "2021-11",
  "fdaaa801_violation": true,
  "violation_events": [
    {
      "type": "VIOLATION_IDENTIFIED",
      "description": "Failure to Submit. The entry for this clinical trial was not complete at the time of submission, as required by law. This may or may not have any bearing on the accuracy of the information in the entry.",
      "issued_date": "2026-10-19",
      "posted_date": "2026-11-02",
      "release_date": "2021-11-22",
      "creation_date": "2026-10-30"
    }
  ],
  "fda_regulated_drug": null,
  "fda_regulated_device": null,
  "delay_risk_score": 100,
  "delay_risk_band": "critical",
  "delay_risk": {
    "delay_risk_score": 100,
    "delay_risk_band": "critical",
    "components": {
      "deadline_points": {
        "points": 70,
        "basis": "results overdue by 3189 day(s)"
      },
      "phase_boost": {
        "points": 12,
        "phases": [
          "PHASE4"
        ],
        "reasons": [
          "phase PHASE4"
        ]
      },
      "violation_boost": {
        "points": 20,
        "fdaaa801_violation": true
      },
      "sponsor_class_boost": {
        "points": 8,
        "lead_sponsor_class": "INDUSTRY",
        "reasons": [
          "lead sponsor class INDUSTRY"
        ]
      },
      "enrollment_boost": {
        "points": 5,
        "enrollment_count": 131,
        "reasons": [
          "enrollment 131"
        ]
      },
      "raw_total": 115,
      "capped": true
    },
    "reasons": [
      "results overdue by 3189 day(s)",
      "phase PHASE4",
      "FDAAA 801 violation flagged",
      "lead sponsor class INDUSTRY",
      "enrollment 131"
    ]
  },
  "recommended_action": {
    "code": "ESCALATE",
    "summary": "Results overdue by 3189 day(s) past the 2018-03-31 deadline with no results posted — verify FDAAA 801 applicability and submission status."
  }
}
```

## 6. GET /v1/sponsor-risk?sponsor=Pfizer&limit=5 — sponsor compliance_risk_score

```bash
curl -s "$BASE_URL/v1/sponsor-risk?sponsor=Pfizer&limit=5"
```

Sponsor identity, summary, risk breakdown and evidence:

```json
{
  "sponsor": {
    "query": "Pfizer",
    "resolved_name": "Pfizer",
    "class": "INDUSTRY",
    "matched_names": [
      "Pfizer",
      "Seagen, a wholly owned subsidiary of Pfizer",
      "Array Biopharma, now a wholly owned subsidiary of Pfizer"
    ]
  },
  "summary": {
    "compliance_risk_score": 51,
    "risk_band": "medium",
    "action_required": {
      "code": "PLAN_ACTION",
      "priority": "P2",
      "summary": "Plan action: audit the overdue study set and set up recurring compliance monitoring.",
      "steps": [
        "Audit the overdue study list against internal submission records.",
        "Confirm none of the studies has an active certification/extension or a results waiver.",
        "Schedule a recurring check (weekly or monthly) with `as_of` pinned."
      ]
    },
    "closed_studies_total": 3050,
    "results_posted_count": 1846,
    "missing_results_total": 1204,
    "overdue_candidates_total": 1148,
    "not_yet_due_total": 56,
    "results_posting_rate": 0.6052,
    "overdue_rate": 0.3764,
    "scanned_studies": 300,
    "overdue_studies_scanned": 243,
    "overdue_studies_returned": 5,
    "results_waived_scanned": 0,
    "certification_or_extension_scanned": 2,
    "violation_flagged_studies_scanned": 0,
    "max_overdue_days_scanned": 3340,
    "delay_risk_band_counts": {
      "critical": 29,
      "high": 187,
      "medium": 27,
      "low": 0,
      "informational": 0
    },
    "highest_delay_risk_score": 93,
    "top_overdue_sponsor_names": [
      "Pfizer",
      "Seagen, a wholly owned subsidiary of Pfizer",
      "Array Biopharma, now a wholly owned subsidiary of Pfizer"
    ]
  },
  "risk": {
    "compliance_risk_score": 51,
    "risk_band": "medium",
    "components": {
      "overdue_exposure": {
        "points": 21,
        "overdue_candidates": 1148,
        "closed_studies_total": 3050,
        "ratio": 0.3764,
        "max_points": 55
      },
      "missing_results_ratio": {
        "points": 10,
        "missing_results_total": 1204,
        "closed_studies_total": 3050,
        "ratio": 0.3948,
        "max_points": 25
      },
      "overdue_severity": {
        "points": 20,
        "max_overdue_days_scanned": 3340,
        "basis": "max overdue days among the scanned missing-results studies"
      },
      "violation_signal": {
        "points": 0,
        "violation_flagged_studies_scanned": 0
      },
      "raw_total": 51,
      "capped": false
    },
    "reasons": [
      "1148 of 3050 closed interventional studies are past the 1-year results deadline (37.6%)",
      "1204 of 3050 closed studies have no posted results (39.5%)",
      "longest overdue study in the scanned sample is 3340 day(s) past its results deadline"
    ]
  }
}
```

Evidence (three upstream queries: closed total, missing-results scan, overdue count):

```json
{
  "sources_checked": [
    "https://clinicaltrials.gov/api/v2/studies"
  ],
  "source_name": "ClinicalTrials.gov API v2 (U.S. National Library of Medicine, public domain)",
  "as_of_date": "2026-12-23",
  "api_requests": 5,
  "cache_hits": 0,
  "queries": {
    "closed_total": {
      "filter_advanced": "AREA[StudyType]INTERVENTIONAL",
      "status_filter": [
        "COMPLETED",
        "TERMINATED",
        "WITHDRAWN"
      ],
      "total_count": 3050
    },
    "missing_results_scan": {
      "filter_advanced": "AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false AND AREA[PrimaryCompletionDate]RANGE[MIN,2026-12-23]",
      "status_filter": [
        "COMPLETED",
        "TERMINATED",
        "WITHDRAWN"
      ],
      "sort": "PrimaryCompletionDate:desc",
      "pages_fetched": 3,
      "upstream_total_count": 1204,
      "studies_scanned": 300,
      "truncated": true
    },
    "overdue_candidates_count": {
      "filter_advanced": "AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false AND AREA[PrimaryCompletionDate]RANGE[MIN,2025-12-23]",
      "status_filter": [
        "COMPLETED",
        "TERMINATED",
        "WITHDRAWN"
      ],
      "total_count": 1148
    }
  },
  "scoring_model": "v1.0"
}
```

Top overdue studies for the sponsor:

| score | band | nct | status | phase | pcd | overdue_days | enrollment | title |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 93 | critical | NCT01938144 | WITHDRAWN | PHASE3 | 2016-11 | 3310 | 0 (ACTUAL) | Evaluation of the Efficacy and Safety of Two Ibuprofen Combination Products for the Treatment of the Common Cold and Flu |
| 93 | critical | NCT02929576 | WITHDRAWN | PHASE3 | 2019-04 | 2428 | 0 (ACTUAL) | Efficacy and Safety Study of Enzalutamide in Combination With Paclitaxel Chemotherapy or as Monotherapy Versus Placebo W |
| 93 | critical | NCT02947334 | WITHDRAWN | PHASE3 | 2019-05-03 | 2425 | 0 (ACTUAL) | Efficacy And Safety Of Bococizumab For Lipid Lowering In Asian Hypercholesterolemia Subjects |
| 92 | critical | NCT03803371 | COMPLETED | PHASE4 | 2019-06-28 | 2369 | 60 (ACTUAL) | Bioequivalence Study of Tramadol Hydrochloride /Paracetamol Tablets Versus Ultracet Tablets |
| 90 | critical | NCT03794154 | WITHDRAWN | PHASE4 | 2020-06-05 | 2027 | 0 (ACTUAL) | A Study Of Duloxetine Hydrochloride Hard Gelatinous Capsule Compared To Cymbalta Under Fed Conditions |

Full record of the sponsor's highest-risk overdue study:

```json
{
  "nct_id": "NCT01938144",
  "brief_title": "Evaluation of the Efficacy and Safety of Two Ibuprofen Combination Products for the Treatment of the Common Cold and Flu in Latin America",
  "official_title": "Three-day Clinical Evaluation Of The Efficacy And Safety Of Two Ibuprofen Combination Products For The Symptomatic Treatment Of The Common Cold And Flu: A Multicenter Study",
  "acronym": null,
  "nct_url": "https://clinicaltrials.gov/study/NCT01938144",
  "overall_status": "WITHDRAWN",
  "why_stopped": null,
  "study_type": "INTERVENTIONAL",
  "phases": [
    "PHASE3"
  ],
  "conditions": [
    "Common Cold"
  ],
  "interventions": [
    "Advil Congestion Relief",
    "Advil Allergy and Congestion Relief",
    "Paracetamol"
  ],
  "lead_sponsor": {
    "name": "Pfizer",
    "class": "INDUSTRY"
  },
  "collaborators": [],
  "responsible_party_type": "SPONSOR",
  "enrollment": {
    "count": 0,
    "type": "ACTUAL"
  },
  "primary_completion_date": "2016-11",
  "primary_completion_date_type": "ESTIMATED",
  "primary_completion_date_precision": "month",
  "days_to_primary_completion": -3675,
  "results_due_date": "2017-11-30",
  "certification_extension": {
    "first_submitted": null,
    "first_posted": null,
    "extended_due_date": null,
    "active": false
  },
  "effective_results_due_date": "2017-11-30",
  "days_until_results_due": -3310,
  "overdue_days": 3310,
  "results_status": "not_submitted",
  "has_results": false,
  "results_waived": false,
  "results_first_submit_date": null,
  "results_first_post_date": null,
  "last_update_post_date": "2015-10-14",
  "status_verified_date": "2015-10",
  "fdaaa801_violation": false,
  "violation_events": [],
  "fda_regulated_drug": null,
  "fda_regulated_device": null,
  "delay_risk_score": 93,
  "delay_risk_band": "critical",
  "delay_risk": {
    "delay_risk_score": 93,
    "delay_risk_band": "critical",
    "components": {
      "deadline_points": {
        "points": 70,
        "basis": "results overdue by 3310 day(s)"
      },
      "phase_boost": {
        "points": 15,
        "phases": [
          "PHASE3"
        ],
        "reasons": [
          "phase PHASE3"
        ]
      },
      "violation_boost": {
        "points": 0,
        "fdaaa801_violation": false
      },
      "sponsor_class_boost": {
        "points": 8,
        "lead_sponsor_class": "INDUSTRY",
        "reasons": [
          "lead sponsor class INDUSTRY"
        ]
      },
      "enrollment_boost": {
        "points": 0,
        "enrollment_count": 0,
        "reasons": []
      },
      "raw_total": 93,
      "capped": false
    },
    "reasons": [
      "results overdue by 3310 day(s)",
      "phase PHASE3",
      "lead sponsor class INDUSTRY"
    ]
  },
  "recommended_action": {
    "code": "ESCALATE",
    "summary": "Results overdue by 3310 day(s) past the 2017-11-30 deadline with no results posted — verify FDAAA 801 applicability and submission status."
  }
}
```

## 7. GET /v1/sponsor-risk?sponsor=Mayo%20Clinic&limit=3 — a non-industry sponsor

```json
{
  "sponsor": {
    "query": "Mayo Clinic",
    "resolved_name": "Mayo Clinic",
    "class": "OTHER",
    "matched_names": [
      "Mayo Clinic"
    ]
  },
  "summary": {
    "compliance_risk_score": 69,
    "risk_band": "high",
    "action_required": {
      "code": "REVIEW_NOW",
      "priority": "P1",
      "summary": "Review now: assign an owner to the overdue studies and confirm certification/extension status.",
      "steps": [
        "Review the highest `delay_risk_score` studies first (Phase 3/4, FDA-regulated, large enrollment).",
        "Verify whether results are submitted/in QC and whether a certification or extension is active.",
        "Set an internal tickler for each `effective_results_due_date`.",
        "Re-run this endpoint weekly to confirm the overdue set is shrinking."
      ]
    },
    "closed_studies_total": 1906,
    "results_posted_count": 715,
    "missing_results_total": 1191,
    "overdue_candidates_total": 1135,
    "not_yet_due_total": 56,
    "results_posting_rate": 0.3751,
    "overdue_rate": 0.5955,
    "scanned_studies": 200,
    "overdue_studies_scanned": 144,
    "overdue_studies_returned": 3,
    "results_waived_scanned": 0,
    "certification_or_extension_scanned": 0,
    "violation_flagged_studies_scanned": 0,
    "max_overdue_days_scanned": 741,
    "delay_risk_band_counts": {
      "critical": 0,
      "high": 80,
      "medium": 51,
      "low": 13,
      "informational": 0
    },
    "highest_delay_risk_score": 77,
    "top_overdue_sponsor_names": [
      "Mayo Clinic"
    ]
  },
  "risk": {
    "compliance_risk_score": 69,
    "risk_band": "high",
    "components": {
      "overdue_exposure": {
        "points": 33,
        "overdue_candidates": 1135,
        "closed_studies_total": 1906,
        "ratio": 0.5955,
        "max_points": 55
      },
      "missing_results_ratio": {
        "points": 16,
        "missing_results_total": 1191,
        "closed_studies_total": 1906,
        "ratio": 0.6249,
        "max_points": 25
      },
      "overdue_severity": {
        "points": 20,
        "max_overdue_days_scanned": 741,
        "basis": "max overdue days among the scanned missing-results studies"
      },
      "violation_signal": {
        "points": 0,
        "violation_flagged_studies_scanned": 0
      },
      "raw_total": 69,
      "capped": false
    },
    "reasons": [
      "1135 of 1906 closed interventional studies are past the 1-year results deadline (59.5%)",
      "1191 of 1906 closed studies have no posted results (62.5%)",
      "longest overdue study in the scanned sample is 741 day(s) past its results deadline"
    ]
  }
}
```

## 8. GET /v1/upcoming-completions?days_ahead=90&limit=5 — D-day calendar

```bash
curl -s "$BASE_URL/v1/upcoming-completions?days_ahead=90&limit=5"
```

```json
{
  "summary": {
    "upcoming_completion_count": 300,
    "upcoming_completions_returned": 5,
    "upcoming_within_30_days": 300,
    "results_deadline_count": 296,
    "results_deadlines_returned": 5,
    "results_due_within_30_days": 296,
    "next_primary_completion_date": "2026-12-23",
    "next_primary_completion_days": 0,
    "next_results_deadline": "2026-12-23",
    "delay_risk_band_counts": {
      "critical": 0,
      "high": 11,
      "medium": 161,
      "low": 124,
      "informational": 0
    },
    "upcoming_completion_band_counts": {
      "critical": 0,
      "high": 0,
      "medium": 0,
      "low": 31,
      "informational": 269
    },
    "critical_count": 0,
    "high_or_above_count": 11,
    "phase_counts_upcoming": {
      "NA": 181,
      "PHASE2": 53,
      "PHASE1": 34,
      "PHASE3": 18,
      "PHASE4": 11,
      "EARLY_PHASE1": 3
    },
    "phase_counts_results_due": {
      "NA": 201,
      "PHASE1": 40,
      "PHASE3": 22,
      "PHASE2": 15,
      "PHASE4": 12,
      "EARLY_PHASE1": 6
    },
    "top_sponsors_upcoming": [
      {
        "sponsor_name": "Riphah International University",
        "sponsor_class": "OTHER",
        "upcoming_studies": 8,
        "next_primary_completion_date": "2026-12-24",
        "next_primary_completion_days": 1,
        "highest_delay_risk_score": 4
      },
      {
        "sponsor_name": "Brigham and Women's Hospital",
        "sponsor_class": "OTHER",
        "upcoming_studies": 4,
        "next_primary_completion_date": "2026-12-24",
        "next_primary_completion_days": 1,
        "highest_delay_risk_score": 10
      },
      {
        "sponsor_name": "Memorial Sloan Kettering Cancer Center",
        "sponsor_class": "OTHER",
        "upcoming_studies": 3,
        "next_primary_completion_date": "2026-12-23",
        "next_primary_completion_days": 0,
        "highest_delay_risk_score": 10
      },
      {
        "sponsor_name": "Fudan University",
        "sponsor_class": "OTHER",
        "upcoming_studies": 3,
        "next_primary_completion_date": "2026-12-28",
        "next_primary_completion_days": 5,
        "highest_delay_risk_score": 13
      },
      {
        "sponsor_name": "Hospices Civils de Lyon",
        "sponsor_class": "OTHER",
        "upcoming_studies": 2,
        "next_primary_completion_date": "2026-12-23",
        "next_primary_completion_days": 0,
        "highest_delay_risk_score": 7
      }
    ],
    "truncated": true
  },
  "evidence": {
    "sources_checked": [
      "https://clinicaltrials.gov/api/v2/studies"
    ],
    "source_name": "ClinicalTrials.gov API v2 (U.S. National Library of Medicine, public domain)",
    "as_of_date": "2026-12-23",
    "window": {
      "from": "2026-12-23",
      "to": "2027-03-23",
      "days_ahead": 90
    },
    "api_requests": 6,
    "cache_hits": 0,
    "completion_scan": {
      "filter_advanced": "AREA[StudyType]INTERVENTIONAL AND AREA[PrimaryCompletionDate]RANGE[2026-12-23,2027-03-23]",
      "status_filter": [
        "RECRUITING",
        "ACTIVE_NOT_RECRUITING",
        "ENROLLING_BY_INVITATION",
        "NOT_YET_RECRUITING"
      ],
      "sort": "PrimaryCompletionDate:asc",
      "pages_fetched": 3,
      "upstream_total": 10353,
      "studies_scanned": 300,
      "truncated": true
    },
    "results_deadline_scan": {
      "filter_advanced": "AREA[StudyType]INTERVENTIONAL AND AREA[HasResults]false AND AREA[PrimaryCompletionDate]RANGE[2025-12-23,2026-03-23]",
      "status_filter": [
        "COMPLETED",
        "TERMINATED",
        "WITHDRAWN"
      ],
      "sort": "PrimaryCompletionDate:asc",
      "pages_fetched": 3,
      "upstream_total": 4045,
      "studies_scanned": 300,
      "truncated": true
    },
    "scoring_model": "v1.0"
  }
}
```

Upcoming primary completions (D-day ascending):

| d_day | nct | status | phase | pcd | results_due | score | sponsor | title |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | NCT02838602 | RECRUITING | NA | 2026-12-23 | 2027-12-23 | 7 | Hospices Civils de Lyon | Randomized Carbon Ions vs Standard Radiotherapy for Radioresistant Tumors |
| 0 | NCT04427930 | ACTIVE_NOT_RECRUITING | PHASE3 | 2026-12-23 | 2027-12-23 | 28 | R-Bio | Follow-up Study for Participants of Jointstem Phase 3 Clinical Trial |
| 0 | NCT05147558 | ACTIVE_NOT_RECRUITING | PHASE2 | 2026-12-23 | 2027-12-23 | 10 | Memorial Sloan Kettering Cancer Center | A Study of Pembrolizumab With Lenvatinib in Women With Advanced Uterine Carcinosarcoma |
| 0 | NCT05692180 | ACTIVE_NOT_RECRUITING | PHASE3 | 2026-12-23 | 2027-12-23 | 25 | AstraZeneca | A Multicentre, Randomised, Double-blind, Parallel Group, Placebo-controlled, Time-to-first Asthma Exacerbation Phase III |
| 0 | NCT05849298 | ACTIVE_NOT_RECRUITING | PHASE2 | 2026-12-23 | 2027-12-23 | 18 | Novartis Pharmaceuticals | A Phase II Study of AAA617 Alone and AAA617 in Combination With ARPI in Patients With PSMA PET Scan Positive CRPC |

Full record of the first upcoming completion:

```json
{
  "nct_id": "NCT02838602",
  "brief_title": "Randomized Carbon Ions vs Standard Radiotherapy for Radioresistant Tumors",
  "official_title": "Transnational Randomized Study Comparing Carbon Ions Therapy Versus Conventional Radiotherapy - Including Protontherapy - for the Treatment of Radioresistant Tumors",
  "acronym": "ETOILE",
  "nct_url": "https://clinicaltrials.gov/study/NCT02838602",
  "overall_status": "RECRUITING",
  "why_stopped": null,
  "study_type": "INTERVENTIONAL",
  "phases": [
    "NA"
  ],
  "conditions": [
    "Malignant Tumors as Chordoma, Adenoid Cystic Carcinoma and Sarcoma"
  ],
  "interventions": [
    "Carbon ions therapy",
    "Advanced external radiotherapy by Xrays or protons"
  ],
  "lead_sponsor": {
    "name": "Hospices Civils de Lyon",
    "class": "OTHER"
  },
  "collaborators": [],
  "responsible_party_type": "SPONSOR",
  "enrollment": {
    "count": 250,
    "type": "ESTIMATED"
  },
  "primary_completion_date": "2026-12-23",
  "primary_completion_date_type": "ESTIMATED",
  "primary_completion_date_precision": "day",
  "days_to_primary_completion": 0,
  "results_due_date": "2027-12-23",
  "certification_extension": {
    "first_submitted": null,
    "first_posted": null,
    "extended_due_date": null,
    "active": false
  },
  "effective_results_due_date": "2027-12-23",
  "days_until_results_due": 365,
  "overdue_days": 0,
  "results_status": "not_submitted",
  "has_results": false,
  "results_waived": false,
  "results_first_submit_date": null,
  "results_first_post_date": null,
  "last_update_post_date": "2021-09-02",
  "status_verified_date": "2021-09",
  "fdaaa801_violation": false,
  "violation_events": [],
  "fda_regulated_drug": false,
  "fda_regulated_device": false,
  "delay_risk_score": 7,
  "delay_risk_band": "informational",
  "delay_risk": {
    "delay_risk_score": 7,
    "delay_risk_band": "informational",
    "components": {
      "deadline_points": {
        "points": 0,
        "basis": "results deadline in 365 day(s) (over 90 days out)"
      },
      "phase_boost": {
        "points": 2,
        "phases": [
          "NA"
        ],
        "reasons": [
          "phase NA"
        ]
      },
      "violation_boost": {
        "points": 0,
        "fdaaa801_violation": false
      },
      "sponsor_class_boost": {
        "points": 0,
        "lead_sponsor_class": "OTHER",
        "reasons": []
      },
      "enrollment_boost": {
        "points": 5,
        "enrollment_count": 250,
        "reasons": [
          "enrollment 250"
        ]
      },
      "raw_total": 7,
      "capped": false
    },
    "reasons": [
      "results deadline in 365 day(s) (over 90 days out)",
      "phase NA",
      "enrollment 250"
    ]
  },
  "recommended_action": {
    "code": "TRACK",
    "summary": "Results deadline in 365 day(s) (2027-12-23) with no results posted — confirm the sponsor is preparing the submission."
  }
}
```

Results deadlines due (closed studies without results, 1-year FDAAA 801 deadline in the window):

| days_left | due_date | score | band | nct | phase | pcd | sponsor | title |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 2026-12-23 | 66 | high | NCT04636814 | PHASE3 | 2025-12-23 | Chiesi Farmaceutici S.p.A. | A 52-week, Placebo- and Active- Controlled (Roflumilast, Daliresp® 500µg) Study to Evaluate the Efficacy and Safety of T |
| 1 | 2026-12-24 | 66 | high | NCT06291857 | PHASE3 | 2025-12-24 | Novavax | A Study to Evaluate the Safety and Immunogenicity of COVID-19 Vaccine and Influenza Combination Vaccine |
| 2 | 2026-12-25 | 63 | high | NCT06639295 | PHASE3 | 2025-12-25 | Sunshine Guojian Pharmaceutical (Shanghai) Co., Ltd. | A Study to Evaluate 611 in Patients With Chronic Rhinosinusitis With Nasal Polyps |
| 2 | 2026-12-25 | 63 | high | NCT07222059 | PHASE3 | 2025-12-25 | Sanofi Pasteur, a Sanofi Company | Phase 3 Single Arm, Open Study on vYF in Adults |
| 6 | 2026-12-29 | 63 | high | NCT06422507 | PHASE3 | 2025-12-29 | Bayer | A Study to Learn More About How Well 8 Milligram Aflibercept Works and How Safe it is in Chinese Participants With Diabe |

Full record of the top results deadline:

```json
{
  "nct_id": "NCT04636814",
  "brief_title": "A 52-week, Placebo- and Active- Controlled (Roflumilast, Daliresp® 500µg) Study to Evaluate the Efficacy and Safety of Two Doses of CHF6001 DPI (Tanimilast) as add-on to Maintenance Triple Therapy in Subjects With COPD and Chronic Bronchitis. (PILLAR)",
  "official_title": "A 52-week, Randomized, Double-blind, Double-dummy, Placebo- and Active- Controlled (Roflumilast, Daliresp® 500µg), Parallel Group, Study to Evaluate the Efficacy and Safety of Two Doses of CHF6001 DPI add-on to Maintenance Triple Therapy in Subjects With Chronic Obstructive Pulmonary Disease (COPD) and Chronic Bronchitis.",
  "acronym": "PILLAR",
  "nct_url": "https://clinicaltrials.gov/study/NCT04636814",
  "overall_status": "TERMINATED",
  "why_stopped": "Strategic decision by Sponsor; not due to safety reasons",
  "study_type": "INTERVENTIONAL",
  "phases": [
    "PHASE3"
  ],
  "conditions": [
    "Chronic Obstructive Pulmonary Disease"
  ],
  "interventions": [
    "CHF6001 1600µg",
    "CHF6001 3200µg",
    "Placebo",
    "Roflumilast"
  ],
  "lead_sponsor": {
    "name": "Chiesi Farmaceutici S.p.A.",
    "class": "INDUSTRY"
  },
  "collaborators": [],
  "responsible_party_type": "SPONSOR",
  "enrollment": {
    "count": 3973,
    "type": "ACTUAL"
  },
  "primary_completion_date": "2025-12-23",
  "primary_completion_date_type": "ACTUAL",
  "primary_completion_date_precision": "day",
  "days_to_primary_completion": -365,
  "results_due_date": "2026-12-23",
  "certification_extension": {
    "first_submitted": null,
    "first_posted": null,
    "extended_due_date": null,
    "active": false
  },
  "effective_results_due_date": "2026-12-23",
  "days_until_results_due": 0,
  "overdue_days": 0,
  "results_status": "not_submitted",
  "has_results": false,
  "results_waived": false,
  "results_first_submit_date": null,
  "results_first_post_date": null,
  "last_update_post_date": "2026-02-02",
  "status_verified_date": "2026-01",
  "fdaaa801_violation": false,
  "violation_events": [],
  "fda_regulated_drug": true,
  "fda_regulated_device": false,
  "delay_risk_score": 66,
  "delay_risk_band": "high",
  "delay_risk": {
    "delay_risk_score": 66,
    "delay_risk_band": "high",
    "components": {
      "deadline_points": {
        "points": 35,
        "basis": "results deadline in 0 day(s)"
      },
      "phase_boost": {
        "points": 15,
        "phases": [
          "PHASE3"
        ],
        "reasons": [
          "phase PHASE3"
        ]
      },
      "violation_boost": {
        "points": 0,
        "fdaaa801_violation": false
      },
      "sponsor_class_boost": {
        "points": 8,
        "lead_sponsor_class": "INDUSTRY",
        "reasons": [
          "lead sponsor class INDUSTRY"
        ]
      },
      "enrollment_boost": {
        "points": 8,
        "enrollment_count": 3973,
        "reasons": [
          "enrollment 3973"
        ]
      },
      "raw_total": 66,
      "capped": false
    },
    "reasons": [
      "results deadline in 0 day(s)",
      "phase PHASE3",
      "lead sponsor class INDUSTRY",
      "enrollment 3973"
    ]
  },
  "recommended_action": {
    "code": "INVESTIGATE",
    "summary": "Results deadline in 0 day(s) (2026-12-23) with no results posted — confirm the sponsor is preparing the submission."
  }
}
```

## 9. Error responses

`GET /v1/overdue-results?phase=PHASE9` (unknown phase token) → HTTP 422:

```json
{
  "detail": "Unknown phase value: 'PHASE9'. Allowed values: EARLY_PHASE1, PHASE1, PHASE2, PHASE3, PHASE4, NA."
}
```

`GET /v1/overdue-results?min_overdue_days=100&max_overdue_days=10` (max below min) → HTTP 422:

```json
{
  "detail": "max_overdue_days must be greater than or equal to min_overdue_days."
}
```

`GET /v1/overdue-results?sponsor_scope=all` (unknown scope) → HTTP 422:

```json
{
  "detail": "Unknown sponsor_scope value: 'all'. Allowed values: lead, any."
}
```

`GET /v1/upcoming-completions?days_ahead=400` (out of range) → HTTP 422:

```json
{
  "detail": [
    {
      "type": "less_than_equal",
      "loc": [
        "query",
        "days_ahead"
      ],
      "msg": "Input should be less than or equal to 365",
      "input": "400",
      "ctx": {
        "le": 365
      }
    }
  ]
}
```

Validation failures return HTTP **422** (`detail` string or Pydantic error list); when `RAPIDAPI_PROXY_SECRET` is configured, a missing/invalid `X-RapidAPI-Proxy-Secret` returns **401**; if the ClinicalTrials.gov API is unavailable (HTTP 5xx/429 after retries) the API returns **503**; a query the ClinicalTrials.gov API rejects (HTTP 400) is surfaced as **422**.

## 10. Reproduce

```bash
cd monetization_2500/rapidapi-07-clinical-trials-radar
python3 -m pytest -q                  # mocked + live tests
python3 -m pytest -q -m 'not live'    # mocked only (offline)
uvicorn app.main:app --reload --port 8000
curl -s http://127.0.0.1:8000/health
curl -s "http://127.0.0.1:8000/v1/overdue-results?limit=5"
curl -s "http://127.0.0.1:8000/v1/sponsor-risk?sponsor=Pfizer"
curl -s "http://127.0.0.1:8000/v1/upcoming-completions?days_ahead=90&limit=5"
python3 scripts/build_docs.py        # docs/openapi.json + docs/SAMPLE_OUTPUT.md 재생성
python3 scripts/capture_fixtures.py  # tests/fixtures 재캡처 (선택)
```
