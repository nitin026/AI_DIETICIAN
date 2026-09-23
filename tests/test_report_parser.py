"""
tests/test_report_parser.py
===========================

Regression tests for audit item 3: the lipid-panel regex inverted the clinical
conclusion.

The total-cholesterol pattern was `(?:total cholesterol|cholesterol)`. The bare
alternative matched "HDL Cholesterol", and Indian lab reports conventionally
print HDL and LDL before the total — so the first match won:

    HDL 38, LDL 155, Total 232   ->   cholesterol = 38.0, status "normal"

A patient with TC 232 / LDL 155 was told their cholesterol was fine. LDL, HDL,
eGFR, potassium and the transaminases had no patterns at all.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.services.report_parser import (
    _extract_with_regex,
    biomarker_status,
    implausible,
    infer_conditions,
)


def _parse(text: str):
    warnings: list[str] = []
    data = _extract_with_regex(text, warnings=warnings)
    return data.model_dump(), warnings


# ── The defect ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("report", [
    # HDL first — the ordering most Indian labs use, and the one that broke.
    "LIPID PROFILE\nHDL Cholesterol: 38 mg/dL\nLDL Cholesterol: 155 mg/dL\n"
    "Total Cholesterol: 232 mg/dL\nTriglycerides: 210 mg/dL",
    # LDL first.
    "LIPID PROFILE\nLDL Cholesterol: 155 mg/dL\nHDL Cholesterol: 38 mg/dL\n"
    "Total Cholesterol: 232 mg/dL\nTriglycerides: 210 mg/dL",
    # Total first.
    "LIPID PROFILE\nTotal Cholesterol: 232 mg/dL\nHDL Cholesterol: 38 mg/dL\n"
    "LDL Cholesterol: 155 mg/dL\nTriglycerides: 210 mg/dL",
    # Tabular, units in their own column.
    "Test           Result  Unit\nHDL Cholesterol   38   mg/dL\n"
    "LDL Cholesterol  155   mg/dL\nTotal Cholesterol 232  mg/dL\nTriglycerides 210 mg/dL",
    # With a non-HDL row, which contains a word-boundaried "hdl".
    "Total Cholesterol: 232\nHDL Cholesterol: 38\nLDL Cholesterol: 155\n"
    "Non-HDL Cholesterol: 194\nTriglycerides: 210",
])
def test_lipid_panel_assigns_each_fraction_correctly(report):
    values, _ = _parse(report)
    assert values["cholesterol"] == 232.0, "total cholesterol misread"
    assert values["ldl"] == 155.0, "LDL misread"
    assert values["hdl"] == 38.0, "HDL misread"
    assert values["triglycerides"] == 210.0


def test_the_original_failing_case_now_reports_high_cholesterol():
    values, _ = _parse(
        "LIPID PROFILE\nHDL Cholesterol: 38 mg/dL\nLDL Cholesterol: 155 mg/dL\n"
        "Total Cholesterol: 232 mg/dL\nTriglycerides: 210 mg/dL"
    )
    assert biomarker_status("cholesterol", values["cholesterol"]) == "high"
    assert biomarker_status("ldl", values["ldl"]) == "high"
    assert biomarker_status("hdl", values["hdl"]) == "low"


def test_non_hdl_is_not_stored_as_hdl():
    values, _ = _parse("Non-HDL Cholesterol: 194 mg/dL\nHDL Cholesterol: 38 mg/dL")
    assert values["hdl"] == 38.0
    assert values["non_hdl"] == 194.0


# ── Newly covered biomarkers ─────────────────────────────────────────────────

def test_renal_and_hepatic_markers_are_extracted():
    values, _ = _parse(
        "Serum Creatinine: 1.6 mg/dL\neGFR: 48 mL/min/1.73m2\n"
        "Potassium: 5.8 mmol/L\nSGPT (ALT): 72 U/L\nSGOT (AST): 65 U/L"
    )
    assert values["creatinine"] == 1.6
    assert values["egfr"] == 48.0
    assert values["potassium"] == 5.8
    assert values["alt"] == 72.0
    assert values["ast"] == 65.0


def test_reduced_kidney_function_is_inferred_from_egfr():
    from backend.services.report_parser import BiomarkerData

    conditions = infer_conditions(BiomarkerData(egfr=48.0, potassium=5.8, alt=72.0))
    assert "Reduced Kidney Function (eGFR < 60)" in conditions
    assert "Hyperkalaemia" in conditions
    assert "Raised Liver Enzymes" in conditions


def test_high_ldl_is_flagged_even_when_total_is_borderline():
    from backend.services.report_parser import BiomarkerData

    conditions = infer_conditions(BiomarkerData(cholesterol=198.0, ldl=142.0, hdl=36.0))
    assert "High LDL Cholesterol" in conditions
    assert "Low HDL Cholesterol" in conditions
    assert "High Cholesterol" not in conditions


def test_hba1c_line_is_not_read_as_haemoglobin():
    values, _ = _parse("HbA1c: 7.8 %\nHaemoglobin: 13.2 g/dL")
    assert values["hba1c"] == 7.8
    assert values["hemoglobin"] == 13.2


# ── Plausibility screen ──────────────────────────────────────────────────────

def test_implausible_values_are_rejected_with_a_warning():
    # 1730 would be a date or an id picked up from a neighbouring column.
    values, warnings = _parse("Total Cholesterol ..... 1730")
    assert values["cholesterol"] is None
    assert any("cholesterol" in w for w in warnings)


def test_total_below_hdl_is_impossible_and_dropped():
    # 58 is inside the plausible range for a total, so only the cross-check
    # between the fractions can catch it.
    values, warnings = _parse("HDL Cholesterol: 62 mg/dL\nCholesterol: 58 mg/dL")
    assert values["cholesterol"] is None
    assert values["hdl"] == 62.0
    assert any("below the HDL fraction" in w for w in warnings)


@pytest.mark.parametrize("field,value,expected", [
    ("hba1c", 7.8, False),
    ("hba1c", 96.0, True),
    ("hemoglobin", 13.2, False),
    ("hemoglobin", 1320.0, True),
    ("potassium", 4.2, False),
    ("potassium", 42.0, True),
])
def test_plausibility_ranges(field, value, expected):
    assert implausible(field, value) is expected


def test_a_clean_report_produces_no_warnings():
    values, warnings = _parse(
        "HbA1c: 7.8 %\nFasting Blood Sugar: 142 mg/dL\nTotal Cholesterol: 232 mg/dL\n"
        "HDL Cholesterol: 38 mg/dL\nLDL Cholesterol: 155 mg/dL\nTriglycerides: 210 mg/dL\n"
        "Serum Creatinine: 1.1 mg/dL\nHaemoglobin: 13.2 g/dL\nVitamin B12: 180 pg/mL\nTSH: 3.1 uIU/mL"
    )
    assert warnings == []
    assert values["hba1c"] == 7.8
    assert values["fbs"] == 142.0
    assert values["cholesterol"] == 232.0
