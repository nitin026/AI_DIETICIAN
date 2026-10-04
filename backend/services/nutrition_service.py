"""
services/nutrition_service.py
=============================

Deterministic energy + macronutrient prescription, then the micronutrient
derivation engine. No LLM involved: this is the arithmetic backbone that the
Clinical Analyst agent treats as authoritative.

Pipeline
--------
    conditions        (free text -> canonical codes, services/conditions.py)
    BMR               (ICMR-NIN 2020: Schofield x 0.90 for adults; Mifflin opt-in)
      -> TEE          (x ICMR physical activity level; children from ICMR tables)
      -> life stage   (+ pregnancy / lactation increments, ICMR-NIN 2020)
      -> adjustment   (ONE deficit or surplus, capped; none where unsafe)
      -> protein      (ICMR g/kg, life stage, KDOQI 2020 for kidney disease)
      -> carbs / fat  (condition target for carbohydrate, fat the residual)
      -> ceilings     (added sugar, saturated and trans fat, visible fat)
      -> micronutrients (micronutrient_models.py)

Sources
-------
[ICMR2020]  ICMR-NIN Expert Group. Nutrient Requirements for Indians: RDA and
            EAR, 2020. Brief note, Tables 1a, 1b, 2a.
[DGI2024]   ICMR-NIN. Dietary Guidelines for Indians, 2024 ("My Plate for
            the Day").
[KDOQI2020] Ikizler TA, et al. KDOQI Clinical Practice Guideline for Nutrition
            in CKD: 2020 Update. Am J Kidney Dis 2020;76(3 Suppl 1):S1-S107.
[RSSDI2022] RSSDI Clinical Practice Recommendations for the Management of
            Type 2 Diabetes Mellitus 2022. Int J Diabetes Dev Ctries 42(Suppl 1).
[Anjana2022] Anjana RM, et al. Macronutrient recommendations for remission
            and prevention of diabetes in Asian Indians (ICMR-INDIAB).
            Diabetes Care 2022.
[FAO2004]   FAO/WHO/UNU. Human Energy Requirements, 2004 (Schofield equations).
"""
from __future__ import annotations

from typing import Any

from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services import anthropometry, drug_nutrient, safety_gate
from backend.services.food_ontology import nutrition_diet
from backend.services.conditions import (
    CAD, CKD, DIABETES, DYSLIPIDAEMIA, HIGH_TG, HYPERTHYROID, INSULIN_RESISTANCE, NAFLD,
    OBESITY, OVERWEIGHT, PCOS, PREDIABETES, UNDERWEIGHT, parse_conditions,
)
from backend.services.micronutrient_models import REMOVED_NUTRIENTS
from backend.services.nutrient_reference import (
    build_micronutrient_targets_with_provenance,
    build_person_spec,
    carbohydrate_quality_guidance,
)
from backend.utils.helpers import calculate_bmr, calculate_tdee


# ── Energy ──────────────────────────────────────────────────────────────────

#: [ICMR2020] p.1-2: Indian PAR values put the sedentary PAL at 1.40 (down from
#: 1.53). Table 1b reproduces 2110/2710/3470 kcal for the 65 kg reference man
#: at PAL 1.40/1.80/2.30. ICMR publishes three levels; the app collects five,
#: so the two in-between levels take the midpoints.
ICMR_PAL: dict[str, float] = {
    "sedentary": 1.40,
    "lightly_active": 1.60,      # midpoint of sedentary and moderate
    "moderately_active": 1.80,
    "very_active": 2.05,         # midpoint of moderate and heavy
    "extra_active": 2.30,        # heavy work
}

#: [ICMR2020] Table 1b: energy for children and adolescents, kcal per kg at the
#: reference weight, moderate activity. (low age, high age, sex) -> (kcal/kg, ref kg).
CHILD_ENERGY: list[tuple[int, int, str, float, float]] = [
    (1, 3, "any", 83.0, 12.9),
    (4, 6, "any", 74.0, 18.3),
    (7, 9, "any", 67.0, 25.3),
    (10, 12, "male", 64.0, 34.9),
    (10, 12, "female", 57.0, 36.4),
    (13, 15, "male", 57.0, 50.5),
    (13, 15, "female", 49.0, 49.6),
    (16, 17, "male", 52.0, 64.4),
    (16, 17, "female", 45.0, 55.7),
]

