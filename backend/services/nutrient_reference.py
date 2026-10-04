"""
services/nutrient_reference.py
==============================

Thin adapter between the app's request models and the micronutrient derivation
engine in `micronutrient_models.py`.

Before: this file held `BASE_MICRONUTRIENT_TARGETS`, a flat dict of 33
constants returned to every user with only two sex/age tweaks. Those were
fallback numbers.

Now: every value is computed from the person's own specifications by a
published method, and every value carries its provenance. See the module
docstring of `micronutrient_models.py` for the derivations and citations.
"""
from __future__ import annotations

from typing import Any

from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services.food_ontology import nutrition_diet
from backend.services.micronutrient_models import (
    MICRONUTRIENT_UNITS,
    REMOVED_NUTRIENTS,
    TOLERABLE_UPPER_LIMITS,
    UPPER_LIMIT_NUTRIENTS,
    PersonSpec,
    build_targets,
    carbohydrate_quality_guidance,
)

__all__ = [
    "MICRONUTRIENT_UNITS",
    "REMOVED_NUTRIENTS",
    "TOLERABLE_UPPER_LIMITS",
    "UPPER_LIMIT_NUTRIENTS",
    "FOOD_SOURCES",
    "build_person_spec",
    "build_micronutrient_targets",
    "build_micronutrient_targets_with_provenance",
    "score_nutrient_adequacy",
    "carbohydrate_quality_guidance",
]


# ---------------------------------------------------------------------------
# Indian food sources, per nutrient
# ---------------------------------------------------------------------------
# Kept deliberately Indian and household-level: these are shown to the user as
# "how do I actually eat this", so imported superfoods are useless here.

FOOD_SOURCES: dict[str, list[str]] = {
    "vitamin_a_mcg": ["carrot (gajar)", "pumpkin (kaddu)", "spinach (palak)",
                      "mango (aam)", "papaya (papita)", "drumstick leaves"],
    "vitamin_b1_mg": ["whole wheat atta", "hand-pounded rice", "toor/moong dal",
                      "groundnuts (moongphali)", "sesame (til)"],
    "vitamin_b2_mg": ["milk (doodh)", "curd (dahi)", "eggs", "mushrooms",
                      "almonds (badam)", "ragi"],
    "vitamin_b3_mg": ["groundnuts", "whole grains", "chicken", "fish",
                      "mushrooms", "bajra"],
    "vitamin_b6_mg": ["banana (kela)", "chana", "potato (aloo)", "fish",
                      "sunflower seeds", "soya"],
    "vitamin_b9_mcg": ["spinach (palak)", "amaranth leaves (chaulai)", "chana",
                       "rajma", "sprouts", "methi leaves"],
    "vitamin_b12_mcg": ["milk", "curd", "paneer", "eggs", "fish",
                        "fortified foods (essential if vegan)"],
    "vitamin_c_mg": ["amla", "guava (amrud)", "lemon (nimbu)", "orange",
                     "capsicum (shimla mirch)", "tomato"],
    "vitamin_d_iu": ["safe morning sunlight (15-20 min)", "fortified milk",
                     "egg yolk", "fatty fish (rohu, surmai)",
                     "fortified atta"],
    "vitamin_e_mg": ["sunflower seeds", "almonds", "groundnuts",
                     "mustard oil (sarson ka tel)", "wheat germ"],
    "vitamin_k_mcg": ["spinach", "methi leaves", "cabbage (patta gobhi)",
                      "broccoli", "drumstick leaves (sahjan)"],
    "calcium_mg": ["ragi (nachni)", "curd", "milk", "sesame seeds (til)",
                   "paneer", "amaranth leaves"],
    "iron_mg": ["ragi", "rajma", "chana", "garden cress seeds (halim)",
                "amaranth leaves", "cooking in an iron kadhai"],
    "magnesium_mg": ["millets (bajra, jowar, ragi)", "nuts", "pumpkin seeds",
                     "whole pulses", "leafy greens"],
    "zinc_mg": ["chana", "rajma", "pumpkin seeds", "eggs", "fish",
                "soaked and sprouted pulses (lowers phytate)"],
    "potassium_mg": ["banana", "coconut water (nariyal paani)", "dal",
                     "spinach", "sweet potato (shakarkandi)"],
    "sodium_mg": ["LIMIT: papad, pickle (achaar), namkeen, packaged snacks",
                  "use hing, jeera, dhania for flavour instead of salt",
                  "check labels on bread, sauces and instant noodles"],
    "selenium_mcg": ["eggs", "fish", "whole grains", "sunflower seeds",
                     "mushrooms"],
    "copper_mg": ["sesame seeds", "cashews (kaju)", "rajma", "chana", "cocoa"],
    "phosphorus_mg": ["dal", "milk", "curd", "eggs", "fish", "nuts"],
    "iodine_mcg": ["iodised salt", "curd", "eggs", "fish"],
    "chloride_mg": ["iodised salt (the main source, with sodium)", "tomato",
                    "celery"],
    "choline_mg": ["eggs", "soya", "milk", "fish", "groundnuts", "rajma"],
    "omega_3_g": ["flaxseed (alsi)", "chia seeds", "walnuts (akhrot)",
                  "fatty fish", "mustard oil"],
    "omega_6_g": ["sunflower oil", "sesame oil", "groundnuts", "seeds",
                  "nuts"],
    "fiber_g": ["whole pulses with skin", "millets", "vegetables",
                "fruit with skin", "salad before meals"],
    "water_ml": ["plain water", "buttermilk (chaas)", "coconut water",
                 "nimbu paani without sugar", "clear dals and soups"],
}


