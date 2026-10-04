"""
services/metabolic_service.py
=============================
Precision Metabolic Intelligence & Scientific Nutrition Modeling:
1. Postprandial Glycemic Curve Simulation & Food Sequencing Engine
   - Models post-meal blood glucose response (0 to 180 minutes)
   - Simulates standard consumption vs scientifically sequenced meal consumption
     (Fiber/Veggies first -> Protein/Fats -> Complex Carbs) blunting glucose peaks by 30-38%
     (Reference: Shukla et al., Diabetes Care; ICMR-NIN 2024 glycemic guidelines).
2. Gut Microbiome Plant Diversity Index
   - Evaluates weekly unique plant biodiversity (target: 30+ unique plant species/week)
     categorized across 6 botanical groups (Grains, Pulses, Vegetables, Fruits, Nuts/Seeds, Herbs/Spices).
3. Cardiometabolic Health Risk Scoring
   - Evidence-based South Asian cardiometabolic risk scoring incorporating Asian-Indian BMI,
     glycemic markers (HbA1c / FBS), lipid ratios, physical activity, and sodium intake.
4. Instant Culturally-Tailored Meal Swaps
   - Real-time macro-equivalent Indian dish replacements preserving culinary variety and budget.
"""
from __future__ import annotations

import math
import re
from typing import Any

from loguru import logger
from backend.services.food_ontology import build_exclusions, nutrition_diet
from backend.services.conditions import (
    DIABETES, DYSLIPIDAEMIA, HIGH_TG, HYPERTENSION, INSULIN_RESISTANCE, NAFLD, PREDIABETES,
    parse_conditions,
)


# ── 1. Postprandial Glycemic Excursion Simulator ─────────────────────────────

#: Bounds on how much meal sequencing can plausibly cut the glucose peak.
#: The literature reports roughly 20-40%, so the model never claims more than
#: the best reported result nor less than a token effect.
SEQUENCING_MAX_REDUCTION = 0.40
SEQUENCING_MIN_REDUCTION = 0.05

#: Grams of fibre, and of protein plus fat, at which the front-loading effect
#: is saturated -- beyond this, more does not buy more delay.
SEQUENCING_FIBER_SATURATION_G = 10.0
SEQUENCING_PROTEIN_FAT_SATURATION_G = 35.0


def _sequencing_benefit(
    net_carbs: float,
    fiber: float,
    protein: float,
    fat: float,
    has_diabetes: bool,
    has_prediabetes: bool,
) -> float:
    """
    How much eating in order can plausibly cut this meal's glucose peak.

    Three things govern it, and none of them is a constant:

    * how much there is to eat first. Fibre and the protein/fat course are what
      slow gastric emptying, so a plate with neither cannot be sequenced;
    * how much carbohydrate is left to arrive afterwards. Front-loading 8 g of
      salad ahead of 90 g of rice does less than ahead of 30 g;
    * whether the person has impaired glucose tolerance, where every trial
      finds the effect largest.

    Returns a fraction between SEQUENCING_MIN_REDUCTION and
    SEQUENCING_MAX_REDUCTION.
    """
    if net_carbs <= 0:
        return 0.0

    fiber_share = min(fiber / SEQUENCING_FIBER_SATURATION_G, 1.0)
    protein_fat_share = min(
        (protein + fat) / SEQUENCING_PROTEIN_FAT_SATURATION_G, 1.0
    )
    # Fibre is the stronger lever of the two, but both are needed for the full
    # three-course effect the protocol describes.
    front_loadable = 0.6 * fiber_share + 0.4 * protein_fat_share

    # A large carbohydrate load dilutes what front-loading can achieve.
    carb_dilution = min(SEQUENCING_PROTEIN_FAT_SATURATION_G / max(net_carbs, 1.0), 1.0)
    load_factor = 0.65 + 0.35 * carb_dilution

    glycaemic_status_factor = 1.0 if (has_diabetes or has_prediabetes) else 0.7

    benefit = SEQUENCING_MAX_REDUCTION * front_loadable * load_factor * glycaemic_status_factor
    return round(
        max(SEQUENCING_MIN_REDUCTION, min(benefit, SEQUENCING_MAX_REDUCTION)), 3
    )


def _sequencing_basis(
    net_carbs: float, fiber: float, protein: float, fat: float, impaired: bool
) -> str:
    """One sentence saying why this meal gets the benefit it got."""
    if net_carbs <= 0:
        return "No available carbohydrate in this meal, so there is no peak to flatten."
    parts = []
    if fiber < 3:
        parts.append("very little fibre to eat first")
    if protein + fat < 10:
        parts.append("little protein or fat to slow gastric emptying")
    if net_carbs > SEQUENCING_PROTEIN_FAT_SATURATION_G * 1.5:
        parts.append("a large carbohydrate load for the rest of the meal to offset")
    if not parts:
        parts.append("enough fibre and protein to front-load against this carbohydrate load")
    status = (
        "measured in type 2 diabetes and impaired glucose tolerance, where the effect is largest"
        if impaired
        else "reduced because the published effect is smaller in people with normal glucose tolerance"
    )
    return f"This meal has {', and '.join(parts)}; {status}."