#: [ICMR2020] Table 2a: protein RDA (g/kg/day) for children and adolescents.
CHILD_PROTEIN_RDA: list[tuple[int, int, str, float]] = [
    (1, 3, "any", 0.97),
    (4, 6, "any", 0.87),
    (7, 9, "any", 0.92),
    (10, 12, "male", 0.91),
    (10, 12, "female", 0.90),
    (13, 15, "male", 0.89),
    (13, 15, "female", 0.87),
    (16, 17, "male", 0.86),
    (16, 17, "female", 0.83),
]

#: [ICMR2020] Table 1a: additional energy. The brief note lists +350 kcal for
#: pregnancy; the committee applies it from the second trimester.
PREGNANCY_EXTRA_KCAL = {1: 0.0, 2: 350.0, 3: 350.0}
#: [ICMR2020] Table 1a: lactation 0-6 months +600, 7-12 months +520.
LACTATION_EXTRA_KCAL = {"0-6": 600.0, "7-12": 520.0}
#: [ICMR2020] Table 2a: additional protein (RDA, g/day).
PREGNANCY_EXTRA_PROTEIN_G = {1: 0.0, 2: 9.5, 3: 22.0}
LACTATION_EXTRA_PROTEIN_G = {"0-6": 16.9, "7-12": 13.2}

#: Never prescribe below this for an adult. A plan under these figures is a
#: medical intervention, not a diet plan, and must not be produced automatically.
ABSOLUTE_MINIMUM_KCAL = {"male": 1500.0, "female": 1200.0, "other": 1300.0}

#: The largest deficit this app applies: 500 kcal/day or 20% of energy needs,
#: whichever is smaller -- about 0.5 kg/week, the rate ICMR and RSSDI advise
#: for sustainable loss. Deficits used to stack (obesity + fatty liver +
#: hypothyroid + goal = -1600 kcal) until they hit the floor.
MAX_DEFICIT_KCAL = 500.0
MAX_DEFICIT_FRACTION = 0.20

#: Candidate deficits (kcal/day). Only the largest one applies. Hypothyroidism
#: is deliberately absent: once treated to euthyroid there is no evidence for
#: a separate energy cut.
CONDITION_DEFICITS = {OBESITY: 500.0, OVERWEIGHT: 300.0, NAFLD: 400.0}
CONDITION_SURPLUSES = {UNDERWEIGHT: 500.0, HYPERTHYROID: 300.0}
GOAL_SURPLUS_KCAL = 350.0


# ── Protein ─────────────────────────────────────────────────────────────────

#: [ICMR2020]: "the RDA for protein is 0.83 g/kg/day ... For people consuming
#: cereal-based diet with low quality protein, the protein requirements are
#: 1 g/kg per day".
PROTEIN_G_PER_KG_MIXED = 0.83
PROTEIN_G_PER_KG_CEREAL_BASED = 1.00

#: [KDOQI2020] guideline 3.0: dialysis 1.0-1.2 g/kg; CKD 3-5 not on dialysis
#: 0.55-0.60 g/kg (metabolically stable, supervised); with diabetes 0.6-0.8.
CKD_PROTEIN_DIALYSIS = 1.1
CKD_PROTEIN_STAGE_3_5 = 0.6
CKD_PROTEIN_STAGE_3_5_DIABETIC = 0.7
#: Early or unstaged CKD: no restriction below the adult RDA, but no
#: high-protein prescription either.
CKD_PROTEIN_EARLY = 0.8


# ── Macronutrient shares ────────────────────────────────────────────────────

#: [DGI2024] My Plate for the Day: about 15% of energy from protein and no more
#: than 30% from fat, the rest from (mostly whole-grain and millet) carbohydrate.
#: Fat is set below the 30% ceiling, not at it.
DEFAULT_CARBS_PCT = 0.57
DEFAULT_PROTEIN_PCT = 0.15
FAT_FLOOR_PCT = 0.20
FAT_CEILING_PCT = 0.30
#: When protein is restricted for kidney disease the energy has to come from
#: somewhere; allowing fat to 35% (the upper end of the IOM AMDR, accepted by
#: KDOQI) stops carbohydrate rising to ~60% in diabetic kidney disease.
FAT_CEILING_PCT_PROTEIN_RESTRICTED = 0.35

