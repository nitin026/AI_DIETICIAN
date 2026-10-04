"""
tests/test_upper_intake_limits.py
=================================

Regression tests for audit item 7: the derivation engine had no safety ceiling.

`UPPER_LIMIT_NUTRIENTS` contained exactly one entry, `sodium_mg`, and it was
used only for scoring. Nothing stopped a *target* from exceeding a tolerable
upper intake level, and at the extremes that is what happened: a 200 kg adult
was prescribed 60.5 mg of iron (1.34x the UL), 52.3 mg of zinc (1.31x) and
3080 mcg RAE of vitamin A (1.03x). None of those came from an observed
requirement — they came from multiplying a per-kg coefficient by 200.

Two defences, in this order:

1.  Per-kg scaling runs on adjusted body weight above BMI 30, because
    micronutrient requirements follow metabolically active tissue rather than
    adipose mass. This is the fix; it removes the over-prescription at source.
2.  Every target is then capped at its upper level. This is the guard; it
    catches whatever the model still gets wrong.

Also covered: fluid restriction in kidney disease and heart failure, which used
to be a paragraph of advice printed underneath a target of 33 ml/kg.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.services.micronutrient_models import (
    MAX_SAFE_WATER_ML,
    TOLERABLE_UPPER_LIMITS,
    PersonSpec,
    apply_upper_limit,
    build_targets,
    derive_iron,
    upper_limit_for,
)
from backend.services.nutrient_reference import score_nutrient_adequacy


def spec(**overrides) -> PersonSpec:
    base = dict(
        age=42, sex="male", weight_kg=84.0, height_cm=172.0,
        energy_kcal=2200.0, protein_g=94.0, fat_g=64.0,
    )
    base.update(overrides)
    return PersonSpec(**base)


#: The case from the audit: BMI 65, every weight-scaled nutrient over its UL.
VERY_LARGE = spec(weight_kg=200.0, height_cm=175.0, energy_kcal=2600.0,
                  protein_g=110.0, fat_g=75.0)


# ── No target may exceed its upper level ─────────────────────────────────────

def test_no_target_exceeds_its_tolerable_upper_intake_level():
    """The defect, stated directly, across a wide range of body sizes."""
    people = [
        spec(weight_kg=w, height_cm=h)
        for w, h in ((45, 150), (55, 160), (84, 172), (120, 165), (200, 175), (300, 150))
    ]
    for person in people:
        targets, _ = build_targets(person)
        for key, value in targets.items():
            limit = upper_limit_for(key, person)
            if limit is None or limit.basis != "total":
                continue
            assert value <= limit.value, (
                f"{key} = {value} exceeds the upper level of {limit.value} "
                f"at {person.weight_kg} kg / {person.height_cm} cm"
            )


@pytest.mark.parametrize("nutrient,old_value,limit", [
    ("iron_mg", 60.5, 45.0),
    ("zinc_mg", 52.3, 40.0),
    ("vitamin_a_mcg", 3080.0, 3000.0),
])
def test_the_three_nutrients_the_audit_found_over_the_limit(nutrient, old_value, limit):
    targets, provenance = build_targets(VERY_LARGE)
    assert targets[nutrient] < old_value, (
        f"{nutrient} is still at the old over-prescribed level"
    )
    assert targets[nutrient] <= limit
    assert provenance[nutrient]["upper_limit"] == limit


def test_a_capped_target_says_so_and_keeps_the_number_it_wanted():
    """A cap that silently rewrites the number teaches the reader nothing."""
    huge = spec(weight_kg=300.0, height_cm=150.0, energy_kcal=2600.0,
                protein_g=110.0, fat_g=75.0)
    _, provenance = build_targets(huge)
    iron = provenance["iron_mg"]

    assert iron["capped_at_upper_limit"] is True
    assert iron["uncapped_value"] > iron["value"]
    assert iron["upper_limit_citation"]
    assert any("CAPPED" in m for m in iron["modifiers"])


def test_normal_sized_people_are_untouched_by_the_cap():
    """The guard must not move a target that was never near the ceiling."""
    _, provenance = build_targets(spec())
    for entry in provenance.values():
        assert entry["capped_at_upper_limit"] is False
        assert entry["uncapped_value"] is None


# ── Supplemental-form limits must not cap food ───────────────────────────────

def test_supplemental_limits_do_not_cap_a_food_based_target():
    """
    The magnesium UL of 350 mg is for magnesium salts, which cause osmotic
    diarrhoea. Magnesium in food has no upper level, so capping a dietary
    target at 350 would under-prescribe every adult in the table.
    """
    targets, provenance = build_targets(spec())
    assert targets["magnesium_mg"] > 350.0
    assert provenance["magnesium_mg"]["upper_limit_basis"] == "supplemental"
    assert provenance["magnesium_mg"]["capped_at_upper_limit"] is False


def test_a_supplemental_limit_still_warns_when_the_target_passes_it():
    _, provenance = build_targets(spec())
    modifiers = provenance["magnesium_mg"]["modifiers"]
    assert any("supplement" in m.lower() for m in modifiers), modifiers


@pytest.mark.parametrize("nutrient", ["magnesium_mg", "vitamin_b9_mcg",
                                      "vitamin_b3_mg", "vitamin_e_mg"])
def test_the_supplemental_only_limits_are_the_documented_four(nutrient):
    assert TOLERABLE_UPPER_LIMITS[nutrient].basis == "supplemental"


def test_every_upper_limit_declares_a_basis_and_a_citation():
    for key, limit in TOLERABLE_UPPER_LIMITS.items():
        assert limit.basis in {"total", "supplemental"}, key
        assert limit.citation.startswith("["), key
        assert limit.value > 0, key


def test_calcium_upper_level_tightens_with_age():
    """[IOM2011] drops the calcium UL from 2500 to 2000 mg at 51 years."""
    assert upper_limit_for("calcium_mg", spec(age=40)).value == 2500.0
    assert upper_limit_for("calcium_mg", spec(age=60)).value == 2000.0


def test_sodium_is_left_alone_because_its_target_is_already_a_ceiling():
    """Applying an upper level to a limit would be a category error."""
    targets, provenance = build_targets(spec())
    assert provenance["sodium_mg"]["upper_limit"] is None
    assert targets["sodium_mg"] <= 2000.0


# ── Scaling weight: the fix, not just the guard ──────────────────────────────

def test_per_kg_scaling_uses_adjusted_weight_above_bmi_30():
    assert VERY_LARGE.bmi > 30
    assert VERY_LARGE.scaling_weight_kg < VERY_LARGE.weight_kg
    # Ideal weight plus 40% of the excess, and never below ideal.
    assert VERY_LARGE.scaling_weight_kg > VERY_LARGE.ideal_weight_kg


def test_a_person_of_normal_weight_scales_on_measured_weight():
    person = spec(weight_kg=70.0, height_cm=175.0)
    assert person.bmi < 30
    assert person.scaling_weight_kg == pytest.approx(70.0)
    assert person.weight_scaling_note() == []


def test_the_adjustment_is_disclosed_not_silent():
    _, provenance = build_targets(VERY_LARGE)
    notes = provenance["vitamin_a_mcg"]["modifiers"]
    assert any("adjusted body weight" in m for m in notes), notes
    assert provenance["iron_mg"]["inputs"]["weight_kg"] == 200.0
    assert provenance["iron_mg"]["inputs"]["scaling_weight_kg"] < 200.0


def test_targets_still_rise_with_body_size():
    """The adjustment must damp the curve, not flatten it."""
    small, _ = build_targets(spec(weight_kg=95.0, height_cm=165.0))
    large, _ = build_targets(spec(weight_kg=140.0, height_cm=165.0))
    assert large["vitamin_a_mcg"] > small["vitamin_a_mcg"]
    assert large["zinc_mg"] > small["zinc_mg"]


def test_iron_basal_loss_follows_the_scaling_weight():
    d = derive_iron(VERY_LARGE)
    assert d.inputs["basal_loss_mg"] == pytest.approx(
        0.014 * VERY_LARGE.scaling_weight_kg, rel=0.01
    )


# ── Fluid: restriction as a number ───────────────────────────────────────────

def test_kidney_disease_lowers_the_fluid_target_rather_than_annotating_it():
    """
    A target that is contraindicated for the person reading it is not made
    safe by a caveat printed underneath it.
    """
    unrestricted, _ = build_targets(spec(weight_kg=95.0, height_cm=170.0))
    restricted, provenance = build_targets(
        spec(weight_kg=95.0, height_cm=170.0, diseases=("chronic kidney disease stage 4",))
    )
    assert restricted["water_ml"] < unrestricted["water_ml"]
    assert restricted["water_ml"] == 1500.0
    assert provenance["water_ml"]["inputs"]["fluid_restricted"] is True
    assert any("FLUID RESTRICTED" in m for m in provenance["water_ml"]["modifiers"])


def test_heart_failure_gets_its_own_allowance():
    targets, _ = build_targets(
        spec(weight_kg=95.0, height_cm=170.0, diseases=("heart failure",))
    )
    assert targets["water_ml"] == 2000.0


def test_dialysis_is_tighter_than_predialysis_kidney_disease():
    on_dialysis, _ = build_targets(
        spec(weight_kg=80.0, height_cm=170.0, diseases=("ckd on haemodialysis",))
    )
    predialysis, _ = build_targets(
        spec(weight_kg=80.0, height_cm=170.0, diseases=("chronic kidney disease",))
    )
    assert on_dialysis["water_ml"] < predialysis["water_ml"]


def test_stone_prevention_does_not_override_a_fluid_restriction():
    """
    Telling a CKD patient who forms stones to drink 3 litres is the one
    combination where the old code's two rules actively collided.
    """
    targets, provenance = build_targets(spec(
        weight_kg=78.0, height_cm=158.0,
        diseases=("chronic kidney disease stage 4", "recurrent kidney stones"),
    ))
    assert targets["water_ml"] == 1500.0
    assert any("takes precedence" in m for m in provenance["water_ml"]["modifiers"])


def test_stone_formers_without_a_restriction_still_get_three_litres():
    targets, _ = build_targets(
        spec(weight_kg=70.0, height_cm=170.0, diseases=("recurrent kidney stones",))
    )
    assert targets["water_ml"] >= 3000.0


def test_fluid_is_capped_where_no_kidney_can_clear_it():
    targets, provenance = build_targets(VERY_LARGE)
    assert targets["water_ml"] <= MAX_SAFE_WATER_ML
    assert any("hyponatraemia" in m for m in provenance["water_ml"]["modifiers"])


# ── Scoring ──────────────────────────────────────────────────────────────────

def test_intake_above_an_upper_level_is_not_reported_as_adequate():
    """Three times the iron target used to score 100/100 and read 'adequate'."""
    scored = score_nutrient_adequacy(
        {"iron_mg": 25.0}, {"iron_mg": 75.0}
    )["nutrients"]["iron_mg"]

    assert scored["status"] == "excess"
    assert scored["exceeds_upper_limit"] is True
    assert scored["score"] < 100
    assert "upper intake level" in scored["warning"]


def test_an_intake_within_the_limit_scores_normally():
    scored = score_nutrient_adequacy(
        {"iron_mg": 25.0}, {"iron_mg": 25.0}
    )["nutrients"]["iron_mg"]
    assert scored["status"] == "adequate"
    assert "exceeds_upper_limit" not in scored


def test_a_supplemental_limit_never_marks_food_intake_as_excess():
    scored = score_nutrient_adequacy(
        {"magnesium_mg": 440.0}, {"magnesium_mg": 500.0}
    )["nutrients"]["magnesium_mg"]
    assert scored["status"] != "excess"
    assert scored["upper_limit_basis"] == "supplemental"


def test_apply_upper_limit_is_idempotent():
    """Running the guard twice must not cap an already-capped value again."""
    d = derive_iron(spec(weight_kg=300.0, height_cm=150.0))
    once = apply_upper_limit(spec(weight_kg=300.0, height_cm=150.0), d)
    twice = apply_upper_limit(spec(weight_kg=300.0, height_cm=150.0), once)
    assert twice.value == once.value
    assert twice.capped_at_upper_limit == once.capped_at_upper_limit


def test_no_intake_is_not_assessed_rather_than_perfect():
    """No log used to score every nutrient 100/100 'adequate'."""
    scored = score_nutrient_adequacy({"iron_mg": 25.0, "calcium_mg": 1000.0})
    assert scored["overall_score"] is None
    assert scored["assessed"] is False
    assert scored["nutrients"]["iron_mg"]["status"] == "not_assessed"
    assert scored["nutrients"]["iron_mg"]["score"] is None


def test_a_nutrient_missing_from_the_log_is_not_counted_as_met():
    scored = score_nutrient_adequacy(
        {"iron_mg": 25.0, "calcium_mg": 1000.0}, {"iron_mg": 25.0}
    )
    assert scored["nutrients"]["calcium_mg"]["status"] == "not_assessed"
    assert scored["overall_score"] == 100.0
    assert scored["assessed_count"] == 1