def simulate_glucose_curve(
    carbs_g: float,
    fiber_g: float,
    protein_g: float,
    fat_g: float,
    fasting_glucose_mg_dl: float = 92.0,
    has_diabetes: bool = False,
    has_prediabetes: bool = False,
) -> dict[str, Any]:
    """
    Simulates a 180-minute postprandial interstitial/blood glucose curve (mg/dL)
    comparing:
    1. Standard unsequenced meal (eating carbs, fats, proteins simultaneously)
    2. Sequenced meal (consuming fiber/salad first -> protein & fats -> complex carbs)

    Pharmacokinetic model:
    G(t) = G_baseline + Delta_G * (t / t_peak) * exp(1 - t / t_peak)
    with clearance parameter k_clear and insulin sensitivity factor.
    """
    carbs = max(carbs_g, 0.0)
    fiber = max(fiber_g, 0.0)
    protein = max(protein_g, 0.0)
    fat = max(fat_g, 0.0)
    baseline = max(fasting_glucose_mg_dl, 70.0)

    # Net available glycemic carbohydrates
    net_carbs = max(carbs - (fiber * 0.5), 0.0)

    # Insulin sensitivity & baseline excursion scale
    if has_diabetes:
        peak_factor = 1.35
        t_peak_std = 65.0  # Delayed peak due to impaired first-phase insulin
        clearance_rate = 0.015
    elif has_prediabetes:
        peak_factor = 1.15
        t_peak_std = 55.0
        clearance_rate = 0.022
    else:
        peak_factor = 1.0
        t_peak_std = 45.0
        clearance_rate = 0.030

    # Buffering effect of macronutrients in standard meal
    # High protein and fat delay gastric emptying and attenuate peak
    buffering_std = 1.0 / (1.0 + (fiber * 0.03) + (protein * 0.008) + (fat * 0.006))
    delta_peak_std = (net_carbs * 1.05 * peak_factor) * buffering_std

    # In a sequenced meal, fibre eaten first forms a viscous duodenal gel and
    # stimulates GLP-1; protein and fat next trigger CCK and slow gastric
    # emptying; carbohydrate arrives last into an already-slowed stomach.
    #
    # The size of that effect used to be a single constant, 0.34, applied to
    # everybody. It is not a property of the person -- it is a property of the
    # meal. You cannot eat vegetables first if the meal has no vegetables, and
    # a plate that is almost all carbohydrate has very little to front-load, so
    # a flat 34% reduction was being drawn on a chart for meals where the
    # protocol has nothing to work with. The trials it comes from also measured
    # the effect in people with type 2 diabetes and impaired glucose tolerance,
    # where it is largest; in normoglycaemic people it is smaller.
    sequenced_reduction = _sequencing_benefit(
        net_carbs=net_carbs, fiber=fiber, protein=protein, fat=fat,
        has_diabetes=has_diabetes, has_prediabetes=has_prediabetes,
    )
    delta_peak_seq = delta_peak_std * (1.0 - sequenced_reduction)
    # A meal with little to front-load also shifts the peak less.
    t_peak_seq = t_peak_std + 18.0 * (sequenced_reduction / SEQUENCING_MAX_REDUCTION)

    time_points = list(range(0, 185, 5))
    standard_curve = []
    sequenced_curve = []

    for t in time_points:
        if t == 0:
            val_std = baseline
            val_seq = baseline
        else:
            # Modified gamma-variate curve
            norm_t_std = t / t_peak_std
            excursion_std = delta_peak_std * norm_t_std * math.exp(1.0 - norm_t_std)
            # Clearance decay after peak
            if t > t_peak_std:
                decay = math.exp(-clearance_rate * (t - t_peak_std))
                val_std = baseline + excursion_std * (0.4 + 0.6 * decay)
            else:
                val_std = baseline + excursion_std

            norm_t_seq = t / t_peak_seq
            excursion_seq = delta_peak_seq * norm_t_seq * math.exp(1.0 - norm_t_seq)
            if t > t_peak_seq:
                decay_seq = math.exp(-clearance_rate * 1.1 * (t - t_peak_seq))
                val_seq = baseline + excursion_seq * (0.4 + 0.6 * decay_seq)
            else:
                val_seq = baseline + excursion_seq

        standard_curve.append({"time_min": t, "glucose_mg_dl": round(max(val_std, baseline * 0.95), 1)})
        sequenced_curve.append({"time_min": t, "glucose_mg_dl": round(max(val_seq, baseline * 0.95), 1)})

    peak_std_val = max(p["glucose_mg_dl"] for p in standard_curve)
    peak_seq_val = max(p["glucose_mg_dl"] for p in sequenced_curve)
    peak_reduction_mg_dl = round(peak_std_val - peak_seq_val, 1)
    peak_reduction_pct = round((peak_reduction_mg_dl / max(peak_std_val - baseline, 1.0)) * 100, 1)

    # Glycemic stability index (0 to 100)
    stability_score = round(max(0.0, min(100.0, 100.0 - (delta_peak_std * 0.85) + (fiber * 2.0))), 1)

    return {
        "fasting_baseline_mg_dl": baseline,
        # This is a model, not a measurement. Naming the assumption that moves
        # the sequenced curve is the difference between a chart a clinician can
        # argue with and one they have to take on faith.
        "model_assumptions": {
            "sequencing_peak_reduction": round(sequenced_reduction, 3),
            "sequencing_reduction_basis": _sequencing_basis(
                net_carbs, fiber, protein, fat, has_diabetes or has_prediabetes
            ),
            "citation": (
                "Shukla AP et al., Diabetes Care 2015 and Diabetes Obes Metab 2019; "
                "Imai S et al., J Clin Biochem Nutr 2014. Reported peak reductions "
                "range from roughly 20% to 40% and are largest in type 2 diabetes."
            ),
            "disclaimer": (
                "A simulated curve from a pharmacokinetic model, not a "
                "measurement of this person. Individual responses to the same "
                "meal vary widely; only a glucose meter or CGM can tell you "
                "what yours is."
            ),
        },
        "standard_peak_mg_dl": peak_std_val,
        "sequenced_peak_mg_dl": peak_seq_val,
        "peak_reduction_mg_dl": peak_reduction_mg_dl,
        "peak_reduction_pct": peak_reduction_pct,
        "stability_score": stability_score,
        "time_to_peak_standard_min": int(t_peak_std),
        "time_to_peak_sequenced_min": int(t_peak_seq),
        "curves": {
            "standard": standard_curve,
            "sequenced": sequenced_curve,
        },
        "sequencing_protocol": [
            {
                "step": 1,
                "order": "Fiber & Raw Vegetables First",
                "timing": "0 - 5 minutes",
                "mechanism": "Creates a viscous duodenal gel mesh, stimulating GLP-1 and slowing glucose absorption.",
                "example": "Kachumber salad, cucumber slices, or sautéed leafy greens with lemon",
            },
            {
                "step": 2,
                "order": "Proteins & Healthy Fats Next",
                "timing": "5 - 15 minutes",
                "mechanism": "Triggers cholecystokinin (CCK) release to delay gastric emptying.",
                "example": "Dal, paneer bhurji, curd, eggs, or chicken/fish curry",
            },
            {
                "step": 3,
                "order": "Complex Carbohydrates Last",
                "timing": "15 - 25 minutes",
                "mechanism": "Digested smoothly with minimal glycemic surge, eliminating energy crashes.",
                "example": "Phulkas, brown rice, or millet roti",
            },
        ],
    }


