"""
services/nutrition_service.py
=============================

Deterministic energy + macronutrient prescription, then the micronutrient
derivation engine. No LLM involved: this is the arithmetic backbone that the
Clinical Analyst agent treats as authoritative.

Pipeline
--------
    BMR  (Mifflin-St Jeor, or ICMR/WHO-FAO-UNU Schofield)
      -> TDEE (x physical activity level)
      -> disease-adjusted energy
      -> macro split (ICMR-NIN acceptable ranges, disease-adjusted)
      -> micronutrient derivation (see micronutrient_models.py)
"""
from __future__ import annotations

from typing import Any

from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services.nutrient_reference import (
    build_micronutrient_targets_with_provenance,
    build_person_spec,
    carbohydrate_quality_guidance,
)
from backend.services.micronutrient_models import REMOVED_NUTRIENTS
from backend.utils.helpers import calculate_bmr, calculate_tdee


# -- Protein: ICMR-NIN 2020 -------------------------------------------------
# "the RDA for protein is 0.83 g/kg/day ... For people consuming cereal-based
# diet with low quality protein, the protein requirements are 1 g/kg per day"
PROTEIN_G_PER_KG_MIXED = 0.83
PROTEIN_G_PER_KG_CEREAL_BASED = 1.00


# -- Disease-aware adjustments ----------------------------------------------
# Energy and macro-split changes only. Micronutrient adjustments now live with
# their nutrient in micronutrient_models.py, next to the citation that
# justifies them, instead of being scattered here.
DISEASE_ADJUSTMENTS: dict[str, dict] = {
    "type-2 diabetes":        {"carbs_pct": 0.45, "protein_pct": 0.20},
    "type-1 diabetes":        {"carbs_pct": 0.45, "protein_pct": 0.20},
    "prediabetes":            {"carbs_pct": 0.48, "protein_pct": 0.20},
    "pcos":                   {"carbs_pct": 0.45, "protein_pct": 0.20},
    "pcod":                   {"carbs_pct": 0.45, "protein_pct": 0.20},
    "insulin resistance":     {"carbs_pct": 0.45, "protein_pct": 0.20},
    "chronic kidney disease": {"protein_g_per_kg": 0.60},
    "hypothyroidism":         {"calories_deficit": 200},
    "hyperthyroidism":        {"calories_surplus": 300},
    "obesity":                {"calories_deficit": 500, "protein_pct": 0.22},
    "overweight":             {"calories_deficit": 300, "protein_pct": 0.20},
    "underweight":            {"calories_surplus": 500},
    "high cholesterol":       {"fat_pct": 0.22},
    "high triglycerides":     {"carbs_pct": 0.48, "fat_pct": 0.25},
    "fatty liver":            {"calories_deficit": 400, "carbs_pct": 0.45},
    "nafld":                  {"calories_deficit": 400, "carbs_pct": 0.45},
}

#: Never prescribe below this. A plan under these figures is a medical
#: intervention, not a diet plan, and must not be produced automatically.
ABSOLUTE_MINIMUM_KCAL = {"male": 1500.0, "female": 1200.0, "other": 1300.0}


MEDICATION_NOTES: dict[str, str] = {
    "metformin": "Metformin can reduce vitamin B12 absorption over time. "
                 "Ask your doctor about periodic B12 testing.",
    "warfarin":  "Keep vitamin K intake CONSISTENT day to day (spinach, "
                 "methi, cabbage). Sudden changes affect your INR. Do not "
                 "simply avoid these foods.",
    "acitrom":   "Keep vitamin K intake consistent day to day and do not "
                 "change green-leafy intake without INR monitoring.",
    "statin":    "Avoid grapefruit. Report unexplained muscle pain to your "
                 "doctor.",
    "atorvastatin": "Avoid grapefruit. Report unexplained muscle pain.",
    "lisinopril": "ACE inhibitors can raise blood potassium. Avoid potassium "
                  "salt substitutes unless your doctor approves.",
    "telmisartan": "ARBs can raise blood potassium. Avoid potassium salt "
                   "substitutes unless your doctor approves.",
    "levothyroxine": "Take on an empty stomach and keep calcium, iron and "
                     "soya at least 4 hours away from the dose.",
    "thyronorm": "Take on an empty stomach and keep calcium, iron and soya at "
                 "least 4 hours away from the dose.",
    "insulin":   "Do not skip or delay meals after an insulin dose without "
                 "your doctor's guidance.",
    "glimepiride": "Skipping meals on a sulfonylurea raises hypoglycaemia "
                   "risk.",
    "spironolactone": "This is a potassium-sparing diuretic; avoid potassium "
                      "supplements and salt substitutes.",
}


