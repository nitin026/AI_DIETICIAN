"""
models/response_models.py
Pydantic v2 response schemas – all LLM outputs are validated against these.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ── Nutrition ─────────────────────────────────────────────────────────────────

class DailyTargets(BaseModel):
    """
    Daily nutrient targets.

    Nutrients removed in the micronutrient-derivation rework (chromium,
    manganese, molybdenum, biotin/B7, pantothenic acid/B5, glycemic index and
    glycemic load) are deliberately absent: no published method derives them
    from a person's specifications. See
    `backend/services/micronutrient_models.REMOVED_NUTRIENTS`, which the
    /predict-nutrients response surfaces so the omission is auditable rather
    than silent.

    `model_config` allows extra keys so meal-plan daily totals can carry
    additional computed fields without a schema change.
    """

    model_config = ConfigDict(extra="allow")

    # Energy and macros
    calories: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fiber_g: float
    water_ml: float

    # Vitamins
    vitamin_a_mcg: Optional[float] = None
    vitamin_b1_mg: Optional[float] = None
    vitamin_b2_mg: Optional[float] = None
    vitamin_b3_mg: Optional[float] = None
    vitamin_b6_mg: Optional[float] = None
    vitamin_b9_mcg: Optional[float] = None
    vitamin_b12_mcg: Optional[float] = None
    vitamin_c_mg: Optional[float] = None
    vitamin_d_iu: Optional[float] = None
    vitamin_e_mg: Optional[float] = None
    vitamin_k_mcg: Optional[float] = None

    # Minerals
    calcium_mg: Optional[float] = None
    iron_mg: Optional[float] = None
    magnesium_mg: Optional[float] = None
    zinc_mg: Optional[float] = None
    selenium_mcg: Optional[float] = None
    copper_mg: Optional[float] = None
    phosphorus_mg: Optional[float] = None
    iodine_mcg: Optional[float] = None

    # Electrolytes
    sodium_mg: Optional[float] = None
    potassium_mg: Optional[float] = None
    chloride_mg: Optional[float] = None

    # Other
    choline_mg: Optional[float] = None
    omega_3_g: Optional[float] = None
    omega_6_g: Optional[float] = None

    #: Legacy alias for `vitamin_b12_mcg`, kept because older clients and the
    #: stored LLM schema still send it. Populated from the canonical field by
    #: nutrition_service; it is an alias, not a second measurement, and nothing
    #: should ever write a different value to the two.
    b12_mcg: Optional[float] = None


class NutrientPredictionResponse(BaseModel):
    bmr: float
    tdee: float
    bmr_equation: str = ""
    bmi: Optional[float] = None
    daily_targets: DailyTargets
    #: Per-nutrient provenance: method, formula, inputs, citation, rationale
    #: and any modifiers applied. The UI uses this to explain every number.
    derivations: dict = Field(default_factory=dict)
    macro_split: dict = Field(default_factory=dict)
    #: Carbohydrate-quality guidance, which replaces the old glycemic
    #: index/load "targets".
    carbohydrate_quality: dict = Field(default_factory=dict)
    #: Nutrients deliberately not reported, with the reason and citation.
    removed_nutrients: dict = Field(default_factory=dict)
    disease_notes: List[str] = Field(default_factory=list)
    medication_interactions: List[str] = Field(default_factory=list)
    lifestyle_notes: List[str] = Field(default_factory=list)
    icmr_references: List[str] = Field(default_factory=list)
    clinical_commentary: List[str] = Field(default_factory=list)
    nutrient_adequacy: dict = Field(default_factory=dict)
    deficiency_risks: List[str] = Field(default_factory=list)
    food_suggestions: dict = Field(default_factory=dict)
    disclaimer: str = (
        "This AI dietitian is an informational assistant and is not a substitute "
        "for professional medical advice, diagnosis, or treatment."
    )


# ── Meal Plan ─────────────────────────────────────────────────────────────────

class Meal(BaseModel):
    name: str
    ingredients: List[str]
    quantity_g: Optional[float] = None
    # Optional because a meal whose ingredients cannot be resolved against the
    # composition table reports no macros at all. "Not calculated" is honest;
    # a number nobody computed is not.
    calories: Optional[float] = None
    protein_g: Optional[float] = None
    carbs_g: Optional[float] = None
    fat_g: Optional[float] = None
    fiber_g: Optional[float] = None
    #: Dry/raw grams per ingredient that produce the macros above.
    portions_g: Dict[str, float] = Field(default_factory=dict)
    #: The same portions as kitchen measures ("2 rotis (approx.)", "1 tsp").
    household_measures: Dict[str, str] = Field(default_factory=dict)
    #: "computed" (every ingredient resolved), "estimated" (most did) or
    #: "unavailable" (too few did — macros are null).
    nutrition_confidence: str = "computed"
    unresolved_ingredients: List[str] = Field(default_factory=list)
    #: Ingredients the budget tier could not carry, and what replaced them.
    #: The dish name is corrected to match, but the reader is still owed the
    #: fact that this is not quite the dish that was planned.
    substitutions: List[Dict[str, str]] = Field(default_factory=list)
    preparation_time_minutes: int = Field(..., ge=0)
    difficulty: str
    estimated_cost_inr: float = Field(..., ge=0)
    recipe_steps: List[str] = Field(default_factory=list)
    youtube_url: Optional[str] = None
    recommendation_score: Optional[float] = None
    affordability_score: Optional[float] = None
    #: True when no dish could be offered for this slot without breaking one of
    #: the user's allergy / dislike exclusions. The frontend must render this as
    #: an empty slot with the reason, never as food.
    unavailable: bool = False
    unavailable_reason: Optional[str] = None


class DayPlan(BaseModel):
    day: str                # "Monday", "Tuesday", …
    #: "llm" when this day was personalised, "template" when the provider was
    #: unavailable and a standard week was substituted.
    source: str = "llm"
    breakfast: Meal
    mid_morning_snack: Meal
    lunch: Meal
    evening_snack: Meal
    dinner: Meal
    daily_totals: DailyTargets
    #: Grams per ICMR "My Plate for the Day" food group versus the scaled
    #: targets (services/my_plate.py).
    food_groups: Optional[Dict[str, Any]] = None
    #: The fasting rules applied to this day, if any (e.g. "navratri").
    fasting: Optional[str] = None


class MealPlanResponse(BaseModel):
    week: List[DayPlan]
    weekly_grocery_list: Dict[str, str] = Field(
        default_factory=dict,
        description="ingredient → estimated quantity (e.g. 'brown rice' → '1 kg')"
    )
    #: How the week's food compares with the prescription, per nutrient. Macros
    #: are computed from the food now, so they can and do differ from the
    #: targets; reporting the gap is more useful than forcing the numbers to
    #: agree, which is what the old target-derived macros did implicitly.
    macro_gap_vs_target: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    #: True when any day fell back to the standard template. The frontend shows
    #: this as a banner: a templated week must not look like a personalised one.
    degraded: bool = False
    degraded_days: List[str] = Field(default_factory=list)
    degraded_reason: Optional[str] = None
    #: Notes from the exclusion rules (e.g. "check labels", halal sourcing,
    #: potassium leaching) that the user should see with the plan.
    exclusion_notes: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "This AI dietitian is an informational assistant and is not a substitute "
        "for professional medical advice, diagnosis, or treatment."
    )


# ── Ingredient Validation ─────────────────────────────────────────────────────

class SubstitutionAlert(BaseModel):
    original_ingredient: str
    substitute: Optional[str] = None
    grocery_alert: bool = False
    note: str = ""


class IngredientValidationResponse(BaseModel):
    validated_meal_plan: dict
    substitutions: List[SubstitutionAlert] = Field(default_factory=list)
    grocery_additions: List[str] = Field(default_factory=list)


# ── Grocery List ──────────────────────────────────────────────────────────────

class GroceryItem(BaseModel):
    ingredient: str
    quantity: str
    #: The number behind `quantity`, summed from the plan's solved portions.
    quantity_g: Optional[float] = None
    #: "computed" (added up from the plan) or "estimated" (a per-appearance
    #: allowance, used only where the meal's portions could not be solved).
    quantity_basis: str = "computed"
    #: None when the ingredient is not in the price catalogue. It used to be a
    #: flat 8.0, which looked exactly like a real price.
    estimated_cost_inr: Optional[float] = None
    category: str = "Uncategorised"   # Vegetables / Grains / Dairy / Protein / Spices
    category_known: bool = True


class GroceryListResponse(BaseModel):
    items: List[GroceryItem]
    #: Covers `priced_item_count` items only -- the real basket costs at least
    #: this much, and more if `unpriced_items` is non-empty.
    total_estimated_cost_inr: Optional[float] = None
    priced_item_count: int = 0
    unpriced_items: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)



class VisualMealAnalysis(BaseModel):
    dish_name: str
    estimated_calories: float
    protein_g: float
    carbs_g: float
    fat_g: float
    confidence_score: float
    nutrition_assessment: str


class ChatResponse(BaseModel):
    user_id: str
    message_id: str
    answer: str
    warnings: List[str] = Field(default_factory=list)
    suggested_actions: List[str] = Field(default_factory=list)
    detected_language: str = "en"
    english_message: Optional[str] = None
    #: Set when the message was answered by the deterministic red-flag screen
    #: (services/red_flags.py) instead of the model.
    red_flag: Optional[Dict[str, Any]] = None
    #: Guideline passages the answer was grounded on: [{doc, page, snippet}].
    sources: List[Dict[str, Any]] = Field(default_factory=list)
    disclaimer: str = (
        "This AI nutrition assistant is informational and is not a substitute for medical care."
    )


class FeedbackResponse(BaseModel):
    saved: bool
    feedback: dict
    preference_memory: dict = Field(default_factory=dict)


class AdherenceResponse(BaseModel):
    saved: bool
    log: dict
    summary: dict = Field(default_factory=dict)


class AnalyticsResponse(BaseModel):
    user_id: str
    nutrient_adequacy: dict = Field(default_factory=dict)
    adherence: dict = Field(default_factory=dict)
    preference_memory: dict = Field(default_factory=dict)
    health_score: float = 0
    predicted_adherence_risk: str = "unknown"
    insights: List[str] = Field(default_factory=list)
