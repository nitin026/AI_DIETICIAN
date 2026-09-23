"""
services/food_composition.py
============================

Food composition table and portion solver for Indian ingredients.

WHY THIS EXISTS
---------------
Per-meal nutrition used to be fabricated. `meal_planner._expand_compact_result`
assigned `daily_target x fixed_share` (0.25 / 0.10 / 0.30 / 0.10 / 0.25), so
every breakfast in the week reported 482.1 kcal and 24.1 g protein regardless of
the dish — a paneer paratha and a bowl of poha produced identical numbers. The
meal prompt even promised "the backend will calculate portions, nutrients, time,
cost and grocery quantities", which the backend did not do. A person counting
carbohydrates for diabetes management was counting fiction.

`FOOD_PRICE_CATALOG` carried calories, protein and fibre per 100 g, but only for
27 foods and only to rank affordability. This module is the real thing: a
composition table with all five macros, and a solver that turns an ingredient
list into portions.

WHAT THE SOLVER DOES
--------------------
The LLM returns dish names and ingredients, not gram weights, so portions have
to be inferred. Rather than invent both the portion *and* the nutrition, the
solver takes the one number that is genuinely prescribed — the slot's energy
allocation — and finds the portions that deliver it:

    1. give each ingredient a typical relative weight for its role in a dish
       (a grain carries more mass than a spice)
    2. scale the whole mixture until its energy matches the slot's target
    3. report the macros that mixture actually contains

So calories remain a prescription, while protein, carbohydrate, fat and fibre
become a property of the food. Two dishes at 480 kcal now differ, because they
really do differ.

UNITS
-----
Every value is per 100 g of the food **as purchased** — dry for grains, pulses
and flours, raw for vegetables and meat. That matches how the grocery list and
the price catalog work. Cooked weights would be roughly 2.5-3x for dry staples.

SOURCES
-------
Indian Food Composition Tables 2017 (NIN, Hyderabad) where available, otherwise
USDA FoodData Central. Values are rounded; this is a planning aid, not a
laboratory assay, and the API labels its output accordingly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

#: Relative dry/raw weight an ingredient typically contributes to a dish. A
#: recipe is mostly its staple and its protein; oil and spices are a rounding
#: error by mass but not by energy, which is exactly why they need a share
#: rather than being dropped.
ROLE_WEIGHTS: dict[str, float] = {
    "grain": 3.0,
    "pulse": 2.0,
    "protein": 1.6,
    "vegetable": 2.2,
    "fruit": 2.0,
    "dairy": 1.5,
    "nut": 0.35,
    # Indian household cooking uses roughly 25-30 g of visible fat per person
    # per day across three meals, so ~8 g in a main dish. 0.18 put it nearer 5 g
    # and made every computed meal look implausibly low in fat.
    "fat": 0.25,
    "sweetener": 0.15,
    "spice": 0.04,
}

#: Most a person plausibly eats of one ingredient at a single meal, in dry/raw
#: grams. Without these, scaling a low-energy-density dish up to its calorie
#: allocation produces nonsense: a 190 kcal snack of cucumber and carrot would
#: need roughly 600 g of vegetables. When a cap binds, the meal reports the
#: energy it genuinely provides instead of the energy that was asked for — a
#: shortfall the user can see and act on beats a portion nobody would serve.
ROLE_MAX_GRAMS: dict[str, float] = {
    "grain": 150.0,      # dry; ~3 rotis or a large rice serving
    "pulse": 110.0,      # dry; a generous katori of cooked dal
    "protein": 200.0,
    "vegetable": 250.0,
    "fruit": 300.0,
    "dairy": 300.0,
    "nut": 50.0,
    "fat": 25.0,
    "sweetener": 30.0,
    "spice": 15.0,
}


#: Roles added by the spoon rather than by the bowl. Cooking fat and sugar go
#: into a dish at roughly the same absolute quantity whatever else is in the
#: pan, so giving them a *share* of the mixture makes them balloon in a short
#: ingredient list. A two-ingredient roasted-makhana snack came out at 14 g of
#: oil against 20 g of makhana, because oil was competing for mass with one
#: other ingredient instead of with a whole recipe.
FIXED_SERVING_GRAMS: dict[str, float] = {"fat": 8.0, "sweetener": 8.0}

#: A fixed serving must still not dominate a small dish, so its energy is held
#: to this share of the allocation and shrunk if it would exceed it.
FIXED_ROLE_MAX_ENERGY_SHARE = 0.35

#: Most a whole dish can plausibly weigh, dry/raw, for its energy allocation:
#: `MEAL_BASE_GRAMS + MEAL_GRAMS_PER_KCAL x target`. The per-ingredient caps
#: above are not enough on their own — 250 g of cucumber plus 250 g of carrot
#: is within both of them and is still not a snack.
MEAL_BASE_GRAMS = 150.0
MEAL_GRAMS_PER_KCAL = 0.9


@dataclass(frozen=True)
class FoodComposition:
    """Per 100 g of the food as purchased (dry for staples, raw for produce)."""

    name: str
    aliases: tuple[str, ...]
    role: str
    kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fiber_g: float

    @property
    def weight(self) -> float:
        return ROLE_WEIGHTS.get(self.role, 1.0)

    @property
    def max_grams(self) -> float:
        return ROLE_MAX_GRAMS.get(self.role, 200.0)


def _f(name: str, aliases: str, role: str, kcal: float, p: float, c: float, fat: float, fib: float) -> FoodComposition:
    return FoodComposition(name, tuple(a.strip() for a in aliases.split("|")), role, kcal, p, c, fat, fib)


#: Ordered longest-alias-first at match time, so "moong dal" wins over "dal".
FOOD_COMPOSITION: tuple[FoodComposition, ...] = (
    # ── Grains and flours (dry) ──────────────────────────────────────────────
    _f("rice", "rice|chawal|steamed rice|jeera rice|white rice", "grain", 345, 6.8, 78.2, 0.5, 1.0),
    _f("brown rice", "brown rice|hand pounded rice|parboiled rice", "grain", 346, 7.9, 76.2, 2.7, 3.5),
    _f("atta", "atta|wheat flour|whole wheat|roti|chapati|phulka|paratha|thepla|multigrain", "grain", 341, 12.1, 69.4, 1.7, 11.2),
    _f("maida", "maida|refined flour|white bread", "grain", 348, 11.0, 73.9, 0.9, 2.7),
    _f("multigrain bread", "multigrain bread|brown bread|toast|bread", "grain", 265, 9.0, 45.0, 4.0, 6.0),
    _f("poha", "poha|flattened rice|aval", "grain", 346, 6.6, 77.3, 1.2, 2.2),
    _f("oats", "oats|rolled oats|oatmeal", "grain", 389, 16.9, 66.3, 6.9, 10.6),
    _f("ragi", "ragi|finger millet|ragi flour|nachni", "grain", 328, 7.2, 72.0, 1.9, 11.2),
    _f("bajra", "bajra|pearl millet", "grain", 348, 10.9, 67.5, 5.4, 11.5),
    _f("jowar", "jowar|sorghum", "grain", 334, 10.0, 67.7, 1.7, 10.2),
    _f("millet", "millet|foxtail millet|little millet|samai", "grain", 341, 9.0, 68.0, 3.0, 9.0),
    _f("broken wheat", "broken wheat|dalia|daliya|bulgur", "grain", 342, 12.0, 70.0, 1.5, 12.0),
    _f("semiya", "semiya|vermicelli|sevai", "grain", 350, 10.0, 74.0, 1.0, 2.5),
    _f("rava", "rava|sooji|semolina|suji", "grain", 348, 10.4, 74.8, 0.8, 3.9),
    _f("idli rice", "idli rice|idli|dosa|uttapam|appam|pesarattu|adai|akki roti", "grain", 340, 7.0, 76.0, 0.8, 1.5),
    _f("corn", "corn|makai|sweet corn|bhutta", "grain", 125, 4.7, 25.1, 1.4, 2.7),

    # ── Pulses and legumes (dry) ─────────────────────────────────────────────
    _f("toor dal", "toor dal|toor|arhar|tur dal|pigeon pea|sambar", "pulse", 335, 22.3, 57.6, 1.7, 15.0),
    _f("moong dal", "moong dal|moong|green gram|mung|pesarattu batter", "pulse", 334, 24.0, 56.7, 1.2, 16.3),
    _f("masoor dal", "masoor dal|masoor|red lentil|lentil", "pulse", 343, 25.1, 59.0, 0.7, 10.8),
    _f("chana dal", "chana dal|bengal gram|split chickpea", "pulse", 360, 20.8, 60.0, 5.3, 11.0),
    _f("urad dal", "urad dal|urad|black gram", "pulse", 341, 24.0, 56.6, 1.4, 14.0),
    _f("rajma", "rajma|kidney bean|kidney beans", "pulse", 333, 22.9, 60.0, 1.3, 24.9),
    _f("chickpea", "chickpea|chana|chole|kabuli chana|roasted chana|chana masala", "pulse", 364, 18.7, 60.9, 5.3, 17.4),
    _f("besan", "besan|gram flour|chilla|cheela", "pulse", 372, 22.4, 57.8, 6.7, 10.8),
    _f("sprouts", "sprouts|sprouted moong|sprout|moong sprouts", "pulse", 120, 9.0, 20.0, 0.6, 7.0),
    _f("soy chunks", "soy chunks|soya chunks|soya|soybean|nutrela|textured soy", "protein", 345, 52.0, 33.0, 0.5, 13.0),
    _f("peas", "peas|matar|green peas", "vegetable", 81, 5.4, 14.5, 0.4, 5.1),

    # ── Dairy and animal protein ─────────────────────────────────────────────
    _f("milk", "milk|doodh|toned milk", "dairy", 61, 3.2, 4.8, 3.3, 0.0),
    _f("curd", "curd|dahi|yogurt|raita", "dairy", 60, 3.1, 4.7, 3.3, 0.0),
    _f("buttermilk", "buttermilk|chaas|lassi", "dairy", 40, 2.0, 4.5, 1.5, 0.0),
    _f("paneer", "paneer|cottage cheese", "protein", 265, 18.3, 1.2, 20.8, 0.0),
    _f("tofu", "tofu|bean curd", "protein", 76, 8.1, 1.9, 4.8, 0.3),
    _f("cheese", "cheese|processed cheese", "protein", 348, 24.0, 2.4, 27.0, 0.0),
    _f("egg", "egg|anda|omelette|bhurji", "protein", 155, 12.6, 1.1, 10.6, 0.0),
    _f("chicken", "chicken|murgh", "protein", 239, 27.3, 0.0, 13.6, 0.0),
    _f("fish", "fish|rohu|pomfret|machli|surmai", "protein", 180, 22.1, 0.0, 9.0, 0.0),
    _f("mutton", "mutton|lamb|goat meat", "protein", 258, 25.6, 0.0, 16.9, 0.0),
    _f("prawn", "prawn|shrimp|jhinga", "protein", 99, 20.9, 0.9, 1.1, 0.0),

    # ── Vegetables ───────────────────────────────────────────────────────────
    _f("mixed vegetables", "mixed vegetables|vegetables|vegetable|sabzi|veg|kootu|avial|poriyal|stew", "vegetable", 45, 2.2, 8.4, 0.3, 3.1),
    _f("onion", "onion|pyaz|kanda", "vegetable", 40, 1.1, 9.3, 0.1, 1.7),
    _f("tomato", "tomato|tamatar", "vegetable", 18, 0.9, 3.9, 0.2, 1.2),
    _f("potato", "potato|aloo|batata", "vegetable", 77, 2.0, 17.5, 0.1, 2.2),
    _f("spinach", "spinach|palak", "vegetable", 23, 2.9, 3.6, 0.4, 2.2),
    _f("methi", "methi|fenugreek leaves", "vegetable", 49, 4.4, 6.0, 0.9, 1.1),
    _f("cabbage", "cabbage|patta gobi", "vegetable", 25, 1.3, 5.8, 0.1, 2.5),
    _f("cauliflower", "cauliflower|gobi|phool gobi", "vegetable", 25, 1.9, 5.0, 0.3, 2.0),
    _f("carrot", "carrot|gajar", "vegetable", 41, 0.9, 9.6, 0.2, 2.8),
    _f("cucumber", "cucumber|kheera|kachumber", "vegetable", 15, 0.7, 3.6, 0.1, 0.5),
    _f("lauki", "lauki|bottle gourd|doodhi", "vegetable", 14, 0.6, 3.4, 0.0, 0.5),
    _f("tinda", "tinda|round gourd|tinde", "vegetable", 18, 1.0, 3.4, 0.2, 1.0),
    _f("bhindi", "bhindi|okra|lady finger", "vegetable", 33, 1.9, 7.5, 0.2, 3.2),
    _f("karela", "karela|bitter gourd", "vegetable", 17, 1.0, 3.7, 0.2, 2.8),
    _f("beans", "beans|french beans|green beans", "vegetable", 31, 1.8, 7.1, 0.1, 2.7),
    _f("brinjal", "brinjal|baingan|eggplant|aubergine", "vegetable", 25, 1.0, 5.9, 0.2, 3.0),
    _f("pumpkin", "pumpkin|kaddu|sitaphal", "vegetable", 26, 1.0, 6.5, 0.1, 0.5),
    _f("salad", "salad|green salad|kachumber salad", "vegetable", 25, 1.3, 5.0, 0.2, 1.8),

    # ── Fruit ────────────────────────────────────────────────────────────────
    _f("seasonal fruit", "seasonal fruit|fruit|fruits", "fruit", 62, 0.8, 15.0, 0.2, 2.2),
    _f("banana", "banana|kela", "fruit", 89, 1.1, 22.8, 0.3, 2.6),
    _f("apple", "apple|seb", "fruit", 52, 0.3, 13.8, 0.2, 2.4),
    _f("guava", "guava|amrood", "fruit", 68, 2.6, 14.3, 1.0, 5.4),
    _f("papaya", "papaya|papita", "fruit", 43, 0.5, 10.8, 0.3, 1.7),
    _f("orange", "orange|santra|mosambi", "fruit", 47, 0.9, 11.8, 0.1, 2.4),

    # ── Nuts, seeds, fats, sweeteners ────────────────────────────────────────
    _f("peanut", "peanut|peanuts|groundnut|moongphali", "nut", 567, 25.8, 16.1, 49.2, 8.5),
    _f("almond", "almond|almonds|badam", "nut", 579, 21.2, 21.6, 49.9, 12.5),
    _f("nuts", "nuts|mixed nuts|dry fruits|cashew|kaju|walnut", "nut", 570, 18.0, 25.0, 46.0, 7.0),
    _f("makhana", "makhana|fox nut|lotus seed", "nut", 347, 9.7, 76.9, 0.1, 14.5),
    _f("coconut", "coconut|nariyal|fresh coconut", "nut", 354, 3.3, 15.2, 33.5, 9.0),
    _f("sesame", "sesame|til", "nut", 573, 17.7, 23.4, 49.7, 11.8),
    _f("oil", "oil|cooking oil|mustard oil|sunflower oil|groundnut oil", "fat", 884, 0.0, 0.0, 100.0, 0.0),
    _f("ghee", "ghee|clarified butter|butter", "fat", 900, 0.0, 0.0, 100.0, 0.0),
    _f("jaggery", "jaggery|gur|sugar|cheeni|honey", "sweetener", 383, 0.4, 98.0, 0.1, 0.0),

    # ── Aromatics and condiments ─────────────────────────────────────────────
    _f("spices", "spices|spice|masala|chaat masala|garam masala|turmeric|haldi|chilli|pepper", "spice", 300, 11.0, 50.0, 8.0, 25.0),
    _f("cumin", "cumin|jeera|cumin seeds|mustard seeds|rai", "spice", 375, 17.8, 44.2, 22.3, 10.5),
    _f("ginger", "ginger|adrak", "spice", 80, 1.8, 17.8, 0.8, 2.0),
    _f("garlic", "garlic|lehsun", "spice", 149, 6.4, 33.1, 0.5, 2.1),
    _f("coriander", "coriander|dhania|cilantro|curry leaves|mint|pudina", "spice", 23, 2.1, 3.7, 0.5, 2.8),
    _f("lemon", "lemon|nimbu|lime|tamarind|imli", "spice", 29, 1.1, 9.3, 0.3, 2.8),
    _f("chutney", "chutney|sauce|pickle|achar", "spice", 120, 3.0, 12.0, 6.0, 4.0),
    _f("water", "water|pani", "spice", 0, 0.0, 0.0, 0.0, 0.0),
)

#: Longest alias first so a specific match beats a generic one.
_ALIAS_INDEX: list[tuple[str, FoodComposition]] = sorted(
    ((alias, food) for food in FOOD_COMPOSITION for alias in food.aliases),
    key=lambda pair: len(pair[0]),
    reverse=True,
)


def find_composition(ingredient: str) -> FoodComposition | None:
    """Resolve a free-text ingredient to a composition row, or None."""
    text = (ingredient or "").strip().lower()
    if not text:
        return None
    for alias, food in _ALIAS_INDEX:
        if re.search(rf"\b{re.escape(alias)}s?\b", text):
            return food
    return None


@dataclass
class MealNutrition:
    """Macros for one meal, plus how much of it could actually be computed."""

    calories: float | None
    protein_g: float | None
    carbs_g: float | None
    fat_g: float | None
    fiber_g: float | None
    #: Per-ingredient dry/raw grams that produce the above.
    portions: dict[str, float] = field(default_factory=dict)
    #: "computed"  — every ingredient resolved
    #: "estimated" — most resolved; treat as indicative
    #: "unavailable" — too little resolved to state a number, macros are None
    confidence: str = "computed"
    unresolved: list[str] = field(default_factory=list)


#: Below this share of resolved ingredients we decline to give a number at all.
MIN_RESOLVED_FRACTION = 0.6


def estimate_meal_nutrition(
    ingredients: Iterable[str],
    target_kcal: float,
) -> MealNutrition:
    """
    Portion a dish to its energy allocation and report what it then contains.

    `target_kcal` is the slot's share of the day's prescription — the one number
    that is genuinely prescribed rather than observed. Everything else is derived
    from the food, so two different dishes at the same calorie level no longer
    report identical protein and carbohydrate.

    Returns macros of None with confidence "unavailable" when too few
    ingredients resolve. A blank field the UI can label "not calculated" is
    honest; an interpolated number is not.
    """
    items = [str(item).strip() for item in ingredients if str(item).strip()]
    if not items or target_kcal <= 0:
        return MealNutrition(None, None, None, None, None, confidence="unavailable", unresolved=items)

    # Two labels can name the same food — an LLM may list both "atta" and
    # "roti", or "chana" and "chole". Treating them as separate ingredients
    # doubles the staple and tells the user to weigh out the same thing twice,
    # so the first label wins and later duplicates are dropped.
    resolved: list[tuple[str, FoodComposition]] = []
    unresolved: list[str] = []
    seen_foods: set[str] = set()
    duplicates: list[str] = []
    for item in items:
        food = find_composition(item)
        if food is None:
            unresolved.append(item)
        elif food.name in seen_foods:
            duplicates.append(item)
        else:
            seen_foods.add(food.name)
            resolved.append((item, food))

    # A duplicate is understood, not unknown, so it must not drag the resolved
    # fraction down and push an otherwise fine meal to "unavailable".
    items = [item for item in items if item not in duplicates]

    if not resolved or len(resolved) / len(items) < MIN_RESOLVED_FRACTION:
        return MealNutrition(
            None, None, None, None, None,
            confidence="unavailable", unresolved=unresolved,
        )

    # Fat and sugar are measured out by the spoon, so they get a fixed serving
    # and only the rest of the dish is scaled to fill the remaining energy.
    portions: dict[str, float] = {}
    fixed = [(label, food) for label, food in resolved if food.role in FIXED_SERVING_GRAMS]
    scaled = [(label, food) for label, food in resolved if food.role not in FIXED_SERVING_GRAMS]

    fixed_kcal = 0.0
    if fixed and scaled:
        for label, food in fixed:
            portions[label] = FIXED_SERVING_GRAMS[food.role]
        fixed_kcal = sum(food.kcal * portions[label] / 100 for label, food in fixed)
        ceiling_kcal = FIXED_ROLE_MAX_ENERGY_SHARE * target_kcal
        if fixed_kcal > ceiling_kcal:
            shrink = ceiling_kcal / fixed_kcal
            for label, _ in fixed:
                portions[label] *= shrink
            fixed_kcal = ceiling_kcal
    else:
        # A dish that is *only* fat and sugar has nothing to hang a fixed
        # serving on, so fall back to scaling everything proportionally.
        scaled = resolved

    # One "unit" of the remaining mixture: each ingredient at its relative weight.
    unit_kcal = sum(food.weight * food.kcal / 100 for _, food in scaled)
    if unit_kcal <= 0:
        # Water and zero-energy aromatics only — there is no portion that
        # reaches the target, so do not pretend otherwise.
        return MealNutrition(
            None, None, None, None, None,
            confidence="unavailable", unresolved=unresolved,
        )

    scale = max(target_kcal - fixed_kcal, 0.0) / unit_kcal

    # Scale toward the target, but never past a realistic serving. Anything a
    # cap holds back is redistributed across the ingredients that still have
    # headroom, so a dish reaches its allocation where the food allows it and
    # falls honestly short where it does not.
    for label, food in scaled:
        portions[label] = min(food.weight * scale, food.max_grams)

    for _ in range(4):
        shortfall = target_kcal - sum(
            food.kcal * portions[label] / 100 for label, food in resolved
        )
        headroom = [
            (label, food) for label, food in scaled
            if portions[label] < food.max_grams - 0.01 and food.kcal > 0
        ]
        if shortfall <= 1.0 or not headroom:
            break
        unit = sum(food.weight * food.kcal / 100 for _, food in headroom)
        if unit <= 0:
            break
        boost = shortfall / unit
        for label, food in headroom:
            portions[label] = min(portions[label] + food.weight * boost, food.max_grams)

    # Every ingredient can sit under its own cap and the plate still be absurd.
    # Shrink the bulk of the dish to something servable; the energy shortfall
    # that follows is reported rather than portioned away.
    mass_ceiling = MEAL_BASE_GRAMS + MEAL_GRAMS_PER_KCAL * target_kcal
    total_mass = sum(portions.values())
    scalable_mass = sum(portions[label] for label, _ in scaled)
    if total_mass > mass_ceiling and scalable_mass > total_mass - mass_ceiling:
        keep = (scalable_mass - (total_mass - mass_ceiling)) / scalable_mass
        for label, _ in scaled:
            portions[label] *= keep

    totals = {"protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fiber_g": 0.0, "kcal": 0.0}
    for label, food in resolved:
        factor = portions[label] / 100
        totals["kcal"] += food.kcal * factor
        totals["protein_g"] += food.protein_g * factor
        totals["carbs_g"] += food.carbs_g * factor
        totals["fat_g"] += food.fat_g * factor
        totals["fiber_g"] += food.fiber_g * factor

    return MealNutrition(
        calories=round(totals["kcal"], 1),
        protein_g=round(totals["protein_g"], 1),
        carbs_g=round(totals["carbs_g"], 1),
        fat_g=round(totals["fat_g"], 1),
        fiber_g=round(totals["fiber_g"], 1),
        portions={label: round(grams, 1) for label, grams in portions.items()},
        confidence="computed" if not unresolved else "estimated",
        unresolved=unresolved,
    )