def compute_baseline_nutrients(
    profile: HealthProfile,
    preferences: PreferenceProfile | None = None,
) -> dict[str, Any]:
    """
    Full deterministic nutrient prescription for one person.

    Returns a flat, JSON-serialisable dict containing the energy prescription,
    macro targets, every derivable micronutrient target, and the provenance of
    each number.
    """
    gender = str(getattr(profile.gender, "value", profile.gender)).lower()
    activity = str(getattr(profile.activity_level, "value",
                           profile.activity_level))

    # -- 1. Energy ----------------------------------------------------------
    if getattr(profile, "bmr_equation", "mifflin_st_jeor") == "icmr_nin_who_fao_unu":
        bmr = _icmr_who_fao_unu_bmr(profile)
        bmr_source = ("WHO/FAO/UNU (Schofield) equations with the ICMR-NIN "
                      "2020 downward correction for Indian body composition")
    else:
        bmr = calculate_bmr(profile.weight_kg, profile.height_cm, profile.age,
                            gender)
        bmr_source = "Mifflin-St Jeor equation"

    tdee = calculate_tdee(bmr, activity)
    calories = tdee

    # -- 2. Macro split -----------------------------------------------------
    # ICMR-NIN acceptable ranges: carbohydrate 55-60%, protein 15-20%,
    # fat 20-25% of energy for a mixed Indian diet.
    carbs_pct, protein_pct, fat_pct = 0.57, 0.17, 0.26
    protein_g_per_kg: float | None = None

    disease_notes: list[str] = []
    diseases_lower = [d.lower() for d in profile.diseases]

    # -- Goal-aware adjustment ---------------------------------------------
    goal = str(getattr(profile, "goal", "maintain_weight") or "maintain_weight").lower()
    goal_notes: list[str] = []
    if "lose" in goal:
        deficit = min(500.0, max(300.0, round(tdee * 0.18)))
        calories -= deficit
        protein_pct = max(protein_pct, 0.20)
        goal_notes.append(f"Calorie deficit of {round(deficit)} kcal/day applied for sustainable weight loss.")
    elif "gain_muscle" in goal or "gain_weight" in goal:
        surplus = 350.0
        calories += surplus
        protein_pct = max(protein_pct, 0.20)
        goal_notes.append(f"Calorie surplus of {round(surplus)} kcal/day applied for healthy muscle/weight gain.")
    else:
        goal_notes.append("Target calories aligned with daily TDEE for weight maintenance.")

    for disease, adj in DISEASE_ADJUSTMENTS.items():
        if not any(disease in d for d in diseases_lower):
            continue
        if "carbs_pct" in adj:
            carbs_pct = adj["carbs_pct"]
        if "protein_pct" in adj:
            protein_pct = adj["protein_pct"]
        if "fat_pct" in adj:
            fat_pct = adj["fat_pct"]
        if "protein_g_per_kg" in adj:
            protein_g_per_kg = adj["protein_g_per_kg"]
        if "calories_deficit" in adj:
            calories -= adj["calories_deficit"]
        if "calories_surplus" in adj:
            calories += adj["calories_surplus"]
        disease_notes.append(f"Energy and macro adjustments applied for {disease}.")

    floor = ABSOLUTE_MINIMUM_KCAL.get(gender, 1300.0)
    if calories < floor:
        disease_notes.append(
            f"Calculated energy fell below {floor:.0f} kcal, the lowest level "
            "that can reliably supply micronutrients from food. Raised to that "
            "floor. A lower intake needs medical supervision."
        )
        calories = floor

    # Protein, in grams
    if protein_g_per_kg is not None:
        protein_g = protein_g_per_kg * profile.weight_kg
        disease_notes.append(
            f"Protein set to {protein_g_per_kg} g/kg body weight on renal "
            "grounds. This must be confirmed by your nephrologist -- both too "
            "much and too little protein are harmful in kidney disease."
        )
    else:
        protein_g = (calories * protein_pct) / 4
        # ICMR floor: cereal-based Indian diets need 1.0 g/kg because of lower
        # protein quality; mixed diets need 0.83 g/kg.
        diet_type = "vegetarian"
        if preferences is not None:
            diet_type = str(getattr(preferences.dietary_preference, "value",
                                    preferences.dietary_preference))
        per_kg_floor = (
            PROTEIN_G_PER_KG_CEREAL_BASED
            if diet_type in ("vegetarian", "vegan")
            else PROTEIN_G_PER_KG_MIXED
        )
        protein_floor_g = per_kg_floor * profile.weight_kg
        if protein_g < protein_floor_g:
            protein_g = protein_floor_g
            disease_notes.append(
                f"Protein raised to the ICMR-NIN floor of {per_kg_floor} g/kg "
                f"body weight ({protein_floor_g:.0f} g/day)."
            )

    # Recompute the remaining split around the protein figure so the macros
    # still add up to the energy prescription.
    protein_kcal = protein_g * 4
    remaining_kcal = max(calories - protein_kcal, 0)
    cf_total = carbs_pct + fat_pct
    carbs_g = (remaining_kcal * (carbs_pct / cf_total)) / 4
    fat_g = (remaining_kcal * (fat_pct / cf_total)) / 9

    # -- 3. Micronutrients --------------------------------------------------
    micro_targets, provenance = build_micronutrient_targets_with_provenance(
        profile,
        energy_kcal=calories,
        protein_g=protein_g,
        fat_g=fat_g,
        preferences=preferences,
    )

    # -- 4. Medication notes ------------------------------------------------
    meds_lower = " ".join(profile.medications).lower()
    medication_notes = [
        note for keyword, note in MEDICATION_NOTES.items()
        if keyword in meds_lower
    ]

    # -- 5. Lifestyle notes -------------------------------------------------
    lifestyle_notes: list[str] = []
    smoking = str(getattr(profile.addictions.smoking, "value",
                          profile.addictions.smoking))
    alcohol = str(getattr(profile.addictions.alcohol, "value",
                          profile.addictions.alcohol))
    tobacco = str(getattr(profile.addictions.tobacco, "value",
                          profile.addictions.tobacco))
    if smoking != "never":
        lifestyle_notes.append(
            "Smoking raises vitamin C requirement by about 35 mg/day and this "
            "has been added to your target. No dietary change offsets the "
            "other risks of smoking."
        )
    if tobacco != "never":
        lifestyle_notes.append(
            "Chewing tobacco is a leading cause of oral cancer in India and "
            "also interferes with iron and vitamin C status."
        )
    if alcohol in ("weekly", "daily"):
        lifestyle_notes.append(
            "Regular alcohol impairs absorption of folate, thiamin, B12 and "
            "magnesium, and adds energy without nutrients."
        )

    spec = build_person_spec(
        profile, energy_kcal=calories, protein_g=protein_g, fat_g=fat_g,
        preferences=preferences,
    )

    daily_targets: dict[str, Any] = {
        "calories": round(calories, 1),
        "protein_g": round(protein_g, 1),
        "carbs_g": round(carbs_g, 1),
        "fat_g": round(fat_g, 1),
    }
    daily_targets.update(micro_targets)

    # Legacy alias: several callers and the LLM schema still use `b12_mcg`.
    if "vitamin_b12_mcg" in daily_targets:
        daily_targets["b12_mcg"] = daily_targets["vitamin_b12_mcg"]

    bmi_val = round(spec.bmi, 1)
    if bmi_val < 18.5:
        asian_cat, who_cat = "Underweight", "Underweight"
    elif bmi_val < 23.0:
        asian_cat, who_cat = "Healthy", "Healthy"
    elif bmi_val < 25.0:
        asian_cat, who_cat = "Overweight", "Healthy"
    elif bmi_val < 30.0:
        asian_cat, who_cat = "Obese", "Overweight"
    else:
        asian_cat, who_cat = "Obese", "Obese"

    return {
        "bmr": round(bmr, 1),
        "tdee": round(tdee, 1),
        "bmr_equation": bmr_source,
        "bmi": bmi_val,
        "bmi_classification": {
            "bmi": bmi_val,
            "asian_indian_category": asian_cat,
            "who_international_category": who_cat,
            "cutoffs": "Asian-Indian cutoffs: Underweight (<18.5), Healthy (18.5–22.9), Overweight (23.0–24.9), Obese (≥25.0). WHO international: Healthy (18.5–24.9).",
            "explanation": "Health and metabolic risk increases at a lower BMI in South Asian populations compared to global benchmarks.",
        },
        "goal": goal,
        "goal_notes": goal_notes,
        "is_estimate": True,
        "disclaimer": "All targets are scientific estimates calculated for your body profile and goal, not medical prescriptions.",
        "daily_targets": daily_targets,
        "derivations": provenance,
        "macro_split": {
            "protein_pct": round(protein_kcal / max(calories, 1) * 100, 1),
            "carbs_pct": round(carbs_g * 4 / max(calories, 1) * 100, 1),
            "fat_pct": round(fat_g * 9 / max(calories, 1) * 100, 1),
        },
        "carbohydrate_quality": carbohydrate_quality_guidance(spec),
        "removed_nutrients": REMOVED_NUTRIENTS,
        "disease_notes": disease_notes,
        "medication_interactions": medication_notes,
        "lifestyle_notes": lifestyle_notes,
    }