# ---------------------------------------------------------------------------
# Building a PersonSpec from the request models
# ---------------------------------------------------------------------------

def build_person_spec(
    profile: HealthProfile,
    *,
    energy_kcal: float,
    protein_g: float,
    fat_g: float,
    preferences: PreferenceProfile | None = None,
) -> PersonSpec:
    """
    Translate the API request models into the engine's input contract.

    `energy_kcal`, `protein_g` and `fat_g` come from the macro prescription
    that `nutrition_service` has already computed, so the energy-scaled and
    protein-coupled nutrients see the *adjusted* figures (post disease
    correction), not a raw TDEE.
    """
    diet_type = "vegetarian"
    if preferences is not None:
        raw = getattr(preferences.dietary_preference, "value",
                      preferences.dietary_preference)
        # Jain and sattvic eat like vegetarians and pescatarian and halal like
        # non-vegetarians, as far as iron, zinc and B12 absorption go.
        diet_type = nutrition_diet(str(raw))

    addictions = profile.addictions
    return PersonSpec(
        age=profile.age,
        sex=str(getattr(profile.gender, "value", profile.gender)).lower(),
        weight_kg=float(profile.weight_kg),
        height_cm=float(profile.height_cm),
        energy_kcal=float(energy_kcal),
        protein_g=float(protein_g),
        fat_g=float(fat_g),
        diet_type=diet_type,
        diseases=tuple(profile.diseases),
        medications=tuple(profile.medications),
        smoking=str(getattr(addictions.smoking, "value", addictions.smoking)),
        alcohol=str(getattr(addictions.alcohol, "value", addictions.alcohol)),
        pregnant=bool(getattr(profile, "pregnant", False)),
        lactating=bool(getattr(profile, "lactating", False)),
    )


def build_micronutrient_targets_with_provenance(
    profile: HealthProfile,
    *,
    energy_kcal: float,
    protein_g: float,
    fat_g: float,
    preferences: PreferenceProfile | None = None,
) -> tuple[dict[str, float], dict[str, dict]]:
    """Derive targets and return them alongside their full provenance."""
    spec = build_person_spec(
        profile,
        energy_kcal=energy_kcal,
        protein_g=protein_g,
        fat_g=fat_g,
        preferences=preferences,
    )
    return build_targets(spec)


def build_micronutrient_targets(
    profile: HealthProfile,
    *,
    energy_kcal: float | None = None,
    protein_g: float | None = None,
    fat_g: float | None = None,
    preferences: PreferenceProfile | None = None,
) -> dict[str, float]:
    """
    Backwards-compatible entry point.

    The original signature was `build_micronutrient_targets(profile)`. Callers
    that do not pass an energy prescription get a reasonable one derived from
    the profile so nothing breaks, but callers *should* pass the adjusted
    figures from `nutrition_service` for the energy-scaled nutrients to be
    correct.
    """
    if energy_kcal is None:
        from backend.utils.helpers import calculate_bmr, calculate_tdee

        bmr = calculate_bmr(
            profile.weight_kg, profile.height_cm, profile.age,
            str(getattr(profile.gender, "value", profile.gender)),
        )
        energy_kcal = calculate_tdee(
            bmr, str(getattr(profile.activity_level, "value",
                             profile.activity_level))
        )
    if protein_g is None:
        protein_g = 0.17 * energy_kcal / 4
    if fat_g is None:
        fat_g = 0.26 * energy_kcal / 9

    targets, _ = build_micronutrient_targets_with_provenance(
        profile,
        energy_kcal=energy_kcal,
        protein_g=protein_g,
        fat_g=fat_g,
        preferences=preferences,
    )
    return targets