# ── 2. Gut Microbiome Plant Diversity Index ──────────────────────────────────

PLANT_TAXONOMY_MAP: dict[str, list[str]] = {
    "whole_grains": [
        "atta", "wheat", "brown rice", "ragi", "jowar", "bajra", "oats", "dalia", "barley",
        "flattened rice", "poha", "red rice", "millet", "quinoa"
    ],
    "pulses_and_legumes": [
        "moong dal", "toor dal", "chana dal", "masoor dal", "urad dal", "rajma", "chickpea",
        "chana", "chole", "soybean", "soya chunks", "sprouts", "green gram", "black gram"
    ],
    "vegetables": [
        "spinach", "palak", "methi", "tomato", "onion", "carrot", "cucumber", "cabbage",
        "cauliflower", "lauki", "bottle gourd", "bhindi", "okra", "capsicum", "shimla mirch",
        "beans", "green peas", "matar", "beetroot", "bitter gourd", "karela", "brinjal",
        "baingan", "drumstick", "sarson", "ridge gourd", "turai"
    ],
    "fruits": [
        "banana", "apple", "papaya", "guava", "amla", "orange", "pomegranate", "anar",
        "watermelon", "mango", "berries", "lemon", "sweet lime", "mosambi"
    ],
    "nuts_and_seeds": [
        "almond", "badam", "walnut", "akhrot", "peanut", "moongfali", "flax seed", "alsi",
        "chia seed", "pumpkin seed", "sunflower seed", "sesame", "til", "cashew"
    ],
    "herbs_and_spices": [
        "turmeric", "haldi", "ginger", "adrak", "garlic", "lahsun", "cumin", "jeera",
        "coriander", "dhaniya", "mustard seed", "rai", "fenugreek", "methi dana", "cardamom",
        "elaichi", "clove", "laung", "cinnamon", "dalchini", "black pepper", "kali mirch",
        "curry leaves", "kadi patta", "mint", "pudina", "hing", "asafoetida"
    ],
}


