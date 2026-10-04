"""
models/request_models.py
Pydantic v2 request schemas for all API endpoints.
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal, List, Optional

from pydantic import ConfigDict, AfterValidator, BaseModel, Field, model_validator

from backend.deps import validate_user_id


# Every user-scoped request must name its owner. No default: an unidentified
# request is a bug, not a guest session. The frontend mints a UUID per browser
# and stores it in localStorage (frontend/src/session.js).
UserId = Annotated[
    str,
    Field(
        ...,
        min_length=6,
        max_length=64,
        description="Per-browser session id (UUID). Sent in the body and as the X-User-Id header.",
        examples=["6f1c2f2a-6c31-4b0e-9f7a-1c2d3e4f5a6b"],
    ),
    # Rejects the legacy shared "demo-user" and malformed ids with a 422.
    AfterValidator(validate_user_id),
]


# â”€â”€ Enumerations â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class Gender(str, Enum):
    male = "male"
    female = "female"
    other = "other"


class ActivityLevel(str, Enum):
    sedentary = "sedentary"           # desk job, little exercise
    lightly_active = "lightly_active" # light exercise 1-3 days/week
    moderately_active = "moderately_active"  # moderate 3-5 days/week
    very_active = "very_active"       # hard exercise 6-7 days/week
    extra_active = "extra_active"     # very hard / physical job


class AddictionFrequency(str, Enum):
    never = "never"
    monthly = "monthly"
    weekly = "weekly"
    daily = "daily"


class DietaryPreference(str, Enum):
    vegetarian = "vegetarian"
    eggetarian = "eggetarian"
    non_vegetarian = "non_vegetarian"
    vegan = "vegan"
    # Added for Indian practice (services/food_ontology.py has the rules):
    jain = "jain"                # no meat/fish/egg, onion, garlic, root vegetables, honey
    sattvic = "sattvic"          # vegetarian, no onion or garlic, mushrooms, alcohol
    pescatarian = "pescatarian"  # fish and egg, no meat or poultry
    halal = "halal"              # no pork or alcohol


class FastingMode(str, Enum):
    none = "none"
    navratri = "navratri"        # no cereals, pulses, onion, garlic, common salt
    ekadashi = "ekadashi"        # no grains or pulses
    weekly_vrat = "weekly_vrat"  # e.g. Monday or Thursday vrat
    ramadan = "ramadan"          # sehri and iftar; no pork or alcohol


class CookingSkill(str, Enum):
    beginner = "beginner"
    intermediate = "intermediate"
    advanced = "advanced"


class BudgetPreference(str, Enum):
    low = "low"         # â‚¹100â€“â‚¹200 / day
    medium = "medium"   # â‚¹200â€“â‚¹400 / day
    high = "high"       # â‚¹400+ / day


class FitnessGoal(str, Enum):
    lose_weight = "lose_weight"
    maintain_weight = "maintain_weight"
    gain_weight = "gain_weight"
    gain_muscle = "gain_muscle"


# ── Sub-models ──────────────────────────────────────────────────────────────

class AddictionProfile(BaseModel):
    smoking: AddictionFrequency = AddictionFrequency.never
    alcohol: AddictionFrequency = AddictionFrequency.never
    tobacco: AddictionFrequency = AddictionFrequency.never


class LabValues(BaseModel):
    """
    The latest results that change a nutrition rule. All optional: a missing
    value means "not known", and every rule that uses one says so rather than
    assuming a normal result.
    """
    egfr: Optional[float] = Field(default=None, ge=1, le=200, description="eGFR, mL/min/1.73m2")
    serum_potassium: Optional[float] = Field(default=None, ge=1.5, le=9.0, description="mmol/L")
    fasting_glucose_mg_dl: Optional[float] = Field(default=None, ge=20, le=900)
    hba1c_pct: Optional[float] = Field(default=None, ge=3.0, le=20.0)
    hemoglobin_g_dl: Optional[float] = Field(default=None, ge=2.0, le=25.0)


class HealthProfile(BaseModel):
    name: Optional[str] = Field(default=None, description="Full name of user")
    age: int = Field(..., ge=5, le=120, description="Age in years")
    gender: Gender
    height_cm: float = Field(..., ge=50, le=250, description="Height in centimetres")
    weight_kg: float = Field(..., ge=10, le=300, description="Weight in kilograms")
    occupation: str = Field(default="Desk job", max_length=100)
    activity_level: ActivityLevel
    goal: FitnessGoal = Field(default=FitnessGoal.maintain_weight, description="Primary nutrition/fitness goal")
    diseases: List[str] = Field(default_factory=list, description="e.g. ['type-2 diabetes','hypertension']")
    medications: List[str] = Field(default_factory=list, description="e.g. ['metformin 500mg']")
    addictions: AddictionProfile = Field(default_factory=AddictionProfile)
    #: ICMR-NIN 2020 is the default: Mifflin-St Jeor was derived in Western
    #: adults and overestimates BMR in Indians, who carry more fat at the same
    #: weight. Mifflin stays available as an explicit choice.
    bmr_equation: Literal["mifflin_st_jeor", "icmr_nin_who_fao_unu"] = "icmr_nin_who_fao_unu"

    # Life stage. Both materially change micronutrient requirements (iron,
    # folate, iodine, calcium, choline, vitamin A), so they are first-class
    # inputs to the derivation engine rather than free-text "conditions".
    pregnant: bool = False
    lactating: bool = False
    #: ICMR-NIN 2020 adds energy from the 2nd trimester and protein by trimester.
    pregnancy_trimester: Optional[Literal[1, 2, 3]] = None
    #: Months since delivery while breastfeeding: ICMR adds +600 kcal for
    #: 0-6 months and +520 kcal for 7-12 months.
    lactation_months: Optional[int] = Field(default=None, ge=0, le=36)

    # Anthropometry and risk factors used with Asian Indian cut-offs.
    waist_cm: Optional[float] = Field(default=None, ge=40, le=250, description="Waist at the navel, cm")
    #: Night or rotating shifts change meal timing advice.
    shift_work: Optional[bool] = None
    family_history_diabetes: Optional[Literal["none", "one_parent", "both_parents"]] = None

    labs: Optional[LabValues] = None

    @model_validator(mode="before")
    @classmethod
    def _accept_flat_addictions(cls, data: Any) -> Any:
        """
        Accept addiction fields either nested or flat.

        BUG FIX: the frontend has always posted `smoking`, `alcohol` and
        `tobacco` at the top level of the profile, while this model expected
        them nested under `addictions`. Pydantic silently ignored the extra
        keys, so `addictions` always fell back to its default of "never" and
        every smoking-related adjustment was dead code. Both shapes are now
        accepted; an explicit nested `addictions` object wins.
        """
        if not isinstance(data, dict):
            return data
        flat = {
            key: data[key]
            for key in ("smoking", "alcohol", "tobacco")
            if key in data and data[key] is not None
        }
        if flat and not data.get("addictions"):
            data = {**data, "addictions": flat}
        return data

    @model_validator(mode="after")
    def bmi_sanity(self) -> "HealthProfile":
        bmi = self.weight_kg / ((self.height_cm / 100) ** 2)
        if bmi < 10 or bmi > 80:
            raise ValueError(f"Computed BMI {bmi:.1f} is physiologically implausible.")
        return self

    @model_validator(mode="after")
    def life_stage_sanity(self) -> "HealthProfile":
        if (self.pregnant or self.lactating) and self.gender == Gender.male:
            # Silently ignore rather than reject: this is almost always a
            # stale checkbox after switching gender in the form.
            object.__setattr__(self, "pregnant", False)
            object.__setattr__(self, "lactating", False)
        if not self.pregnant:
            object.__setattr__(self, "pregnancy_trimester", None)
        if not self.lactating:
            object.__setattr__(self, "lactation_months", None)
        return self


class PreferenceProfile(BaseModel):
    likes: List[str] = Field(default_factory=list)
    dislikes: List[str] = Field(default_factory=list)
    dietary_preference: DietaryPreference = DietaryPreference.vegetarian
    allergies: List[str] = Field(default_factory=list)
    pantry_ingredients: List[str] = Field(default_factory=list)
    budget: BudgetPreference = BudgetPreference.medium
    cooking_skill: CookingSkill = CookingSkill.intermediate
    regional_cuisine: str = Field(default="North Indian", description="e.g. 'South Indian', 'Bengali'")
    #: People the grocery list and budget are for (budget is per person/day).
    household_size: Optional[int] = Field(default=None, ge=1, le=20)
    #: Who prepares meals: plans for a hostel mess or tiffin service cannot
    #: assume a home kitchen.
    cook: Optional[Literal["self", "family", "cook_or_maid", "hostel_or_mess", "tiffin", "eating_out"]] = None
    kitchen_equipment: List[str] = Field(default_factory=list, description="e.g. pressure cooker, tawa, no oven")
    fasting_mode: FastingMode = FastingMode.none
    #: Days the fasting rules apply to. Empty means every day of the plan
    #: (Navratri, Ramadan); a weekly vrat names its day, e.g. ["Monday"].
    fasting_days: List[Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]] = Field(default_factory=list)

    def fasting_on(self, day: str | None) -> str | None:
        """The fasting mode in force on `day`, or None."""
        mode = getattr(self.fasting_mode, "value", self.fasting_mode)
        if mode == "none":
            return None
        if self.fasting_days and day is not None and day not in self.fasting_days:
            return None
        return mode


# â”€â”€ Endpoint request bodies â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class NutrientPredictionRequest(BaseModel):
    health_profile: HealthProfile
    # Diet type materially changes iron and zinc bioavailability and B12
    # attainability, so preferences are an input to the nutrient derivation,
    # not just to meal planning.
    preference_profile: Optional[PreferenceProfile] = None


class MealPlanRequest(BaseModel):
    health_profile: HealthProfile
    preference_profile: PreferenceProfile
    daily_targets: Optional[dict] = None  # pre-computed; if None, will be computed


class IngredientValidationRequest(BaseModel):
    meal_plan: dict = Field(..., description="Raw 7-day meal plan JSON from /generate-meal-plan")
    pantry_ingredients: List[str]


class GroceryListRequest(BaseModel):
    meal_plan: dict
    pantry_ingredients: List[str]
class UserContextPayload(BaseModel):
    user_id: UserId
    health_profile: Optional[HealthProfile] = None
    preference_profile: Optional[PreferenceProfile] = None
    daily_targets: Optional[dict[str, Any]] = None
    meal_plan: Optional[dict[str, Any]] = None
    grocery_list: Optional[dict[str, Any]] = None


class ChatRequest(UserContextPayload):
    message: str = Field(..., min_length=1, max_length=2000)
    preferred_language: Optional[str] = Field(default=None, description="Optional BCP-47 language code, e.g. hi, bn, ta")
    stream: bool = True


class MealFeedbackRequest(BaseModel):
    user_id: UserId
    date: str
    day: str
    meal_type: str
    meal_name: str
    rating: int = Field(..., ge=1, le=5)
    liked: Optional[bool] = None
    difficulty: Optional[Literal["easy", "moderate", "hard"]] = None
    taste_preference: Optional[str] = None
    digestion: Optional[Literal["comfortable", "heavy", "acidic", "bloated"]] = None
    hunger_level: Optional[Literal["still_hungry", "satisfied", "too_full"]] = None
    energy_level: Optional[Literal["low", "steady", "high"]] = None
    notes: str = Field(default="", max_length=1000)


class AdherenceLogRequest(BaseModel):
    user_id: UserId
    date: str
    meal_type: str
    meal_name: str = ""
    status: Literal["completed", "partial", "skipped"]
    calories: Optional[float] = None
    protein_g: Optional[float] = None
    water_ml: Optional[float] = None
    weight_kg: Optional[float] = None
    sleep_hours: Optional[float] = None
    mood: Optional[Literal["low", "okay", "good", "great"]] = None
    digestion: Optional[Literal["comfortable", "heavy", "acidic", "bloated"]] = None
    notes: str = Field(default="", max_length=1000)


class AnalyticsRequest(UserContextPayload):
    #: Measured or logged intake to score against the derived targets. Declared
    #: twice; the second declaration simply shadowed the first, so removing it
    #: changes nothing about the schema.
    nutrient_intake: Optional[dict[str, Any]] = None


class ReminderRequest(BaseModel):
    user_id: UserId
    reminder_type: Literal["meal", "hydration", "supplement", "grocery", "adherence", "follow_up"]
    title: str = Field(..., min_length=2, max_length=120)
    schedule: str = Field(..., description="Human-readable schedule or cron expression")
    channel: Literal["in_app", "email", "push", "whatsapp_ready", "sms", "whatsapp", "voice"] = "in_app"
    enabled: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class CommunicationSendRequest(BaseModel):
    """
    A reminder to the account's own verified number, from a fixed template
    (services/messaging.py). Recipient and free text used to be accepted here,
    which let any account send any text to any phone in the service's name;
    they are now refused outright.
    """
    model_config = ConfigDict(extra="forbid")

    user_id: UserId
    channel: Literal["sms", "whatsapp", "in_app"] = "in_app"
    message_type: Literal["meal", "hydration", "supplement", "adherence", "follow_up"] = "adherence"
    related_reminder_id: Optional[str] = None


class CommunicationInboundRequest(BaseModel):
    user_id: UserId
    channel: Literal["sms", "whatsapp", "voice", "in_app"] = "sms"
    sender: str = Field(default="", max_length=40)
    content: str = Field(..., min_length=1, max_length=1000)
    related_reminder_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