#: Carbohydrate share of total energy by condition, most restrictive wins.
#: [Anjana2022]: remission associated with 49-54% carbohydrate and 19-20%
#: protein; prevention of progression with 54-57% carbohydrate. [RSSDI2022]
#: allows 45-65% with an emphasis on quality, so these are within guidance.
CARB_TARGETS: dict[str, tuple[float, float]] = {
    # code: (carbohydrate share, protein share)
    "diabetes": (0.50, 0.20),
    PREDIABETES: (0.54, 0.18),
    INSULIN_RESISTANCE: (0.54, 0.18),
    PCOS: (0.50, 0.20),
    NAFLD: (0.50, 0.20),
    HIGH_TG: (0.50, 0.18),
}
#: IOM 2005: the RDA for carbohydrate is 130 g/day (brain glucose needs).
MIN_CARBS_G = 130.0

#: Ceilings [WHO 2015 sugars; WHO 2023 SFA and TFA; ICMR DGI 2024 sugar].
ADDED_SUGAR_MAX_PCT = 0.05
SATURATED_FAT_MAX_PCT = 0.10
#: NCEP ATP III Therapeutic Lifestyle Changes for raised cholesterol or CAD.
SATURATED_FAT_MAX_PCT_LIPID = 0.07
TRANS_FAT_MAX_PCT = 0.01
#: [ICMR2020] visible fat (cooking oil): "not more than 27 g ... for a 2000 kcal
#: diet", 20-50 g/day depending on energy.
VISIBLE_FAT_G_PER_2000_KCAL = 27.0


