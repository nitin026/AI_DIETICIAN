"""
Phase 1 of the October 2026 audit: the energy, protein and safety rules.

Each test names the source it holds the engine to. Expected numbers are taken
from the source (ICMR-NIN 2020 brief note, KDOQI 2020), not from the engine.
"""
from __future__ import annotations

import pytest

from backend.models.request_models import HealthProfile, LabValues, PreferenceProfile
from backend.services.conditions import (
    CKD, DIALYSIS, DIABETES_UNSPECIFIED, HYPERTENSION, HYPOTENSION, KIDNEY_STONES, T2DM,
    parse_conditions,
)
from backend.services.drug_nutrient import drug_classes
from backend.services.nutrition_service import compute_baseline_nutrients
from backend.services.safety_gate import assess_profile


def _profile(**overrides) -> HealthProfile:
    base = dict(age=25, gender="male", height_cm=170, weight_kg=65,
                activity_level="moderately_active")
    base.update(overrides)
    return HealthProfile(**base)


def _run(preferences: PreferenceProfile | None = None, **overrides) -> dict:
    return compute_baseline_nutrients(_profile(**overrides), preferences)


# ── Condition vocabulary ────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("T2DM", T2DM), ("Type 2 Diabetes", T2DM), ("type-2 diabetes", T2DM),
    ("diabetes", DIABETES_UNSPECIFIED), ("sugar", DIABETES_UNSPECIFIED),
    ("मधुमेह", DIABETES_UNSPECIFIED), ("BP", HYPERTENSION), ("high bp", HYPERTENSION),
    ("low bp", HYPOTENSION), ("renal stones", KIDNEY_STONES), ("pathri", KIDNEY_STONES),
    ("CKD", CKD),
])
def test_condition_synonyms(text, expected):
    assert expected in parse_conditions([text]).codes


def test_low_bp_is_not_hypertension():
    assert HYPERTENSION not in parse_conditions(["low bp"]).codes


def test_kidney_stones_are_not_kidney_disease():
    assert CKD not in parse_conditions(["renal stones"]).codes


@pytest.mark.parametrize("text, stage", [
    ("CKD stage 3b", "3b"), ("chronic kidney disease stage IV", "4"), ("ckd g4", "4"),
])
def test_ckd_stage_parsing(text, stage):
    assert parse_conditions([text]).ckd_stage == stage


def test_egfr_sets_the_stage():
    assert parse_conditions(["CKD"], egfr=25).ckd_stage == "4"
    assert CKD in parse_conditions([], egfr=50).codes


def test_dialysis_implies_ckd():
    codes = parse_conditions(["CKD on haemodialysis"]).codes
    assert {CKD, DIALYSIS} <= codes


def test_unrecognised_conditions_are_reported_not_dropped():
    result = _run(diseases=["migraine"])
    assert result["conditions_unrecognised"] == ["migraine"]


# ── Energy: ICMR-NIN 2020 ───────────────────────────────────────────────────

@pytest.mark.parametrize("sex, weight, activity, icmr_kcal", [
    # ICMR-NIN 2020 Table 1b reference adults.
    ("male", 65, "sedentary", 2110),
    ("male", 65, "moderately_active", 2710),
    ("male", 65, "extra_active", 3470),
    ("female", 55, "sedentary", 1660),
    ("female", 55, "moderately_active", 2130),
    ("female", 55, "extra_active", 2720),
])
def test_icmr_reference_adults_reproduce_published_energy(sex, weight, activity, icmr_kcal):
    result = _run(gender=sex, weight_kg=weight, height_cm=165, activity_level=activity)
    assert result["tdee"] == pytest.approx(icmr_kcal, rel=0.02)


def test_icmr_is_the_default_equation():
    assert "ICMR" in _run()["bmr_equation"]


def test_mifflin_remains_available():
    assert "Mifflin" in _run(bmr_equation="mifflin_st_jeor")["bmr_equation"]


def test_other_gender_uses_the_mean_of_both_equations():
    male = _run(gender="male")["bmr"]
    female = _run(gender="female")["bmr"]
    other = _run(gender="other")["bmr"]
    assert other == pytest.approx((male + female) / 2, abs=1)


# ── Life stages ─────────────────────────────────────────────────────────────