def _icmr_who_fao_unu_bmr(profile: HealthProfile) -> float:
    """
    WHO/FAO/UNU (Schofield) BMR equations with the ICMR-NIN 2020 correction.

    [ICMR2020]: "the comparison of BMR derived from FAO/WHO/UNU equations and
    BMR observed among Indians suggest that the equation can overestimate the
    BMR by 10-12% ... the present committee ... further reduced the BMR by
    another 5% for adults" (a 10% total reduction for adults). The correction
    is NOT applied to children, for whom the committee retained the
    FAO/WHO/UNU values unchanged.
    """
    weight = profile.weight_kg
    age = profile.age
    gender = str(getattr(profile.gender, "value", profile.gender)).lower()

    if gender == "male":
        if age < 18:
            raw = 17.686 * weight + 658.2
        elif age < 30:
            raw = 15.057 * weight + 692.2
        elif age < 60:
            raw = 11.472 * weight + 873.1
        else:
            raw = 11.711 * weight + 587.7
    else:
        if age < 18:
            raw = 13.384 * weight + 692.6
        elif age < 30:
            raw = 14.818 * weight + 486.6
        elif age < 60:
            raw = 8.126 * weight + 845.6
        else:
            raw = 9.082 * weight + 658.5

    return raw if age < 18 else raw * 0.90
