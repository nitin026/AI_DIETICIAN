"""
services/anthropometry.py
=========================

Body-size measures interpreted with Asian Indian cut-offs.

BMI alone under-reads risk in Indians, who carry more body and visceral fat at
the same BMI (the "thin-fat" phenotype, Yajnik). Waist circumference and
waist-to-height ratio were not collected anywhere in this app; they are the two
measures every Indian obesity and diabetes guideline adds to BMI.

Sources
-------
[Misra2009] Misra A, et al. Consensus statement for diagnosis of obesity,
    abdominal obesity and the metabolic syndrome for Asian Indians.
    J Assoc Physicians India 2009;57:163-70.
[Misra2025] Misra A, et al. Revised definition of obesity in Asian Indians
    living in India. Diabetes Metab Syndr 2025;19:102989.
[Mohan2005] Mohan V, et al. A simplified Indian Diabetes Risk Score for
    screening for undiagnosed diabetic subjects. J Assoc Physicians India
    2005;53:759-63.
"""
from __future__ import annotations

from typing import Any

from backend.services.conditions import (
    CAD, DYSLIPIDAEMIA, GLYCAEMIC, HIGH_TG, HYPERTENSION, NAFLD, PCOS, ConditionProfile,
)

#: [Misra2009] abdominal obesity in Asian Indians.
WAIST_CUTOFF_CM = {"male": 90.0, "female": 80.0}
#: [Misra2025] waist-to-height ratio above this marks central adiposity.
WHTR_CUTOFF = 0.5

#: Conditions [Misra2025] treats as obesity-related comorbidities for staging.
#: Kidney stones and osteoporosis are deliberately absent.
_OBESITY_COMORBIDITIES = GLYCAEMIC | {HYPERTENSION, DYSLIPIDAEMIA, HIGH_TG, NAFLD, CAD}


def asian_bmi_category(bmi: float) -> str:
    """[Misra2009]: overweight 23.0-24.9, obese >= 25."""
    if bmi < 18.5:
        return "Underweight"
    if bmi < 23.0:
        return "Healthy"
    if bmi < 25.0:
        return "Overweight"
    return "Obese"


def who_bmi_category(bmi: float) -> str:
    if bmi < 18.5:
        return "Underweight"
    if bmi < 25.0:
        return "Healthy"
    if bmi < 30.0:
        return "Overweight"
    return "Obese"


def _waist_cutoff(sex: str) -> float:
    if sex in WAIST_CUTOFF_CM:
        return WAIST_CUTOFF_CM[sex]
    # No published cut-off for "other"; the lower one is the safer screen.
    return WAIST_CUTOFF_CM["female"]


