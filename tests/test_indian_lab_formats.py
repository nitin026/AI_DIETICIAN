"""
Lab report lines in the formats Indian labs print, with synthetic values.

Each case is a line the old parser misread (audit item 1.11): it took the first
number after the test name and ignored units, so qualifiers, years and
assay generations were read as results, and mmol/L or nmol/L values were
stored as if they were mg/dL or ng/mL. Expected values are worked out by hand
from the printed number and the standard conversion factor.
"""
from __future__ import annotations

import pytest

from backend.services.report_parser import (
    BiomarkerData, _extract_with_regex, _from_value_unit_pairs, biomarker_status, infer_conditions,
)

CASES = [
    # (line as printed, field, expected value in canonical units)
    ("Vitamin D (25-OH) : 18 ng/mL", "vitamin_d", 18.0),
    ("25-Hydroxy Vitamin D   45   nmol/L   75-250", "vitamin_d", 18.03),        # 45 / 2.496
    ("25 OH Vitamin D3, Serum   22.4   ng/mL", "vitamin_d", 22.4),
    ("TSH 3rd Generation   8.2   uIU/mL   0.35 - 5.50", "tsh", 8.2),
    ("TSH - Ultrasensitive : 2.15 µIU/mL", "tsh", 2.15),
    ("Thyroid Stimulating Hormone (TSH)   0.12   mIU/L", "tsh", 0.12),
    ("Fasting Blood Sugar (FBS)   132   mg/dL   70 - 100", "fbs", 132.0),
    ("Glucose Fasting (Plasma) 6.9 mmol/L", "fbs", 124.31),                     # 6.9 x 18.016
    ("Fasting Plasma Glucose : 25 mmol/L", "fbs", 450.4),
    ("HbA1c (HPLC)   7.4   %   < 5.7", "hba1c", 7.4),
    ("HbA1c 53 mmol/mol", "hba1c", 7.0),                                        # 0.0915 x 53 + 2.15
    ("Glycated Haemoglobin (HbA1c)   6.1 %", "hba1c", 6.1),
    ("Haemoglobin (Hb)   10.8   g/dL   12.0 - 15.0", "hemoglobin", 10.8),
    ("Hemoglobin 112 g/L", "hemoglobin", 11.2),
    ("eGFR (CKD-EPI 2021)   28   mL/min/1.73m2", "egfr", 28.0),
    ("Estimated GFR (MDRD)   54 mL/min", "egfr", 54.0),
    ("Serum Creatinine   1.6   mg/dL   0.7 - 1.3", "creatinine", 1.6),
    ("Creatinine 150 umol/L", "creatinine", 1.7),                                # 150 / 88.4
    ("Potassium (K+)   5.9   mmol/L", "potassium", 5.9),
    ("Serum Potassium 4.2 mEq/L", "potassium", 4.2),
    ("Vitamin B12   180   pg/mL   211 - 911", "vitamin_b12", 180.0),
    ("Vitamin B12 250 pmol/L", "vitamin_b12", 338.75),                          # 250 x 1.355
    ("Total Cholesterol 5.2 mmol/L", "cholesterol", 201.08),                    # 5.2 x 38.67
    ("Triglycerides 2.1 mmol/L", "triglycerides", 186.0),                       # 2.1 x 88.57
    ("SGPT (ALT)   64   U/L   < 41", "alt", 64.0),
]


@pytest.mark.parametrize("line, field, expected", CASES, ids=[c[0][:28] for c in CASES])
def test_indian_report_formats(line, field, expected):
    warnings: list[str] = []
    value = getattr(_extract_with_regex(line, warnings=warnings), field)
    assert value == pytest.approx(expected, abs=0.1), warnings


@pytest.mark.parametrize("line, field", [
    ("Fasting Blood Sugar 7.2", "fbs"),        # mmol/L or mg/dL? 7.2 mg/dL is not survivable
    ("Total Cholesterol 5.6", "cholesterol"),
])
def test_ambiguous_unitless_values_are_refused_not_guessed(line, field):
    warnings: list[str] = []
    assert getattr(_extract_with_regex(line, warnings=warnings), field) is None
    assert any("no unit" in w for w in warnings)


def test_model_output_goes_through_the_same_unit_rules():
    data = _from_value_unit_pairs({
        "vitamin_d": {"value": 45, "unit": "nmol/L"},
        "fbs": {"value": 7.0, "unit": "mmol/L"},
        "tsh": {"value": 8.2, "unit": "uIU/mL"},
    })
    assert data.vitamin_d == pytest.approx(18.03, abs=0.05)
    assert data.fbs == pytest.approx(126.1, abs=0.1)
    assert data.tsh == 8.2


def test_findings_are_not_diagnoses():
    findings = infer_conditions(BiomarkerData(fbs=130.0, tsh=6.0))
    assert not any(f in ("Type-2 Diabetes", "Hypothyroidism") for f in findings)
    assert any("needs confirmation" in f for f in findings)


@pytest.mark.parametrize("sex, pregnant, hb, status", [
    ("male", False, 12.5, "low"),        # WHO: men < 13
    ("female", False, 12.5, "normal"),   # non-pregnant women < 12
    ("female", True, 11.5, "normal"),    # pregnancy < 11
    ("female", True, 10.5, "low"),
])
def test_haemoglobin_threshold_depends_on_sex_and_pregnancy(sex, pregnant, hb, status):
    assert biomarker_status("hemoglobin", hb, sex=sex, pregnant=pregnant) == status


def test_low_tsh_is_reported():
    assert biomarker_status("tsh", 0.1) == "low"


def test_low_hb_warns_that_hba1c_may_mislead():
    findings = infer_conditions(BiomarkerData(hemoglobin=9.0, hba1c=6.2), sex="female")
    assert any("HbA1c can read falsely" in f for f in findings)