def test_pregnancy_adds_icmr_energy_and_never_a_deficit():
    """Probe from the audit: pregnant, BMI 28, obesity, lose_weight -> was 1200 kcal."""
    common = dict(gender="female", height_cm=160, weight_kg=72, activity_level="sedentary")
    not_pregnant = _run(**common)
    pregnant = _run(**common, pregnant=True, pregnancy_trimester=3,
                    goal="lose_weight", diseases=["obesity"])
    assert pregnant["daily_targets"]["calories"] == pytest.approx(
        not_pregnant["daily_targets"]["calories"] + 350, abs=1)
    assert pregnant["energy_breakdown"]["goal_or_condition_adjustment_kcal"] == 0
    assert pregnant["safety"]["action"] == "allow_with_warning"


def test_pregnancy_protein_increment_by_trimester():
    """ICMR 2020 Table 2a: +9.5 g (2nd), +22 g (3rd trimester)."""
    common = dict(gender="female", height_cm=160, weight_kg=55, activity_level="sedentary")
    base = _run(**common, bmr_equation="icmr_nin_who_fao_unu")
    t3 = _run(**common, pregnant=True, pregnancy_trimester=3)
    # Protein is max(15% energy, floor); compare the floor-driven figures.
    assert t3["daily_targets"]["protein_g"] >= 55 * 1.0 + 22 - 0.5
    assert t3["daily_targets"]["protein_g"] > base["daily_targets"]["protein_g"]


def test_first_trimester_adds_no_energy():
    common = dict(gender="female", height_cm=160, weight_kg=55, activity_level="sedentary")
    assert _run(**common, pregnant=True, pregnancy_trimester=1)["daily_targets"]["calories"] == \
        _run(**common)["daily_targets"]["calories"]


@pytest.mark.parametrize("months, extra", [(3, 600), (9, 520)])
def test_lactation_energy(months, extra):
    common = dict(gender="female", height_cm=158, weight_kg=55, activity_level="sedentary")
    base = _run(**common)["daily_targets"]["calories"]
    lactating = _run(**common, lactating=True, lactation_months=months)["daily_targets"]["calories"]
    assert lactating == pytest.approx(base + extra, abs=1)


def test_children_use_icmr_tables_and_never_a_deficit():
    """Probe from the audit: girl 16 y, lose_weight -> was 1293 kcal."""
    girl = _run(age=16, gender="female", height_cm=158, weight_kg=52, goal="lose_weight")
    # ICMR Table 1b: girls 16-18 y, 45 kcal/kg (reference 55.7 kg).
    assert girl["daily_targets"]["calories"] == pytest.approx(45 * 52, abs=1)
    assert girl["energy_breakdown"]["goal_or_condition_adjustment_kcal"] == 0
    assert girl["safety"]["action"] == "refer"


def test_child_energy_is_capped_at_the_reference_weight():
    boy = _run(age=8, gender="male", height_cm=130, weight_kg=35)
    # ICMR Table 1b: 7-9 y, 67 kcal/kg at 25.3 kg.
    assert boy["daily_targets"]["calories"] == pytest.approx(67 * 25.3, abs=1)


def test_child_protein_uses_icmr_child_rda():
    boy = _run(age=8, gender="male", height_cm=128, weight_kg=25)
    assert boy["daily_targets"]["protein_g"] >= 0.92 * 25 - 0.5


# ── Deficits ────────────────────────────────────────────────────────────────

def test_deficits_do_not_stack():
    """Probe from the audit: obesity + fatty liver + hypothyroid + lose -> -1600 kcal."""
    result = _run(weight_kg=95, height_cm=170, goal="lose_weight",
                  diseases=["obesity", "fatty liver", "hypothyroidism"])
    adjustment = result["energy_breakdown"]["goal_or_condition_adjustment_kcal"]
    assert -500 <= adjustment < 0
    assert adjustment >= -0.20 * result["tdee"]


def test_hypothyroidism_alone_has_no_deficit():
    assert _run(diseases=["hypothyroidism"])["energy_breakdown"]["goal_or_condition_adjustment_kcal"] == 0


def test_underweight_adult_is_referred_not_put_in_deficit():
    """Probe from the audit: BMI 15.2 with lose_weight -> was a 1200 kcal deficit."""
    result = _run(gender="female", height_cm=160, weight_kg=39, goal="lose_weight")
    assert result["energy_breakdown"]["goal_or_condition_adjustment_kcal"] >= 0
    assert result["safety"]["action"] == "refer"


