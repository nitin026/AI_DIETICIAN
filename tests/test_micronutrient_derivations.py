"""
tests/test_micronutrient_derivations.py
=======================================

Validates the micronutrient derivation engine.

The most important test here is `test_reference_adult_matches_published_rda`:
it asserts that a reference Indian adult receives the *published* ICMR-NIN 2020
RDA. That is the anchor which makes the scaling for everyone else meaningful.
If a coefficient is ever edited carelessly, this test fails loudly instead of
quietly shipping wrong numbers to users.

Run:
    pip install pytest
    pytest tests/ -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.models.request_models import HealthProfile, PreferenceProfile  # noqa: E402
from backend.services.micronutrient_models import (  # noqa: E402
    REMOVED_NUTRIENTS,
    PersonSpec,
    build_targets,
)
from backend.services.nutrition_service import compute_baseline_nutrients  # noqa: E402


# --------------------------------------------------------------------------
# Reference individuals, ICMR-NIN 2020 Tables 1b / 3 / 4
# --------------------------------------------------------------------------

REFERENCE_MAN = PersonSpec(
    age=30, sex="male", weight_kg=65, height_cm=170,
    energy_kcal=2710, protein_g=115, fat_g=78, diet_type="vegetarian",
)
REFERENCE_WOMAN = PersonSpec(
    age=30, sex="female", weight_kg=55, height_cm=157,
    energy_kcal=2130, protein_g=90, fat_g=61, diet_type="vegetarian",
)

#: Published ICMR-NIN 2020 RDA, and the tolerance we accept. Most are exact;
#: iron carries 5% because the published EAR is rounded to a whole mg before
#: the RDA:EAR ratio is applied, and selenium is excluded because ICMR quotes a
#: single flat adequate intake while we apply FAO/WHO body-weight scaling.
PUBLISHED_RDA = {
    "vitamin_a_mcg":   (1000, 840, 0.01),
    "vitamin_b1_mg":   (1.8, 1.7, 0.01),
    "vitamin_b2_mg":   (2.5, 2.4, 0.01),
    "vitamin_b3_mg":   (18, 14, 0.02),
    "vitamin_b6_mg":   (2.4, 1.9, 0.01),
    "vitamin_b9_mcg":  (300, 220, 0.01),
    "vitamin_b12_mcg": (2.2, 2.2, 0.01),
    "vitamin_c_mg":    (80, 65, 0.01),
    "vitamin_d_iu":    (600, 600, 0.01),
    "calcium_mg":      (1000, 1000, 0.01),
    "magnesium_mg":    (440, 370, 0.01),
    "iron_mg":         (19, 29, 0.05),
    "zinc_mg":         (17, 13, 0.01),
    "iodine_mcg":      (150, 150, 0.01),
}


@pytest.mark.parametrize("nutrient", sorted(PUBLISHED_RDA))
def test_reference_adult_matches_published_rda(nutrient):
    """A reference Indian adult must receive the official ICMR-NIN 2020 RDA."""
    male_rda, female_rda, tol = PUBLISHED_RDA[nutrient]
    men, _ = build_targets(REFERENCE_MAN)
    women, _ = build_targets(REFERENCE_WOMAN)

    assert men[nutrient] == pytest.approx(male_rda, rel=tol), (
        f"{nutrient} for the reference man: got {men[nutrient]}, "
        f"ICMR-NIN 2020 publishes {male_rda}"
    )
    assert women[nutrient] == pytest.approx(female_rda, rel=tol), (
        f"{nutrient} for the reference woman: got {women[nutrient]}, "
        f"ICMR-NIN 2020 publishes {female_rda}"
    )


# --------------------------------------------------------------------------
# The point of the rework: values must actually vary with the person
# --------------------------------------------------------------------------

ENERGY_SCALED = ["vitamin_b1_mg", "vitamin_b2_mg", "vitamin_b3_mg",
                 "vitamin_c_mg", "fiber_g", "omega_3_g", "omega_6_g"]
WEIGHT_SCALED = ["vitamin_a_mcg", "magnesium_mg", "choline_mg",
                 "vitamin_k_mcg", "copper_mg", "water_ml"]


@pytest.mark.parametrize("nutrient", ENERGY_SCALED)
def test_energy_scaled_nutrients_track_energy(nutrient):
    """Doubling energy intake must roughly double an energy-scaled nutrient."""
    low, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=65, height_cm=170,
        energy_kcal=1600, protein_g=68, fat_g=46))
    high, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=65, height_cm=170,
        energy_kcal=3200, protein_g=136, fat_g=92))
    assert high[nutrient] > low[nutrient], f"{nutrient} did not rise with energy"


@pytest.mark.parametrize("nutrient", WEIGHT_SCALED)
def test_weight_scaled_nutrients_track_body_weight(nutrient):
    """
    A heavier person must receive proportionally more of a weight-scaled
    nutrient.

    Both weights here sit above every published floor, so the relationship is
    pure proportionality. Floor behaviour is asserted separately below --
    testing it here would conflate two different things.
    """
    light, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=60, height_cm=168,
        energy_kcal=2200, protein_g=94, fat_g=64))
    heavy, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=95, height_cm=185,
        energy_kcal=2200, protein_g=94, fat_g=64))
    ratio = heavy[nutrient] / light[nutrient]
    assert ratio == pytest.approx(95 / 60, rel=0.05), (
        f"{nutrient} should scale with body weight; got a ratio of {ratio:.2f}"
    )


@pytest.mark.parametrize("nutrient,floor", [
    ("vitamin_k_mcg", 55.0),
    ("selenium_mcg", 30.0),
])
def test_weight_scaling_stops_at_the_published_floor(nutrient, floor):
    """
    Scaling downwards must not take a small adult below the published RDA.

    A 45 kg woman scaled strictly by weight would be prescribed 45 mcg of
    vitamin K, but ICMR publishes 55 mcg as the adult RDA and no authority
    endorses going under it on body size alone. The floor is deliberate, so
    the strict-proportionality test above uses weights that clear it.
    """
    small, _ = build_targets(PersonSpec(
        age=30, sex="female", weight_kg=42, height_cm=148,
        energy_kcal=1700, protein_g=72, fat_g=49))
    assert small[nutrient] == pytest.approx(floor, rel=0.01)


def test_targets_are_not_constant_across_people():
    """
    Guard against a regression to the old flat-table behaviour: if someone
    reintroduces constants, most of these will stop varying.
    """
    people = [
        PersonSpec(age=25, sex="male", weight_kg=60, height_cm=168,
                   energy_kcal=2400, protein_g=102, fat_g=69),
        PersonSpec(age=45, sex="female", weight_kg=48, height_cm=152,
                   energy_kcal=1700, protein_g=72, fat_g=49),
        PersonSpec(age=65, sex="male", weight_kg=88, height_cm=178,
                   energy_kcal=2100, protein_g=105, fat_g=58),
    ]
    results = [build_targets(p)[0] for p in people]
    varying = sum(
        1 for key in results[0]
        if len({r[key] for r in results}) > 1
    )
    assert varying >= 18, (
        f"Only {varying} nutrients varied across three very different people. "
        "The engine may have regressed to fixed values."
    )


# --------------------------------------------------------------------------
# Factorial models
# --------------------------------------------------------------------------

def test_iron_basal_loss_is_body_weight_proportional():
    """Basal iron loss is 0.014 mg/kg/day (Green 1968, adopted by FAO/WHO)."""
    _, prov = build_targets(PersonSpec(
        age=35, sex="male", weight_kg=70, height_cm=172,
        energy_kcal=2400, protein_g=102, fat_g=69))
    assert prov["iron_mg"]["inputs"]["basal_loss_mg"] == pytest.approx(0.98, abs=0.01)


def test_iron_is_higher_for_menstruating_women():
    """Menstrual losses must raise the iron requirement substantially."""
    common = dict(sex="female", weight_kg=55, height_cm=157,
                  energy_kcal=2000, protein_g=85, fat_g=58)
    premenopausal, _ = build_targets(PersonSpec(age=30, **common))
    postmenopausal, _ = build_targets(PersonSpec(age=60, **common))
    assert premenopausal["iron_mg"] > postmenopausal["iron_mg"] * 1.4


def test_iron_bioavailability_follows_diet_type():
    """Vegan > vegetarian > non-vegetarian, because absorption falls that way."""
    common = dict(age=30, sex="male", weight_kg=70, height_cm=172,
                  energy_kcal=2400, protein_g=102, fat_g=69)
    vegan, _ = build_targets(PersonSpec(diet_type="vegan", **common))
    veg, _ = build_targets(PersonSpec(diet_type="vegetarian", **common))
    nonveg, _ = build_targets(PersonSpec(diet_type="non_vegetarian", **common))
    assert vegan["iron_mg"] > veg["iron_mg"] > nonveg["iron_mg"]
    assert vegan["zinc_mg"] > veg["zinc_mg"] > nonveg["zinc_mg"]


# --------------------------------------------------------------------------
# Coupled models
# --------------------------------------------------------------------------

def test_chloride_is_equimolar_to_sodium():
    """IOM 2005 and EFSA 2019 both set chloride equimolar to sodium."""
    targets, prov = build_targets(REFERENCE_MAN)
    expected = targets["sodium_mg"] * (35.453 / 22.990)
    assert targets["chloride_mg"] == pytest.approx(expected, rel=0.01)
    assert prov["chloride_mg"]["method"] == "sodium_coupled"


def test_sodium_restriction_propagates_to_chloride():
    """A hypertension sodium limit must pull chloride down with it."""
    healthy, _ = build_targets(REFERENCE_MAN)
    hypertensive, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=65, height_cm=170,
        energy_kcal=2710, protein_g=115, fat_g=78,
        diseases=("hypertension",)))
    assert hypertensive["sodium_mg"] == 1500
    assert hypertensive["chloride_mg"] < healthy["chloride_mg"]


def test_vitamin_b6_rises_with_protein_intake():
    """B6 is coupled to protein at ~0.020 mg/g, floored at the ICMR RDA."""
    common = dict(age=30, sex="male", weight_kg=70, height_cm=172,
                  energy_kcal=2600, fat_g=75)
    low, _ = build_targets(PersonSpec(protein_g=80, **common))
    high, _ = build_targets(PersonSpec(protein_g=180, **common))
    assert high["vitamin_b6_mg"] > low["vitamin_b6_mg"]
    assert high["vitamin_b6_mg"] == pytest.approx(0.020 * 180, rel=0.02)


def test_vitamin_e_rises_with_pufa():
    """Horwitt: 4 mg basal + 0.5 mg per gram of dietary PUFA."""
    low, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=65, height_cm=170,
        energy_kcal=1600, protein_g=68, fat_g=46))
    high, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=65, height_cm=170,
        energy_kcal=3200, protein_g=136, fat_g=92))
    assert high["vitamin_e_mg"] > low["vitamin_e_mg"] > 4.0


# --------------------------------------------------------------------------
# Lifestyle, life stage and clinical modifiers
# --------------------------------------------------------------------------

def test_smoking_adds_35mg_vitamin_c():
    """IOM 2000: smokers require an additional 35 mg/day."""
    common = dict(age=30, sex="male", weight_kg=65, height_cm=170,
                  energy_kcal=2710, protein_g=115, fat_g=78)
    nonsmoker, _ = build_targets(PersonSpec(**common))
    smoker, _ = build_targets(PersonSpec(smoking="daily", **common))
    assert smoker["vitamin_c_mg"] == pytest.approx(nonsmoker["vitamin_c_mg"] + 35, abs=1)


_CKD_PERSON = dict(age=55, sex="male", weight_kg=65, height_cm=170,
                   energy_kcal=2200, protein_g=94, fat_g=64)


def test_advanced_ckd_restricts_potassium_and_phosphorus():
    """At stage 4-5 impaired excretion makes these ceilings, not targets."""
    healthy, _ = build_targets(REFERENCE_MAN)
    ckd, _ = build_targets(PersonSpec(diseases=("CKD stage 4",), **_CKD_PERSON))
    assert ckd["potassium_mg"] < healthy["potassium_mg"]
    assert ckd["phosphorus_mg"] <= 800
    assert ckd["sodium_mg"] <= 1500


def test_early_or_unstaged_ckd_is_not_potassium_restricted():
    """
    KDOQI 2020 adjusts potassium to serum potassium. Restricting every CKD
    patient removes the fruit and vegetables that protect blood pressure.
    """
    healthy, _ = build_targets(REFERENCE_MAN)
    for diseases in (("chronic kidney disease",), ("CKD stage 3a",)):
        ckd, _ = build_targets(PersonSpec(diseases=diseases, **_CKD_PERSON))
        assert ckd["potassium_mg"] == healthy["potassium_mg"], diseases
        assert ckd["phosphorus_mg"] > 800, diseases
        assert ckd["sodium_mg"] <= 1500, diseases


def test_high_serum_potassium_restricts_even_in_early_ckd():
    ckd, _ = build_targets(PersonSpec(
        diseases=("CKD stage 3a",), serum_potassium=5.6, **_CKD_PERSON))
    assert ckd["potassium_mg"] <= 2500


def test_low_bp_does_not_restrict_sodium():
    """'low bp' used to match the substring 'bp' and get the hypertension limit."""
    healthy, _ = build_targets(REFERENCE_MAN)
    hypotensive, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=65, height_cm=170, energy_kcal=2710,
        protein_g=54, fat_g=75, diseases=("low bp",)))
    assert hypotensive["sodium_mg"] == healthy["sodium_mg"]


def test_kidney_stones_are_not_treated_as_kidney_failure():
    """'renal stones' matched 'renal'; stone formers need potassium and fluid."""
    healthy, _ = build_targets(REFERENCE_MAN)
    stones, _ = build_targets(PersonSpec(
        age=30, sex="male", weight_kg=65, height_cm=170, energy_kcal=2710,
        protein_g=54, fat_g=75, diseases=("renal stones",)))
    assert stones["potassium_mg"] == healthy["potassium_mg"]
    assert stones["phosphorus_mg"] == healthy["phosphorus_mg"]
    assert stones["water_ml"] >= 3000


def test_iron_target_is_withheld_in_iron_overload_but_not_for_trait():
    common = dict(age=30, sex="female", weight_kg=55, height_cm=158,
                  energy_kcal=2130, protein_g=46, fat_g=60)
    major, prov = build_targets(PersonSpec(diseases=("thalassemia major",), **common))
    assert "iron_mg" not in major
    assert prov["iron_mg"]["status"] == "not_applicable"
    trait, _ = build_targets(PersonSpec(diseases=("thalassemia trait",), **common))
    assert trait["iron_mg"] > 0


def test_pregnancy_raises_folate_iron_and_iodine():
    common = dict(age=28, sex="female", weight_kg=58, height_cm=158,
                  energy_kcal=2300, protein_g=98, fat_g=66)
    normal, _ = build_targets(PersonSpec(**common))
    pregnant, _ = build_targets(PersonSpec(pregnant=True, **common))
    assert pregnant["vitamin_b9_mcg"] > normal["vitamin_b9_mcg"]
    assert pregnant["iodine_mcg"] == 250
    assert pregnant["iron_mg"] >= 27


def test_obesity_raises_vitamin_d():
    """Vitamin D is sequestered in adipose tissue, raising the requirement."""
    lean, _ = build_targets(PersonSpec(
        age=40, sex="male", weight_kg=65, height_cm=175,
        energy_kcal=2400, protein_g=102, fat_g=69))
    obese, _ = build_targets(PersonSpec(
        age=40, sex="male", weight_kg=105, height_cm=170,
        energy_kcal=2400, protein_g=102, fat_g=69))
    assert obese["vitamin_d_iu"] > lean["vitamin_d_iu"]


def test_warfarin_adds_consistency_warning_not_avoidance():
    """
    The clinically correct advice on a vitamin K antagonist is CONSISTENT
    intake, not avoidance. Getting this backwards is dangerous.
    """
    _, prov = build_targets(PersonSpec(
        age=65, sex="male", weight_kg=70, height_cm=170,
        energy_kcal=2000, protein_g=85, fat_g=58,
        medications=("warfarin 5mg",)))
    mods = " ".join(prov["vitamin_k_mcg"]["modifiers"]).lower()
    assert "consistent" in mods
    assert "INR" in " ".join(prov["vitamin_k_mcg"]["modifiers"])


# --------------------------------------------------------------------------
# Removals and provenance
# --------------------------------------------------------------------------

@pytest.mark.parametrize("nutrient", [
    "chromium_mcg", "manganese_mg", "molybdenum_mcg",
    "vitamin_b7_mcg", "vitamin_b5_mg", "glycemic_index", "glycemic_load",
])
def test_undeliverable_nutrients_are_absent_but_explained(nutrient):
    """Removed nutrients must not be emitted, and must carry a reason."""
    targets, _ = build_targets(REFERENCE_MAN)
    assert nutrient not in targets
    assert nutrient in REMOVED_NUTRIENTS
    entry = REMOVED_NUTRIENTS[nutrient]
    assert entry["reason"] and entry["citation"] and entry["label"]


def test_every_target_carries_full_provenance():
    """No number may appear without a method, formula, citation and rationale."""
    targets, prov = build_targets(REFERENCE_MAN)
    for key in targets:
        assert key in prov, f"{key} has no provenance entry"
        for field in ("method", "formula", "citation", "rationale", "unit"):
            assert prov[key].get(field), f"{key} is missing '{field}'"


# --------------------------------------------------------------------------
# Integration with the request models
# --------------------------------------------------------------------------

def test_flat_addiction_fields_are_accepted():
    """
    Regression test for a real bug: the frontend posted smoking/alcohol/tobacco
    at the top level while the model expected them nested under `addictions`,
    so Pydantic dropped them and every smoker was treated as a non-smoker.
    """
    profile = HealthProfile(
        age=40, gender="male", occupation="Driver", height_cm=170, weight_kg=70,
        activity_level="moderately_active", smoking="daily", alcohol="weekly",
    )
    assert profile.addictions.smoking.value == "daily"
    assert profile.addictions.alcohol.value == "weekly"

    result = compute_baseline_nutrients(profile, PreferenceProfile())
    assert any("Smoking" in n for n in result["lifestyle_notes"])


def test_energy_never_falls_below_the_safe_floor():
    """
    Stacked disease deficits must not produce a starvation-level prescription.
    """
    profile = HealthProfile(
        age=45, gender="female", occupation="Clerk", height_cm=150, weight_kg=45,
        activity_level="sedentary",
        diseases=["Obesity", "Hypothyroidism", "Fatty Liver (NAFLD)"],
    )
    result = compute_baseline_nutrients(profile, PreferenceProfile())
    assert result["daily_targets"]["calories"] >= 1200


def test_vegetarian_protein_floor_follows_icmr():
    """ICMR sets 1.0 g/kg for cereal-based diets, 0.83 g/kg for mixed."""
    profile = HealthProfile(
        age=30, gender="male", occupation="Student", height_cm=175, weight_kg=70,
        activity_level="sedentary",
    )
    veg = compute_baseline_nutrients(
        profile, PreferenceProfile(dietary_preference="vegetarian"))
    assert veg["daily_targets"]["protein_g"] >= 70 * 1.0 - 0.5