def compute_baseline_nutrients(
    profile: HealthProfile,
    preferences: PreferenceProfile | None = None,
) -> dict[str, Any]:
    """
    Full deterministic nutrient prescription for one person.

    Returns a flat, JSON-serialisable dict containing the energy prescription,
    macro targets, every derivable micronutrient target, the safety-gate
    result and the provenance of each number.
    """
    gender = str(getattr(profile.gender, "value", profile.gender)).lower()
    activity = str(getattr(profile.activity_level, "value", profile.activity_level))
    labs = getattr(profile, "labs", None)
    conditions = parse_conditions(profile.diseases, egfr=getattr(labs, "egfr", None) if labs else None)
    gate = safety_gate.assess_profile(profile, conditions)
    minor = profile.age < 18
    bmi = profile.weight_kg / ((profile.height_cm / 100.0) ** 2)

    energy_notes: list[str] = []
    disease_notes: list[str] = []
    goal_notes: list[str] = []

    # -- 1. Energy requirement -------------------------------------------------
    if minor:
        bmr = _schofield_bmr(profile.weight_kg, profile.age, gender)
        tee, child_note = _child_energy(profile.age, gender, profile.weight_kg)
        pal = None
        bmr_source = ("ICMR-NIN 2020 Table 1b energy for children and adolescents "
                      "(BMR shown is FAO/WHO/UNU, uncorrected, as ICMR retains it for children)")
        energy_notes.append(child_note)
    elif getattr(profile, "bmr_equation", "icmr_nin_who_fao_unu") == "mifflin_st_jeor":
        bmr = _mifflin(profile, gender)
        tee = calculate_tdee(bmr, activity)
        pal = round(tee / bmr, 3) if bmr else None
        bmr_source = ("Mifflin-St Jeor equation with Western activity factors (chosen "
                      "explicitly; it tends to overestimate energy needs in Indians)")
    else:
        bmr = _icmr_bmr(profile.weight_kg, profile.age, gender)
        pal = ICMR_PAL.get(activity, ICMR_PAL["sedentary"])
        tee = bmr * pal
        bmr_source = ("FAO/WHO/UNU (Schofield) equations with the ICMR-NIN 2020 10% "
                      "downward correction for Indian adults, x ICMR 2020 physical activity level")

    tdee = round(tee, 1)
    calories = tee

    # -- 2. Life stage ---------------------------------------------------------
    life_stage_kcal = 0.0
    life_stage_protein_g = 0.0
    life_stage: dict[str, Any] = {"pregnant": bool(profile.pregnant), "lactating": bool(profile.lactating)}
    if profile.pregnant:
        trimester = getattr(profile, "pregnancy_trimester", None)
        assumed = trimester is None
        trimester = trimester or 2
        life_stage_kcal += PREGNANCY_EXTRA_KCAL[trimester]
        life_stage_protein_g += PREGNANCY_EXTRA_PROTEIN_G[trimester]
        life_stage["trimester"] = trimester
        energy_notes.append(
            f"Pregnancy (trimester {trimester}{', assumed -- please add it' if assumed else ''}): "
            f"+{PREGNANCY_EXTRA_KCAL[trimester]:.0f} kcal and "
            f"+{PREGNANCY_EXTRA_PROTEIN_G[trimester]} g protein per ICMR-NIN 2020. Your "
            "obstetrician should adjust this to your weight gain."
        )
    if profile.lactating:
        months = getattr(profile, "lactation_months", None)
        band = "0-6" if months is None or months <= 6 else "7-12"
        life_stage_kcal += LACTATION_EXTRA_KCAL[band]
        life_stage_protein_g += LACTATION_EXTRA_PROTEIN_G[band]
        life_stage["lactation_band_months"] = band
        energy_notes.append(
            f"Breastfeeding ({band} months{', assumed -- please add months since delivery' if months is None else ''}): "
            f"+{LACTATION_EXTRA_KCAL[band]:.0f} kcal and +{LACTATION_EXTRA_PROTEIN_G[band]} g "
            "protein per ICMR-NIN 2020."
            + (" ICMR gives figures to 12 months; the 7-12 month figure is used beyond that."
               if months is not None and months > 12 else "")
        )
    calories += life_stage_kcal

    # -- 3. One energy adjustment, never where unsafe --------------------------
    goal = str(getattr(profile.goal, "value", profile.goal) or "maintain_weight").lower()
    losing = "lose" in goal
    gaining = "gain" in goal
    blocked = safety_gate.no_deficit_reasons(profile, conditions)

    deficits = {code: kcal for code, kcal in CONDITION_DEFICITS.items() if conditions.has(code)}
    if losing:
        deficits["goal"] = min(500.0, max(300.0, round(tdee * 0.18)))
    surpluses = {code: kcal for code, kcal in CONDITION_SURPLUSES.items() if conditions.has(code)}
    if gaining:
        surpluses["goal"] = GOAL_SURPLUS_KCAL
    # Underweight adults get a gentle surplus. Below BMI 16 refeeding can be
    # dangerous and needs supervision, so no automatic increase (the safety
    # gate refers these users instead).
    if 16.0 <= bmi < 18.5 and not minor:
        surpluses.setdefault(UNDERWEIGHT, CONDITION_SURPLUSES[UNDERWEIGHT])
    elif bmi < 16.0:
        surpluses.pop(UNDERWEIGHT, None)

    adjustment = 0.0
    if deficits and not blocked and not surpluses.get(UNDERWEIGHT):
        cap = min(MAX_DEFICIT_KCAL, MAX_DEFICIT_FRACTION * tdee)
        largest_reason, largest = max(deficits.items(), key=lambda kv: kv[1])
        adjustment = -min(largest, cap)
        reason = "your weight-loss goal" if largest_reason == "goal" else largest_reason.replace("_", " ")
        goal_notes.append(
            f"Calorie deficit of {abs(adjustment):.0f} kcal/day for {reason}. Only the single "
            f"largest deficit applies, capped at {cap:.0f} kcal (about 0.5 kg a week)."
        )
    elif deficits and blocked:
        goal_notes.append(
            "No calorie deficit applied because of " + ", ".join(blocked) + "."
        )
    if adjustment == 0.0 and surpluses and not minor:
        largest_reason, largest = max(surpluses.items(), key=lambda kv: kv[1])
        adjustment = largest
        reason = "your weight-gain goal" if largest_reason == "goal" else largest_reason.replace("_", " ")
        goal_notes.append(f"Calorie surplus of {largest:.0f} kcal/day for {reason}.")
    if adjustment == 0.0 and not goal_notes:
        goal_notes.append("Target calories match your daily energy needs, for weight maintenance.")
    if minor and (losing or gaining):
        goal_notes.append(
            "For under-18s the target follows ICMR growth requirements; weight goals are "
            "for a paediatrician to set."
        )
    calories += adjustment

    if not minor:
        floor = ABSOLUTE_MINIMUM_KCAL.get(gender, 1300.0)
        if calories < floor:
            disease_notes.append(
                f"Calculated energy fell below {floor:.0f} kcal, the lowest level that can "
                "reliably supply micronutrients from food. Raised to that floor. A lower "
                "intake needs medical supervision."
            )
            calories = floor

    # -- 4. Protein ------------------------------------------------------------
    diet_type = "vegetarian"
    if preferences is not None:
        diet_type = nutrition_diet(str(getattr(preferences.dietary_preference, "value",
                                               preferences.dietary_preference)))
    protein_weight = _protein_reference_weight(profile, bmi)
    protein_restricted = False

    carbs_pct, protein_pct = DEFAULT_CARBS_PCT, DEFAULT_PROTEIN_PCT
    for key, (c_pct, p_pct) in CARB_TARGETS.items():
        applies = conditions.has_any(DIABETES) if key == "diabetes" else conditions.has(key)
        if applies and c_pct <= carbs_pct:
            carbs_pct, protein_pct = c_pct, max(protein_pct, p_pct)
            disease_notes.append(
                f"Carbohydrate set to {c_pct:.0%} of energy for "
                f"{'diabetes' if key == 'diabetes' else key.replace('_', ' ')} "
                "(ICMR-INDIAB, Anjana 2022; RSSDI 2022), favouring millets, whole grains and dal."
            )
    if adjustment < 0:
        protein_pct = max(protein_pct, 0.20)

    if conditions.has(CKD):
        stage = conditions.ckd_stage_number
        # Any non-dialysis CKD protein figure is below the usual ~15% of energy.
        protein_restricted = not conditions.on_dialysis
        if conditions.on_dialysis:
            per_kg = CKD_PROTEIN_DIALYSIS
            why = "on dialysis, protein needs RISE to 1.0-1.2 g/kg to prevent muscle wasting"
        elif stage is not None and stage >= 3:
            per_kg = CKD_PROTEIN_STAGE_3_5_DIABETIC if conditions.has_any(DIABETES) else CKD_PROTEIN_STAGE_3_5
            why = (f"stage {conditions.ckd_stage} kidney disease"
                   + (" with diabetes (0.6-0.8 g/kg)" if conditions.has_any(DIABETES) else " (0.55-0.6 g/kg)"))
        else:
            per_kg = CKD_PROTEIN_EARLY
            why = ("early or unstaged kidney disease: no restriction below 0.8 g/kg, and no "
                   "high-protein diet. Add your eGFR or CKD stage for a precise target")
        protein_g = per_kg * protein_weight + life_stage_protein_g
        disease_notes.append(
            f"Protein set to {per_kg} g/kg ({protein_g:.0f} g/day) for {why} -- KDOQI 2020. "
            "Confirm with your nephrologist: both too much and too little protein harm the kidneys."
        )
    elif minor:
        per_kg = _child_lookup(CHILD_PROTEIN_RDA, profile.age, gender)
        protein_g = max(per_kg * profile.weight_kg, protein_pct * calories / 4)
        disease_notes.append(
            f"Protein from the ICMR-NIN 2020 child RDA of {per_kg} g/kg body weight."
        )
    else:
        per_kg_floor = (PROTEIN_G_PER_KG_CEREAL_BASED if diet_type in ("vegetarian", "vegan")
                        else PROTEIN_G_PER_KG_MIXED)
        floor_g = per_kg_floor * protein_weight + life_stage_protein_g
        protein_g = max(protein_pct * calories / 4, floor_g)
        if protein_g == floor_g:
            disease_notes.append(
                f"Protein set at the ICMR-NIN floor of {per_kg_floor} g/kg"
                + (f" of adjusted body weight ({protein_weight:.0f} kg)" if protein_weight != profile.weight_kg else "")
                + (f" plus {life_stage_protein_g:g} g for {'pregnancy' if profile.pregnant else 'breastfeeding'}"
                   if life_stage_protein_g else "")
                + f" = {floor_g:.0f} g/day."
            )

    # -- 5. Carbohydrate and fat -------------------------------------------------
    fat_ceiling = FAT_CEILING_PCT_PROTEIN_RESTRICTED if protein_restricted else FAT_CEILING_PCT
    protein_kcal = protein_g * 4
    carbs_kcal = carbs_pct * calories
    fat_kcal = calories - protein_kcal - carbs_kcal
    fat_kcal = min(max(fat_kcal, FAT_FLOOR_PCT * calories), fat_ceiling * calories)
    carbs_kcal = max(calories - protein_kcal - fat_kcal, 0.0)
    if carbs_kcal / 4 < MIN_CARBS_G:
        carbs_kcal = MIN_CARBS_G * 4
        fat_kcal = max(calories - protein_kcal - carbs_kcal, 0.0)
        disease_notes.append("Carbohydrate kept at the 130 g/day minimum the brain needs.")
    carbs_g = carbs_kcal / 4
    fat_g = fat_kcal / 9

    # -- 6. Ceilings -------------------------------------------------------------
    lipid_risk = conditions.has(DYSLIPIDAEMIA, CAD)
    sfa_pct = SATURATED_FAT_MAX_PCT_LIPID if lipid_risk else SATURATED_FAT_MAX_PCT
    ceilings = {
        "added_sugar_max_g": round(ADDED_SUGAR_MAX_PCT * calories / 4, 1),
        "saturated_fat_max_g": round(sfa_pct * calories / 9, 1),
        "trans_fat_max_g": round(TRANS_FAT_MAX_PCT * calories / 9, 1),
        "visible_fat_max_g": round(min(50.0, max(20.0, VISIBLE_FAT_G_PER_2000_KCAL * calories / 2000)), 1),
    }
    ceiling_provenance = {
        "added_sugar_max_g": _ceiling_doc("Added sugar (maximum)", "g", ceilings["added_sugar_max_g"],
                                          "5% of energy / 4 kcal per g", "WHO 2015 sugars guideline; ICMR-NIN DGI 2024"),
        "saturated_fat_max_g": _ceiling_doc("Saturated fat (maximum)", "g", ceilings["saturated_fat_max_g"],
                                            f"{sfa_pct:.0%} of energy / 9 kcal per g",
                                            "WHO 2023 SFA guideline" + ("; NCEP ATP III TLC (7%) for raised cholesterol or heart disease" if lipid_risk else "")),
        "trans_fat_max_g": _ceiling_doc("Trans fat (maximum)", "g", ceilings["trans_fat_max_g"],
                                        "1% of energy / 9 kcal per g", "WHO 2023 TFA guideline"),
        "visible_fat_max_g": _ceiling_doc("Cooking oil / ghee (maximum)", "g", ceilings["visible_fat_max_g"],
                                          "27 g per 2000 kcal, within 20-50 g", "ICMR-NIN 2020 brief note, fats and oils"),
    }

    # -- 7. Micronutrients ---------------------------------------------------------
    micro_targets, provenance = build_micronutrient_targets_with_provenance(
        profile,
        energy_kcal=calories,
        protein_g=protein_g,
        fat_g=fat_g,
        preferences=preferences,
    )
    if minor:
        energy_notes.append(
            "Vitamin and mineral targets are scaled from ICMR adult values; ICMR's child "
            "tables were not part of the source used, so treat them as approximate."
        )

    # -- 8. Medicines and lifestyle -----------------------------------------------
    medication_notes = drug_nutrient.interaction_notes(profile.medications)

    lifestyle_notes: list[str] = []
    smoking = str(getattr(profile.addictions.smoking, "value", profile.addictions.smoking))
    alcohol = str(getattr(profile.addictions.alcohol, "value", profile.addictions.alcohol))
    tobacco = str(getattr(profile.addictions.tobacco, "value", profile.addictions.tobacco))
    if smoking != "never":
        lifestyle_notes.append(
            "Smoking raises vitamin C requirement by about 35 mg/day and this has been added "
            "to your target. No dietary change offsets the other risks of smoking."
        )
    if tobacco != "never":
        lifestyle_notes.append(
            "Chewing tobacco is a leading cause of oral cancer in India and also interferes "
            "with iron and vitamin C status."
        )
    if alcohol in ("weekly", "daily"):
        lifestyle_notes.append(
            "Regular alcohol impairs absorption of folate, thiamin, B12 and magnesium, and "
            "adds energy without nutrients."
        )

    spec = build_person_spec(
        profile, energy_kcal=calories, protein_g=protein_g, fat_g=fat_g, preferences=preferences,
    )

    daily_targets: dict[str, Any] = {
        "calories": round(calories, 1),
        "protein_g": round(protein_g, 1),
        "carbs_g": round(carbs_g, 1),
        "fat_g": round(fat_g, 1),
    }
    daily_targets.update(micro_targets)
    daily_targets.update(ceilings)
    provenance.update(ceiling_provenance)

    # Legacy alias: several callers and the LLM schema still use `b12_mcg`.
    if "vitamin_b12_mcg" in daily_targets:
        daily_targets["b12_mcg"] = daily_targets["vitamin_b12_mcg"]

    body = anthropometry.assess(
        sex=gender, age=profile.age, height_cm=profile.height_cm, weight_kg=profile.weight_kg,
        waist_cm=getattr(profile, "waist_cm", None), conditions=conditions,
    )
    idrs = anthropometry.indian_diabetes_risk_score(
        age=profile.age, sex=gender, waist_cm=getattr(profile, "waist_cm", None),
        activity_level=activity, family_history=getattr(profile, "family_history_diabetes", None),
        conditions=conditions,
    )

    if conditions.unrecognised:
        disease_notes.append(
            "Not recognised, so no nutrition rule was applied for: "
            + ", ".join(conditions.unrecognised)
            + ". Please check the spelling or tell your dietitian."
        )

    return {
        "bmr": round(bmr, 1),
        "tdee": tdee,
        "bmr_equation": bmr_source,
        "physical_activity_level": pal,
        "energy_breakdown": {
            "bmr_kcal": round(bmr, 1),
            "physical_activity_level": pal,
            "energy_requirement_kcal": tdee,
            "life_stage_kcal": life_stage_kcal,
            "goal_or_condition_adjustment_kcal": round(adjustment, 1),
            "prescribed_kcal": round(calories, 1),
        },
        "life_stage": life_stage,
        "bmi": round(bmi, 1),
        "bmi_classification": {
            "bmi": round(bmi, 1),
            "asian_indian_category": body["asian_indian_category"],
            "who_international_category": body["who_international_category"],
            "cutoffs": "Asian-Indian cutoffs: Underweight (<18.5), Healthy (18.5–22.9), Overweight (23.0–24.9), Obese (≥25.0). WHO international: Healthy (18.5–24.9).",
            "explanation": "Health and metabolic risk increases at a lower BMI in South Asian populations compared to global benchmarks.",
        },
        "anthropometry": body,
        "diabetes_risk_score": idrs,
        "conditions_recognised": conditions.labels(),
        "conditions_unrecognised": list(conditions.unrecognised),
        "safety": gate.as_dict(),
        "goal": goal,
        "goal_notes": goal_notes,
        "energy_notes": energy_notes,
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
        "medication_interaction_details": drug_nutrient.interactions(profile.medications),
        "lifestyle_notes": lifestyle_notes,
    }