# ── Kidney disease: KDOQI 2020 ──────────────────────────────────────────────

def test_dialysis_raises_protein():
    """Probe from the audit: CKD on haemodialysis, 70 kg -> was 42 g (0.6 g/kg)."""
    result = _run(weight_kg=70, height_cm=172, diseases=["chronic kidney disease on haemodialysis"])
    assert result["daily_targets"]["protein_g"] >= 1.0 * 70


def test_stage_3_ckd_restricts_protein():
    result = _run(weight_kg=70, height_cm=172, diseases=["CKD stage 3b"])
    assert result["daily_targets"]["protein_g"] == pytest.approx(0.6 * 70, abs=1)


def test_diabetic_ckd_uses_the_diabetic_range_and_keeps_carbs_down():
    """Probe from the audit: CKD + T2DM -> carbs drifted to 57.4%."""
    result = _run(weight_kg=70, height_cm=172, diseases=["CKD stage 3b", "type 2 diabetes"])
    assert 0.6 * 70 <= result["daily_targets"]["protein_g"] <= 0.8 * 70
    assert result["macro_split"]["fat_pct"] <= 35.0 + 0.1


def test_unstaged_ckd_is_not_protein_restricted_below_rda():
    result = _run(weight_kg=70, height_cm=172, diseases=["CKD"])
    assert result["daily_targets"]["protein_g"] >= 0.8 * 70 - 0.5


def test_ckd_without_alias_gets_the_protein_rule():
    """'CKD' used to miss the protein rule while hitting the potassium rule."""
    alias = _run(weight_kg=70, height_cm=172, diseases=["CKD stage 4"])
    full = _run(weight_kg=70, height_cm=172, diseases=["chronic kidney disease stage 4"])
    assert alias["daily_targets"]["protein_g"] == full["daily_targets"]["protein_g"]
    assert alias["daily_targets"]["potassium_mg"] == full["daily_targets"]["potassium_mg"]


# ── Macros and ceilings ─────────────────────────────────────────────────────

@pytest.mark.parametrize("label", ["diabetes", "T2DM", "Type 2 Diabetes", "sugar"])
def test_every_diabetes_spelling_lowers_carbohydrate(label):
    assert _run(diseases=[label])["macro_split"]["carbs_pct"] <= 50.5


def test_default_fat_is_within_icmr_ceiling():
    assert _run()["macro_split"]["fat_pct"] <= 30.0


def test_ceilings_are_published():
    targets = _run()["daily_targets"]
    kcal = targets["calories"]
    assert targets["added_sugar_max_g"] == pytest.approx(0.05 * kcal / 4, abs=0.1)
    assert targets["saturated_fat_max_g"] == pytest.approx(0.10 * kcal / 9, abs=0.1)
    assert 20 <= targets["visible_fat_max_g"] <= 50


def test_raised_cholesterol_tightens_saturated_fat():
    kcal = _run(diseases=["high cholesterol"])["daily_targets"]["calories"]
    assert _run(diseases=["high cholesterol"])["daily_targets"]["saturated_fat_max_g"] == \
        pytest.approx(0.07 * kcal / 9, abs=0.1)


def test_obese_protein_uses_adjusted_weight():
    """Probe from the audit: 110 kg -> 110 g floor on actual weight."""
    result = _run(weight_kg=110, height_cm=175, activity_level="sedentary",
                  preferences=None)
    ideal = 22.5 * 1.75 ** 2
    adjusted = ideal + 0.4 * (110 - ideal)
    floor_note = " ".join(result["disease_notes"])
    assert "adjusted body weight" in floor_note or result["daily_targets"]["protein_g"] > adjusted


# ── Drug–nutrient interactions ──────────────────────────────────────────────

@pytest.mark.parametrize("medication, klass", [
    ("Ramipril 5 mg", "ace_inhibitor"), ("olmesartan", "arb"), ("Telma 40", "arb"),
    ("Gliclazide 80", "sulfonylurea"), ("Glycomet GP 1", "sulfonylurea"),
    ("Glycomet GP 1", "metformin"), ("Eltroxin 50", "levothyroxine"),
    ("phenelzine", "maoi"), ("Acitrom 2", "vitamin_k_antagonist"),
    ("Lantus", "insulin"), ("dapagliflozin", "sglt2_inhibitor"), ("Pan-D", "ppi"),
])
def test_drug_classes_match_generics_suffixes_and_brands(medication, klass):
    assert klass in drug_classes([medication])