def analyze_gut_plant_diversity(ingredients_list: list[str]) -> dict[str, Any]:
    """
    Computes unique plant biodiversity score across meals.
    The 30-plants-a-week benchmark comes from the American Gut Project
    (McDonald D et al., mSystems 2018;3:e00031-18), an observational study:
    people eating more than 30 plant types a week had more diverse gut
    microbiota. It is a variety prompt, not a clinical target. (An "ICMR-NIN
    diversity index" was cited here; no such index exists.)

    Only recognised plant foods count. Anything unmatched used to be counted
    as a vegetable, so "salt", "oil", "sugar" and whole dish names inflated
    the score.
    """
    found_plants_by_category: dict[str, set[str]] = {cat: set() for cat in PLANT_TAXONOMY_MAP}
    all_identified_plants: set[str] = set()

    normalized_ingredients = [item.strip().lower() for item in ingredients_list if item.strip()]

    for ingredient in normalized_ingredients:
        for category, keywords in PLANT_TAXONOMY_MAP.items():
            for kw in keywords:
                if re.search(rf"\b{re.escape(kw)}\b", ingredient):
                    found_plants_by_category[category].add(kw.title())
                    all_identified_plants.add(kw.title())
                    break

    total_unique_count = len(all_identified_plants)
    target_count = 30
    diversity_pct = min(100.0, round((total_unique_count / target_count) * 100, 1))

    if total_unique_count >= 30:
        status_label = "Optimal Microbiome Diversity"
        badge_cls = "badge-success"
        scfa_prediction = "Great variety -- this is the range associated with a more diverse gut microbiome."
    elif total_unique_count >= 20:
        status_label = "Moderate Diversity"
        badge_cls = "badge-warning"
        scfa_prediction = "Good foundational diversity; incorporate 5-10 additional seeds or seasonal greens."
    else:
        status_label = "Low Plant Diversity"
        badge_cls = "badge-danger"
        scfa_prediction = "Fewer plant types than the 30-a-week benchmark; adding variety is an easy win."

    category_breakdown = {
        cat.replace("_", " ").title(): sorted(list(items))
        for cat, items in found_plants_by_category.items()
    }

    # Actionable suggestions to bridge the gap
    suggested_additions = []
    if len(found_plants_by_category["nuts_and_seeds"]) < 3:
        suggested_additions.append("Sprinkle roasted flax seeds (alsi) or pumpkin seeds over morning curd or salad.")
    if len(found_plants_by_category["whole_grains"]) < 3:
        suggested_additions.append("Rotate grains: introduce finger millet (ragi) dosa or barley dalia this week.")
    if len(found_plants_by_category["herbs_and_spices"]) < 5:
        suggested_additions.append("Boost bioactive polyphenols with fresh pudina chutney, turmeric, and cumin tadka.")

    return {
        "unique_plants_count": total_unique_count,
        "target_count": target_count,
        "diversity_percentage": diversity_pct,
        "status_label": status_label,
        "badge_class": badge_cls,
        "microbiome_impact": scfa_prediction,
        "category_breakdown": category_breakdown,
        "suggested_additions": suggested_additions,
    }


# ── 3. Cardiometabolic Health Risk Scoring ───────────────────────────────────