# ── Helpers ─────────────────────────────────────────────────────────────────

def _ceiling_doc(label: str, unit: str, value: float, formula: str, citation: str) -> dict[str, Any]:
    return {
        "key": label, "label": label, "value": value, "unit": unit, "method": "ceiling",
        "formula": formula, "inputs": {}, "citation": citation,
        "rationale": "An upper limit, not a target: less is fine.", "modifiers": [],
    }


def _protein_reference_weight(profile: HealthProfile, bmi: float) -> float:
    """
    Body weight for g/kg protein. Above the Asian Indian obesity cut-off (BMI 25)
    actual weight over-prescribes (110 kg -> 110 g), so the adjusted body weight
    convention is used: ideal weight (BMI 22.5) plus 40% of the excess.
    """
    if bmi < 25.0:
        return float(profile.weight_kg)
    ideal = 22.5 * (profile.height_cm / 100.0) ** 2
    return ideal + 0.4 * (profile.weight_kg - ideal)


def _child_lookup(table, age: int, sex: str):
    for low, high, table_sex, *values in table:
        if low <= age <= high and (table_sex == "any" or table_sex == sex
                                   or (sex not in ("male", "female") and table_sex == "female")):
            return values[0] if len(values) == 1 else tuple(values)
    # Older than the table (17 is the last band): use the last matching sex band.
    rows = [r for r in table if r[2] in ("any", sex)] or table
    last = rows[-1]
    return last[3] if len(last) == 4 else tuple(last[3:])