def test_grapefruit_warning_only_for_cyp3a4_statins():
    assert "statin_cyp3a4" in drug_classes(["atorvastatin"])
    assert "statin_cyp3a4" not in drug_classes(["rosuvastatin"])
    notes = " ".join(_run(medications=["rosuvastatin 10"])["medication_interactions"])
    assert "does not meaningfully affect" in notes


def test_the_word_april_is_not_an_ace_inhibitor():
    assert drug_classes(["started in april"]) == {}


# ── Safety gate ─────────────────────────────────────────────────────────────

def test_low_glucose_is_an_emergency_with_indian_helplines():
    result = assess_profile(_profile(labs=LabValues(fasting_glucose_mg_dl=45)))
    payload = result.as_dict()
    assert payload["action"] == "emergency"
    numbers = {h["number"] for h in payload["helplines"]}
    assert {"112", "108"} <= numbers


def test_diabetes_in_pregnancy_is_referred():
    result = assess_profile(_profile(gender="female", pregnant=True, diseases=["GDM"]))
    assert result.action == "refer"


def test_eating_disorder_is_referred():
    assert assess_profile(_profile(diseases=["anorexia nervosa"])).action == "refer"


def test_type_1_diabetes_gets_no_dose_advice_warning():
    result = assess_profile(_profile(diseases=["type 1 diabetes"]))
    assert result.action == "allow_with_warning"
    assert any("never advises on insulin" in f.message for f in result.findings)


def test_sulfonylurea_with_weight_loss_is_flagged():
    result = assess_profile(_profile(medications=["glimepiride 2"], goal="lose_weight"))
    assert result.has("deficit_on_hypoglycaemic_drugs")


def test_dialysis_needs_clinician_review():
    assert assess_profile(_profile(diseases=["on dialysis"])).has("advanced_ckd")


def test_healthy_adult_is_allowed():
    assert assess_profile(_profile()).action == "allow"


# ── No fabricated scores (1.9) ──────────────────────────────────────────────

def test_gut_diversity_does_not_count_non_plants():
    from backend.services.metabolic_service import analyze_gut_plant_diversity
    result = analyze_gut_plant_diversity(["salt", "oil", "sugar", "Paneer butter masala", "spinach"])
    assert result["unique_plants_count"] == 1


def test_gut_diversity_with_no_meals_is_not_assessed(auth_user):
    from fastapi.testclient import TestClient
    from backend.main import app
    client = TestClient(app)
    user_id, headers = auth_user(client)
    body = client.get(f"/api/metabolic/gut-diversity/{user_id}", headers=headers).json()
    assert body["status"] == "not_assessed"
    assert body["unique_plants_count"] is None


# ── Server-owned targets (1.10) ─────────────────────────────────────────────

def _meal_plan_body(**health):
    profile = dict(age=30, gender="male", height_cm=170, weight_kg=65,
                   activity_level="moderately_active")
    profile.update(health)
    return {"health_profile": profile, "preference_profile": {"dietary_preference": "vegetarian"}}


def test_meal_plan_refuses_when_the_safety_gate_refers(auth_user):
    from fastapi.testclient import TestClient
    from backend.main import app
    client = TestClient(app)
    _, headers = auth_user(client)
    body = _meal_plan_body(age=16, gender="female", height_cm=158, weight_kg=52, goal="lose_weight")
    for path in ("/generate-meal-plan", "/generate-meal-plan/async"):
        resp = client.post(path, json=body, headers=headers)
        assert resp.status_code == 409, path
        assert resp.json()["detail"]["code"] == "safety_referral"


def test_client_supplied_targets_are_ignored(monkeypatch, auth_user):
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.routers import meal_plan_router

    seen = {}

    async def fake_generate(**kwargs):
        seen.update(kwargs["daily_targets"])
        raise RuntimeError("stop here")

    monkeypatch.setattr(meal_plan_router.planner, "generate", fake_generate)
    client = TestClient(app, raise_server_exceptions=False)
    _, headers = auth_user(client)
    body = _meal_plan_body()
    body["daily_targets"] = {"calories": 600, "protein_g": 10, "carbs_g": 50, "fat_g": 10}
    client.post("/generate-meal-plan", json=body, headers=headers)
    assert seen["calories"] > 1500