# ---------------------------------------------------------------------------
# Adequacy scoring
# ---------------------------------------------------------------------------

def score_nutrient_adequacy(
    targets: dict[str, Any],
    intake: dict[str, Any] | None = None,
    provenance: dict[str, dict] | None = None,
) -> dict[str, Any]:
    """
    Score actual (or planned) intake against the derived targets.

    Ceiling nutrients (sodium) score *down* as intake rises above the limit;
    every other nutrient scores up towards its target and is capped so that
    large excesses do not inflate the overall score.

    An intake above a nutrient's tolerable upper intake level is reported as
    "excess", not as "adequate". Meeting a target and exceeding a safety
    ceiling are different facts, and scoring only against the target let the
    second one pass unmentioned: three times the iron target used to score
    100/100.
    """
    # No intake means no assessment. This used to read `intake or targets`
    # and `intake.get(key, target)`, so a person who had logged nothing --
    # or whose log lacked calcium -- was shown 100/100 "adequate". A score
    # without a measurement is an invention; it is reported as such instead.
    intake = intake or {}
    scores: dict[str, dict[str, Any]] = {}

    for key, target in targets.items():
        if not isinstance(target, (int, float)) or target <= 0:
            continue
        actual = intake.get(key)
        if not isinstance(actual, (int, float)):
            entry = {
                "target": round(float(target), 2),
                "actual": None,
                "unit": MICRONUTRIENT_UNITS.get(key, ""),
                "score": None,
                "status": "not_assessed",
                "direction": "upper_limit" if key in UPPER_LIMIT_NUTRIENTS else "target",
                "food_sources": FOOD_SOURCES.get(key, []),
            }
            if provenance and key in provenance:
                entry["label"] = provenance[key].get("label", key)
            scores[key] = entry
            continue

        if key in UPPER_LIMIT_NUTRIENTS:
            ratio = max(0.0, 1 - max(actual - target, 0) / target)
            direction = "upper_limit"
        else:
            # Capped at the target, not at 1.2x it. Dividing by 1.2 meant a
            # diet that hit its target exactly scored 83 and was labelled
            # "borderline"; you had to exceed the target by 8% to read
            # "adequate". The cap is there to stop a large excess inflating
            # the overall average, which min() alone does.
            ratio = min(actual / target, 1.0)
            direction = "target"

        if ratio >= 0.9:
            status = "adequate"
        elif ratio >= 0.75:
            status = "borderline"
        else:
            status = "low"

        entry: dict[str, Any] = {
            "target": round(float(target), 2),
            "actual": round(float(actual), 2),
            "unit": MICRONUTRIENT_UNITS.get(key, ""),
            "score": round(ratio * 100, 1),
            "status": status,
            "direction": direction,
            "food_sources": FOOD_SOURCES.get(key, []),
        }

        # Adequacy and safety are separate questions. A nutrient can be at
        # 100% of target and still be over its upper level.
        limit = TOLERABLE_UPPER_LIMITS.get(key)
        if limit is not None:
            entry["upper_limit"] = limit.value
            entry["upper_limit_basis"] = limit.basis
            entry["upper_limit_citation"] = limit.citation
            if limit.basis == "total" and actual > limit.value:
                entry["status"] = "excess"
                entry["exceeds_upper_limit"] = True
                # Score down from the ceiling, the way sodium already does, so
                # an unsafe intake cannot carry a perfect adequacy score into
                # the overall average.
                entry["score"] = round(
                    max(0.0, 1 - (actual - limit.value) / limit.value) * 100, 1
                )
                entry["warning"] = (
                    f"{actual:.0f} {entry['unit']} is above the tolerable upper "
                    f"intake level of {limit.value:g} {limit.citation}. "
                    + (limit.note or "")
                ).strip()
        if provenance and key in provenance:
            p = provenance[key]
            entry["label"] = p.get("label", key)
            entry["method"] = p.get("method")
            entry["formula"] = p.get("formula")
            entry["citation"] = p.get("citation")
            entry["rationale"] = p.get("rationale")
            entry["modifiers"] = p.get("modifiers", [])
        scores[key] = entry

    assessed = [item["score"] for item in scores.values() if item["score"] is not None]
    average = round(sum(assessed) / len(assessed), 1) if assessed else None
    return {
        "overall_score": average,
        "assessed": bool(assessed),
        "assessed_count": len(assessed),
        "nutrients": scores,
        **({} if assessed else {"note": "No intake has been logged, so adequacy was not assessed."}),
    }