def _child_energy(age: int, sex: str, weight_kg: float) -> tuple[float, str]:
    """
    [ICMR2020] Table 1b gives kcal/kg at a reference weight and says the
    requirement "should be adjusted for the actual weight". Actual weight is
    used, but never above the reference weight, so an overweight child is not
    prescribed more energy than a reference child of the same age.
    """
    if sex not in ("male", "female"):
        male = _child_lookup(CHILD_ENERGY, age, "male")
        female = _child_lookup(CHILD_ENERGY, age, "female")
        per_kg, ref = (male[0] + female[0]) / 2, (male[1] + female[1]) / 2
    else:
        per_kg, ref = _child_lookup(CHILD_ENERGY, age, sex)
    weight = min(weight_kg, ref)
    note = (
        f"Energy for age {age} from ICMR-NIN 2020 Table 1b: {per_kg:.0f} kcal/kg x "
        f"{weight:.1f} kg (actual weight, capped at the {ref:.1f} kg reference). "
        "Growth should be checked on BMI-for-age charts by a paediatrician."
    )
    return per_kg * weight, note


def _schofield_raw(weight: float, age: int, sex: str) -> float:
    """FAO/WHO/UNU 2004 (Schofield) BMR, kcal/day, uncorrected."""
    if sex == "male":
        if age < 10:
            return 22.706 * weight + 504.3
        if age < 18:
            return 17.686 * weight + 658.2
        if age < 30:
            return 15.057 * weight + 692.2
        if age < 60:
            return 11.472 * weight + 873.1
        return 11.711 * weight + 587.7
    if age < 10:
        return 20.315 * weight + 485.9
    if age < 18:
        return 13.384 * weight + 692.6
    if age < 30:
        return 14.818 * weight + 486.6
    if age < 60:
        return 8.126 * weight + 845.6
    return 9.082 * weight + 658.5