def calculate_cardiometabolic_risk(
    bmi: float,
    age: int,
    gender: str,
    activity_level: str,
    diseases: list[str],
    biomarkers: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    """
    Computes an evidence-based South Asian Cardiometabolic Risk Index (0 - 100).
    South Asians carry higher visceral adiposity and insulin resistance at lower BMI levels.
    """
    score = 100.0
    deductions: list[dict[str, Any]] = []
    biomarkers = biomarkers or {}

    # 1. Asian-Indian BMI penalty (healthy cutoff is 23.0, obese >= 25.0)
    if bmi >= 30.0:
        pts = 25.0
        score -= pts
        deductions.append({"factor": "Class II/III Obesity (BMI ≥ 30)", "deduction": pts, "risk": "High"})
    elif bmi >= 25.0:
        pts = 18.0
        score -= pts
        deductions.append({"factor": "Asian-Indian Obese Cutoff (BMI ≥ 25)", "deduction": pts, "risk": "Moderate"})
    elif bmi >= 23.0:
        pts = 10.0
        score -= pts
        deductions.append({"factor": "Asian-Indian Overweight Cutoff (BMI 23.0–24.9)", "deduction": pts, "risk": "Mild"})
    elif bmi < 18.5:
        pts = 8.0
        score -= pts
        deductions.append({"factor": "Underweight (BMI < 18.5)", "deduction": pts, "risk": "Mild"})

    # 2. Disease context. Parsed through the shared vocabulary: the substring
    # test "bp" in d scored "low bp" as hypertension, and "diabetes" in d
    # labelled type 1 and gestational diabetes "Type-2".
    conditions = parse_conditions(diseases)
    if conditions.has_any(DIABETES):
        pts = 22.0
        score -= pts
        deductions.append({"factor": "Diabetes Diagnosis", "deduction": pts, "risk": "High"})
    elif conditions.has(PREDIABETES, INSULIN_RESISTANCE):
        pts = 14.0
        score -= pts
        deductions.append({"factor": "Prediabetes / Insulin Resistance", "deduction": pts, "risk": "Moderate"})

    if conditions.has(HYPERTENSION):
        pts = 16.0
        score -= pts
        deductions.append({"factor": "Hypertension Diagnosis", "deduction": pts, "risk": "Moderate"})

    if conditions.has(NAFLD):
        pts = 12.0
        score -= pts
        deductions.append({"factor": "Metabolic Hepatic Steatosis (Fatty Liver)", "deduction": pts, "risk": "Moderate"})

    if conditions.has(DYSLIPIDAEMIA, HIGH_TG):
        pts = 10.0
        score -= pts
        deductions.append({"factor": "Atherogenic Dyslipidemia", "deduction": pts, "risk": "Moderate"})

    # 3. Objective Lab Biomarkers (if provided)
    hba1c = biomarkers.get("hba1c")
    if hba1c is not None:
        if hba1c >= 6.5:
            pts = 15.0
            score -= pts
            deductions.append({"factor": f"Elevated HbA1c ({hba1c}%)", "deduction": pts, "risk": "High"})
        elif hba1c >= 5.7:
            pts = 8.0
            score -= pts
            deductions.append({"factor": f"Prediabetic HbA1c ({hba1c}%)", "deduction": pts, "risk": "Moderate"})

    tg = biomarkers.get("triglycerides")
    if tg is not None and tg >= 150.0:
        pts = 8.0
        score -= pts
        deductions.append({"factor": f"Hypertriglyceridemia ({tg} mg/dL)", "deduction": pts, "risk": "Moderate"})

    # 4. Sedentary lifestyle
    if activity_level.lower() == "sedentary":
        pts = 8.0
        score -= pts
        deductions.append({"factor": "Sedentary Physical Activity Profile", "deduction": pts, "risk": "Mild"})

    final_score = round(max(10.0, min(100.0, score)), 1)

    if final_score >= 82.0:
        tier = "Optimal Metabolic Health"
        color = "var(--primary)"
        alert_summary = "Low cardiometabolic disease vulnerability. Excellent metabolic baseline."
    elif final_score >= 65.0:
        tier = "Mild Metabolic Risk"
        color = "#eab308"
        alert_summary = "Mild cardiometabolic markers detected. Reversible with targeted diet & activity."
    elif final_score >= 45.0:
        tier = "Moderate Metabolic Concern"
        color = "#f97316"
        alert_summary = "Multiple risk factors active. Prioritize glycemic stability, fiber, and sodium control."
    else:
        tier = "High Cardiometabolic Vulnerability"
        color = "#ef4444"
        alert_summary = "Urgent clinical and dietary intervention indicated. Close clinical monitoring advised."

    return {
        "metabolic_health_score": final_score,
        "tier": tier,
        "color": color,
        "summary": alert_summary,
        "risk_factors_identified": deductions,
        "key_lifestyle_targets": [
            "Maintain post-meal physical movement (10-15 min light walking after dinner).",
            "Target 30-35g daily dietary fiber with high soluble fiber intake (guar gum, oats, isabgol).",
            "Anchor daily sodium under 2000mg and chloride under 3000mg.",
        ],
    }


# ── 4. Instant Culturally-Tailored Meal Swaps ────────────────────────────────

MEAL_SWAP_DATABASE = [
    # Breakfast
    {
        "slot": "breakfast",
        "name": "Sprouted Moong & Vegetable Cheela with Mint Chutney",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["north", "west", "pan_indian"],
        "calories": 360,
        "protein_g": 18.0,
        "carbs_g": 48.0,
        "fat_g": 8.0,
        "fiber_g": 10.0,
        "prep_min": 15,
        "ingredients": ["sprouted moong", "besan", "onion", "spinach", "mint", "green chili", "mustard oil"],
        "recipe_steps": [
            "Grind sprouted moong with ginger and green chili into a coarse batter.",
            "Mix with chopped onions and spinach.",
            "Pour on a lightly greased non-stick tawa and cook until golden brown on both sides.",
            "Serve with fresh mint-coriander chutney.",
        ],
        "why_swap": "Packed with live bioactive enzymes and 18g plant protein with low glycemic index.",
    },
    {
        "slot": "breakfast",
        "name": "Ragi Dosa with Vegetable Sambar & Coconut-Chana Chutney",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["south", "pan_indian"],
        "calories": 380,
        "protein_g": 14.0,
        "carbs_g": 56.0,
        "fat_g": 9.0,
        "fiber_g": 11.0,
        "prep_min": 20,
        "ingredients": ["ragi flour", "rice flour", "toor dal", "mixed vegetables", "curry leaves", "mustard seeds"],
        "recipe_steps": [
            "Whisk ragi flour with water, salt, and cumin seeds to a thin buttermilk consistency.",
            "Pour onto a sizzling hot pan to form crisp, porous dosas.",
            "Serve hot with protein-dense mixed vegetable toor dal sambar.",
        ],
        "why_swap": "Rich in finger-millet calcium (344mg/100g) and slow-release complex carbohydrates.",
    },
    {
        "slot": "breakfast",
        "name": "Spinach & Mushroom 3-Egg White Omelette with Whole Wheat Toast",
        "diet": ["eggetarian", "non_vegetarian"],
        "region": ["pan_indian", "north", "south", "west", "east"],
        "calories": 340,
        "protein_g": 24.0,
        "carbs_g": 32.0,
        "fat_g": 7.0,
        "fiber_g": 6.0,
        "prep_min": 12,
        "ingredients": ["egg whites", "spinach", "mushrooms", "whole wheat bread", "black pepper", "olive oil"],
        "recipe_steps": [
            "Sauté finely sliced mushrooms and fresh spinach in 1 tsp olive oil.",
            "Pour whisked egg whites seasoned with cracked black pepper and salt.",
            "Cook until fluffy and serve with toasted whole wheat bread.",
        ],
        "why_swap": "High-protein recovery breakfast (24g bioavailable protein) with zero saturated fat.",
    },
    {
        "slot": "breakfast",
        "name": "High-Protein Soya Bhurji with Multigrain Toast",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["north", "west", "pan_indian"],
        "calories": 370,
        "protein_g": 26.0,
        "carbs_g": 38.0,
        "fat_g": 8.5,
        "fiber_g": 9.0,
        "prep_min": 15,
        "ingredients": ["soya granules", "onion", "tomato", "capsicum", "turmeric", "multigrain bread"],
        "recipe_steps": [
            "Boil and squeeze soya granules thoroughly.",
            "Toss in a pan with cumin seeds, onions, tomatoes, and aromatic spices.",
            "Garnish with coriander and pair with 2 slices of toasted multigrain bread.",
        ],
        "why_swap": "Unmatched 26g plant protein for active fat loss and satiety.",
    },

    # Lunch & Dinner
    {
        "slot": "lunch",
        "name": "Methi Phulka with Black Chana Masala & Cucumber Salad",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["north", "pan_indian"],
        "calories": 520,
        "protein_g": 21.0,
        "carbs_g": 78.0,
        "fat_g": 12.0,
        "fiber_g": 18.0,
        "prep_min": 30,
        "ingredients": ["whole wheat flour", "fresh methi", "black chana", "onion", "tomato", "cucumber", "lemon"],
        "recipe_steps": [
            "Pressure-cook soaked black chana with ginger and whole spices.",
            "Simmer in an onion-tomato gravy with minimal oil.",
            "Knead fresh fenugreek leaves into atta and roll into soft phulkas.",
            "Pair with generous kachumber salad eaten first.",
        ],
        "why_swap": "Black chana provides extraordinary soluble fiber that buffers postprandial glucose.",
    },
    {
        "slot": "lunch",
        "name": "Grilled Fish Tikka with Brown Rice & Steamed Beans Poriyal",
        "diet": ["non_vegetarian"],
        "region": ["east", "south", "pan_indian"],
        "calories": 540,
        "protein_g": 34.0,
        "carbs_g": 62.0,
        "fat_g": 14.0,
        "fiber_g": 10.0,
        "prep_min": 25,
        "ingredients": ["rohu fish", "brown rice", "french beans", "mustard seeds", "turmeric", "curd"],
        "recipe_steps": [
            "Marinate fish fillet in curd, lemon juice, turmeric, and ajwain.",
            "Pan-grill with 1 tsp oil until flaky and tender.",
            "Sauté green beans with mustard seeds and curry leaves.",
            "Serve with 1 small bowl of steamed brown rice.",
        ],
        "why_swap": "Heart-healthy EPA/DHA Omega-3 fats paired with 34g lean protein.",
    },
    {
        "slot": "lunch",
        "name": "Paneer & Palak Dal Khichdi with Roasted Papad & Curd",
        "diet": ["vegetarian", "eggetarian", "non_vegetarian"],
        "region": ["pan_indian", "north", "west"],
        "calories": 510,
        "protein_g": 22.0,
        "carbs_g": 72.0,
        "fat_g": 13.0,
        "fiber_g": 12.0,
        "prep_min": 25,
        "ingredients": ["paneer", "palak", "moong dal", "brown rice", "ghee", "jeera", "curd"],
        "recipe_steps": [
            "Cook yellow moong dal and rice together with chopped palak and turmeric.",
            "Toss in light paneer cubes and finish with a cumin tadka in 1/2 tsp ghee.",
            "Serve with probiotic curd.",
        ],
        "why_swap": "Easy on digestion with high prebiotic fiber and complete amino-acid pairing.",
    },
    {
        "slot": "dinner",
        "name": "Tofu & Mixed Bell Pepper Stir-fry with Jowar Roti",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["west", "pan_indian"],
        "calories": 440,
        "protein_g": 22.0,
        "carbs_g": 52.0,
        "fat_g": 14.0,
        "fiber_g": 11.0,
        "prep_min": 20,
        "ingredients": ["tofu", "bell peppers", "jowar flour", "onion", "soy sauce", "sesame seeds"],
        "recipe_steps": [
            "Pan-sear firm tofu cubes and crunchy bell peppers with garlic and ginger.",
            "Roll gluten-free jowar flour with warm water into thin rotis.",
            "Serve warm for an anti-inflammatory, light evening meal.",
        ],
        "why_swap": "Low-carb, high-antioxidant dinner that supports restful sleep and metabolic reset.",
    },
    {
        "slot": "dinner",
        "name": "Kadhi Pakora (Baked) with Steamed Samak / Quinoa Rice",
        "diet": ["vegetarian", "eggetarian", "non_vegetarian"],
        "region": ["north", "west", "pan_indian"],
        "calories": 430,
        "protein_g": 16.0,
        "carbs_g": 58.0,
        "fat_g": 12.0,
        "fiber_g": 9.0,
        "prep_min": 25,
        "ingredients": ["curd", "besan", "samak rice", "fenugreek seeds", "ginger", "curry leaves"],
        "recipe_steps": [
            "Simmer whisked sour curd and gram flour with turmeric and fenugreek seeds.",
            "Add air-fried/baked vegetable pakoras into the simmering kadhi.",
            "Pair with steamed samak rice.",
        ],
        "why_swap": "Probiotic fermented curd base with low-calorie millet grain pairing.",
    },
    {
        "slot": "lunch",
        "name": "Chole Masala with 2 Multigrain Rotis & Kachumber Salad",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["north", "pan_indian"],
        "calories": 510,
        "protein_g": 20.0,
        "carbs_g": 76.0,
        "fat_g": 11.0,
        "fiber_g": 16.0,
        "prep_min": 25,
        "ingredients": ["kabuli chana", "multigrain atta", "tomato", "onion", "ginger", "cucumber"],
        "recipe_steps": [
            "Boil chickpeas and simmer in an onion-tomato gravy with roasted spices.",
            "Roll fresh multigrain rotis.",
            "Eat crisp cucumber-onion salad first to blunt glycemic response.",
        ],
        "why_swap": "High-satiety chickpea protein with 16g prebiotic fiber.",
    },
    {
        "slot": "lunch",
        "name": "Soya Matar Curry with Brown Rice & Tadka Dal",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["north", "pan_indian"],
        "calories": 480,
        "protein_g": 26.0,
        "carbs_g": 68.0,
        "fat_g": 10.0,
        "fiber_g": 14.0,
        "prep_min": 20,
        "ingredients": ["soya chunks", "green peas", "brown rice", "toor dal", "mustard oil", "coriander"],
        "recipe_steps": [
            "Cook squeezed soya chunks and fresh peas in mild aromatic gravy.",
            "Pair with steamed brown rice and yellow dal.",
        ],
        "why_swap": "Massive 26g plant protein with complete essential amino-acid profile.",
    },

    # Snacks
    {
        "slot": "snack",
        "name": "Roasted Makhana & Walnuts with Spiced Buttermilk",
        "diet": ["vegetarian", "eggetarian", "non_vegetarian"],
        "region": ["pan_indian", "north", "west", "south", "east"],
        "calories": 180,
        "protein_g": 6.0,
        "carbs_g": 22.0,
        "fat_g": 7.0,
        "fiber_g": 4.5,
        "prep_min": 5,
        "ingredients": ["makhana", "walnuts", "chaat masala", "buttermilk", "roasted cumin"],
        "recipe_steps": [
            "Dry roast lotus seeds (makhana) and walnuts with a pinch of rock salt and chaat masala.",
            "Serve with a chilled glass of fresh jeera chaas.",
        ],
        "why_swap": "Zero refined sugar, magnesium-rich, and prevents late-afternoon blood sugar dips.",
    },
    {
        "slot": "snack",
        "name": "Sprouted Kala Chana Chaat with Raw Mango & Coriander",
        "diet": ["vegetarian", "vegan", "eggetarian", "non_vegetarian"],
        "region": ["pan_indian"],
        "calories": 190,
        "protein_g": 9.0,
        "carbs_g": 28.0,
        "fat_g": 3.0,
        "fiber_g": 7.0,
        "prep_min": 8,
        "ingredients": ["sprouted black chana", "raw mango", "tomato", "lemon juice", "rock salt"],
        "recipe_steps": [
            "Toss steamed sprouted chana with diced raw mango, onions, tomatoes, and lemon juice.",
            "Garnish with chopped green coriander.",
        ],
        "why_swap": "Vitamin C paired with plant iron increases non-heme iron absorption by 300%.",
    },
]


def find_meal_swaps(
    current_dish_name: str,
    meal_slot: str,
    target_calories: float,
    dietary_preference: str = "vegetarian",
    regional_cuisine: str = "pan_indian",
    exclusions=None,
) -> list[dict[str, Any]]:
    """
    Finds 3 macro-compatible, culinary-authentic swap alternatives for any meal slot.
    """
    clean_slot = meal_slot.lower()
    if "snack" in clean_slot:
        clean_slot = "snack"
    elif "breakfast" in clean_slot:
        clean_slot = "breakfast"
    elif "lunch" in clean_slot:
        clean_slot = "lunch"
    elif "dinner" in clean_slot:
        clean_slot = "dinner"

    # Jain, sattvic, halal and pescatarian map onto the four diets the swap
    # table is tagged with; their extra rules come from `exclusions`.
    diet = nutrition_diet(dietary_preference.lower())
    norm_current = current_dish_name.lower().strip()
    if exclusions is None:
        exclusions = build_exclusions(diet=dietary_preference.lower())

    def eligible(dish: dict) -> bool:
        if norm_current and (norm_current in dish["name"].lower() or dish["name"].lower() in norm_current):
            return False
        if diet not in dish["diet"]:
            return False
        # Allergies, dislikes, diet, fasting and condition rules, as for the
        # meal plan. Swaps used to see none of these, so a nut allergy could
        # be swapped onto walnuts and restricted CKD onto chana and soya.
        return exclusions.first_violation(dish["name"], dish["ingredients"]) is None

    candidates = []
    for dish in MEAL_SWAP_DATABASE:
        if dish["slot"] != clean_slot or not eligible(dish):
            continue

        # Score candidate based on calorie closeness
        cal_diff = abs(dish["calories"] - target_calories)
        candidates.append((cal_diff, dish))

    candidates.sort(key=lambda x: x[0])
    selected = [item[1] for item in candidates[:3]]

    # If fewer than 3, allow lunch/dinner cross-eligibility or relaxed dish matching
    if len(selected) < 3:
        alt_slot = "dinner" if clean_slot == "lunch" else "lunch" if clean_slot == "dinner" else clean_slot
        for dish in MEAL_SWAP_DATABASE:
            if dish["slot"] in (clean_slot, alt_slot) and dish not in selected and eligible(dish):
                selected.append(dish)
                if len(selected) == 3:
                    break

    # The table's calories and macros were typed in by hand. Portion each
    # alternative to the slot's energy target from the composition table
    # instead, as the meal planner does, so a swap reports what it contains.
    from backend.services.food_composition import estimate_meal_nutrition

    results = []
    for dish in selected:
        dish = dict(dish)
        computed = estimate_meal_nutrition(dish["ingredients"], target_calories)
        if computed.calories is not None:
            dish.update(
                calories=computed.calories, protein_g=computed.protein_g,
                carbs_g=computed.carbs_g, fat_g=computed.fat_g, fiber_g=computed.fiber_g,
                portions_g=computed.portions, household_measures=computed.household,
                nutrition_confidence=computed.confidence,
            )
        else:
            dish["nutrition_confidence"] = "unavailable"
        results.append(dish)
    return results