def assess(
    *,
    sex: str,
    age: int,
    height_cm: float,
    weight_kg: float,
    waist_cm: float | None,
    conditions: ConditionProfile,
) -> dict[str, Any]:
    """Asian Indian interpretation of BMI, waist and waist-to-height ratio."""
    bmi = weight_kg / ((height_cm / 100.0) ** 2)
    out: dict[str, Any] = {
        "bmi": round(bmi, 1),
        "asian_indian_category": asian_bmi_category(bmi),
        "who_international_category": who_bmi_category(bmi),
        "waist_cm": waist_cm,
        "waist_to_height_ratio": None,
        "abdominal_obesity": None,
        "obesity_stage": None,
        "notes": [],
        "citations": ["[Misra2009] JAPI 2009;57:163", "[Misra2025] Diabetes Metab Syndr 2025;19:102989"],
    }
    if age < 18:
        # Adult cut-offs do not apply; children need BMI-for-age centiles.
        out["asian_indian_category"] = out["who_international_category"] = None
        out["notes"].append(
            "Adult BMI and waist cut-offs do not apply under 18. Growth is judged "
            "on BMI-for-age charts (IAP 2015) by a paediatrician."
        )
        return out

    central = None
    if waist_cm:
        whtr = waist_cm / height_cm
        out["waist_to_height_ratio"] = round(whtr, 2)
        cutoff = _waist_cutoff(sex)
        central = waist_cm >= cutoff or whtr > WHTR_CUTOFF
        out["abdominal_obesity"] = central
        if central:
            out["notes"].append(
                f"Waist {waist_cm:.0f} cm (cut-off {cutoff:.0f} cm) / waist-to-height "
                f"{whtr:.2f} (cut-off {WHTR_CUTOFF}) indicates central fat, which "
                "raises diabetes and heart risk even at a normal BMI."
            )
    else:
        out["notes"].append(
            "Add your waist measurement (at the navel, breathing out) — for Indians "
            "it predicts diabetes and heart risk better than BMI alone."
        )

    if bmi > 23.0:
        comorbid = conditions.has_any(_OBESITY_COMORBIDITIES)
        if central and comorbid:
            out["obesity_stage"] = "stage_2"
            out["notes"].append(
                "Obesity stage 2 (Misra 2025): excess weight with central fat and an "
                "obesity-related condition. Discuss a structured weight-loss plan "
                "with your doctor."
            )
        elif central is None and comorbid:
            out["obesity_stage"] = "stage_1_or_2_unknown"
            out["notes"].append("Measure your waist to tell obesity stage 1 from stage 2.")
        else:
            out["obesity_stage"] = "stage_1"
    return out


# ── Indian Diabetes Risk Score ──────────────────────────────────────────────

_IDRS_ACTIVITY = {
    # [Mohan2005] physical activity points, mapped from this app's levels.
    "extra_active": 0,       # vigorous exercise or strenuous manual work
    "very_active": 0,
    "moderately_active": 10,
    "lightly_active": 20,
    "sedentary": 30,          # no exercise and sedentary work
}
_IDRS_FAMILY = {"none": 0, "one_parent": 10, "both_parents": 20}


def indian_diabetes_risk_score(
    *,
    age: int,
    sex: str,
    waist_cm: float | None,
    activity_level: str,
    family_history: str | None,
    conditions: ConditionProfile,
) -> dict[str, Any]:
    """
    The MDRF Indian Diabetes Risk Score [Mohan2005]: a validated screen for
    undiagnosed type 2 diabetes. Only meaningful for adults without diabetes;
    reported as incomplete, not guessed, when an input is missing.
    """
    result: dict[str, Any] = {
        "name": "Indian Diabetes Risk Score (MDRF)",
        "citation": "[Mohan2005] JAPI 2005;53:759-63",
        "applicable": True,
        "score": None,
        "risk": None,
        "missing": [],
        "components": {},
    }
    if age < 18 or conditions.has_any(GLYCAEMIC - {PCOS}):
        result["applicable"] = False
        result["reason"] = (
            "Screens adults for undiagnosed diabetes; not used once diabetes or "
            "prediabetes is known, or under 18."
        )
        return result

    components: dict[str, int] = {}
    components["age"] = 0 if age < 35 else 20 if age < 50 else 30
    components["physical_activity"] = _IDRS_ACTIVITY.get(activity_level, 30)
    if waist_cm:
        lo, hi = (90.0, 100.0) if sex == "male" else (80.0, 90.0)
        components["waist"] = 0 if waist_cm < lo else 10 if waist_cm < hi else 20
    else:
        result["missing"].append("waist_cm")
    if family_history in _IDRS_FAMILY:
        components["family_history"] = _IDRS_FAMILY[family_history]
    else:
        result["missing"].append("family_history_diabetes")

    result["components"] = components
    if result["missing"]:
        return result
    score = sum(components.values())
    result["score"] = score
    result["risk"] = "high" if score >= 60 else "moderate" if score >= 30 else "low"
    if score >= 60:
        result["advice"] = "High risk: ask your doctor for a fasting glucose or HbA1c test."
    return result