def _schofield_bmr(weight: float, age: int, sex: str) -> float:
    if sex in ("male", "female"):
        return _schofield_raw(weight, age, sex)
    # No sex-specific equation applies: the mean of both, as the micronutrient
    # engine does, rather than silently using the female constants.
    return (_schofield_raw(weight, age, "male") + _schofield_raw(weight, age, "female")) / 2


def _icmr_bmr(weight: float, age: int, sex: str) -> float:
    """
    [ICMR2020]: FAO/WHO/UNU equations "can overestimate the BMR by 10-12%"
    in Indians; the committee reduced adult BMR by 10% in total. Children keep
    the uncorrected equations.
    """
    raw = _schofield_bmr(weight, age, sex)
    return raw if age < 18 else raw * 0.90


def _mifflin(profile: HealthProfile, sex: str) -> float:
    if sex in ("male", "female"):
        return calculate_bmr(profile.weight_kg, profile.height_cm, profile.age, sex)
    male = calculate_bmr(profile.weight_kg, profile.height_cm, profile.age, "male")
    female = calculate_bmr(profile.weight_kg, profile.height_cm, profile.age, "female")
    return (male + female) / 2


# Kept for callers that imported the old name.
def _icmr_who_fao_unu_bmr(profile: HealthProfile) -> float:
    gender = str(getattr(profile.gender, "value", profile.gender)).lower()
    return _icmr_bmr(profile.weight_kg, profile.age, gender)


def targets_for_saved_profile(saved: dict | None) -> dict | None:
    """
    Recompute daily targets from a stored profile, or None if it is incomplete.

    Callers must use this rather than targets supplied by a client: a
    client-supplied 600 kcal "target" bypassed every floor and ceiling here.
    """
    if not saved or not isinstance(saved.get("health_profile"), dict):
        return None
    try:
        health = HealthProfile(**saved["health_profile"])
        prefs_raw = saved.get("preference_profile")
        prefs = PreferenceProfile(**prefs_raw) if isinstance(prefs_raw, dict) else None
    except Exception:  # noqa: BLE001 - an old or partial profile is "unknown", not an error
        return None
    return compute_baseline_nutrients(health, prefs)["daily_targets"]
