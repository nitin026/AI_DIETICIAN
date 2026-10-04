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
and flours, raw edible portion for vegetables, fruit, meat and fish. That
matches how the grocery list and the price catalog work.

SOURCES
-------
Every row records where its numbers come from (`FoodComposition.source`).

* Rows with an IFCT code take protein, fat, available carbohydrate, fibre and
  minerals from the Indian Food Composition Tables 2017 (Longvah T et al., NIN
  Hyderabad; data/ifct2017.json, built by scripts/build_ifct_dataset.py).
  Where several IFCT entries describe the same food (six brinjal varieties,
  four chicken cuts) the row is their mean.
* Energy for IFCT rows is computed from the macros with IFCT's own factors
  (17 kJ/g protein and carbohydrate, 37 kJ/g fat, 8 kJ/g soluble fibre), not
  read from the printed energy column: that column has at least one misprint
  (chicken leg, N001, printed 1605 kJ for 19 g protein and 13 g fat).
* Foods IFCT 2017 does not cover (oils, ghee, curd, oats, poha, bread, tofu,
  sabudana, honey...) keep a stated secondary source.

An earlier version of this table claimed IFCT 2017 throughout. It was not:
grains matched the 1989 "Nutritive Value of Indian Foods", and meat and fish
were USDA *cooked* values labelled raw, which overstated protein by 25-40%
and under-sized every non-vegetarian portion.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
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

#: Minerals carried for rules that need them (potassium and phosphorus in kidney
#: disease, sodium in hypertension, iron and calcium adequacy).
MICRO_KEYS = ("iron_mg", "calcium_mg", "potassium_mg", "phosphorus_mg", "sodium_mg", "zinc_mg")

IFCT_PATH = Path(__file__).resolve().parents[2] / "data" / "ifct2017.json"
IFCT_CITATION = "IFCT 2017 (Longvah T et al., ICMR-NIN Hyderabad)"
USDA = "USDA FoodData Central"
NVIF = "Nutritive Value of Indian Foods (Gopalan C et al., NIN 1989)"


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
    source: str = ""
    micros: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def weight(self) -> float:
        return ROLE_WEIGHTS.get(self.role, 1.0)

    @property
    def max_grams(self) -> float:
        return ROLE_MAX_GRAMS.get(self.role, 200.0)


@lru_cache(maxsize=1)
def _ifct_index() -> dict[str, dict]:
    with IFCT_PATH.open(encoding="utf-8") as handle:
        return {food["code"]: food for food in json.load(handle)}


def _ifct_energy_kcal(p: float, f: float, c: float, soluble_fibre: float) -> float:
    """IFCT 2017's energy factors: 17/37/17 kJ per g, 8 kJ per g soluble fibre."""
    return (17 * p + 37 * f + 17 * c + 8 * soluble_fibre) / 4.184


def _from_ifct(name: str, aliases: str, role: str, codes: str) -> FoodComposition:
    """A row whose numbers are the mean of one or more IFCT 2017 entries."""
    index = _ifct_index()
    entries = [index[code.strip()]["per_100g"] for code in codes.split(",")]

    def mean(key: str) -> float:
        values = [e.get(key) for e in entries if e.get(key) is not None]
        return sum(values) / len(values) if values else 0.0

    protein, fat, carbs = mean("protein_g"), mean("fat_g"), mean("carbohydrate_g")
    fibre, soluble = mean("fibre_total_g"), mean("fibre_soluble_g")
    kcal = _ifct_energy_kcal(protein, fat, carbs, soluble)
    micros = {key: round(mean(key), 2) for key in MICRO_KEYS}
    # The solver and its tests treat carbs_g as total carbohydrate (fibre
    # included), the convention of the rows this table started with; IFCT
    # reports available carbohydrate, so fibre is added back here.
    return FoodComposition(
        name, tuple(a.strip() for a in aliases.split("|")), role,
        round(kcal, 1), round(protein, 1), round(carbs + fibre, 1), round(fat, 1), round(fibre, 1),
        source=f"{IFCT_CITATION}: {codes.replace(' ', '')}", micros=micros,
    )


def _f(name: str, aliases: str, role: str, kcal: float, p: float, c: float, fat: float,
       fib: float, source: str, **micros: float) -> FoodComposition:
    """A row from a stated non-IFCT source."""
    return FoodComposition(name, tuple(a.strip() for a in aliases.split("|")), role,
                           kcal, p, c, fat, fib, source=source, micros=micros)


def _derived(name: str, aliases: str, role: str, parts: list[tuple[FoodComposition, float]],
             note: str) -> FoodComposition:
    """A row computed as a weighted mix of other rows (e.g. curd from milk)."""
    total = sum(weight for _, weight in parts)

    def mix(attr: str) -> float:
        return sum(getattr(food, attr) * weight for food, weight in parts) / total

    micros = {
        key: round(sum(food.micros.get(key, 0.0) * weight for food, weight in parts) / total, 2)
        for key in MICRO_KEYS
    }
    return FoodComposition(
        name, tuple(a.strip() for a in aliases.split("|")), role,
        round(mix("kcal"), 1), round(mix("protein_g"), 1), round(mix("carbs_g"), 1),
        round(mix("fat_g"), 1), round(mix("fiber_g"), 1), source=note, micros=micros,
    )


def _build_table() -> tuple[FoodComposition, ...]:
    I = _from_ifct  # noqa: E741 - reads as a table
    rows: list[FoodComposition] = [
        # ── Grains, millets and flours (dry) ─────────────────────────────────
        I("rice", "rice|chawal|steamed rice|jeera rice|white rice|rice flour|akki", "grain", "A015"),
        I("brown rice", "brown rice|hand pounded rice", "grain", "A013"),
        I("parboiled rice", "parboiled rice|ukda chawal|boiled rice", "grain", "A014"),
        I("atta", "atta|wheat flour|whole wheat|whole wheat flour|roti|chapati|phulka|paratha|thepla|multigrain atta", "grain", "A019"),
        I("maida", "maida|refined flour|refined wheat flour", "grain", "A018"),
        I("ragi", "ragi|finger millet|ragi flour|nachni|mandua", "grain", "A010"),
        I("bajra", "bajra|pearl millet|kambu|sajje", "grain", "A003"),
        I("jowar", "jowar|sorghum|cholam|jola", "grain", "A005"),
        I("barley", "barley|jau|jav", "grain", "A004"),
        I("millet", "millet|little millet|samai|kutki|kodo|kodo millet|varagu|foxtail millet|kangni|navane", "grain", "A016,A017"),
        I("broken wheat", "broken wheat|dalia|daliya|bulgur|lapsi", "grain", "A021"),
        I("semiya", "semiya|vermicelli|sevai", "grain", "A023"),
        I("rava", "rava|sooji|semolina|suji", "grain", "A022"),
        I("maize flour", "maize flour|makki|makki atta|cornmeal|maize", "grain", "A006"),
        I("corn", "corn|sweet corn|bhutta|corn on the cob", "grain", "A008"),
        I("amaranth seed", "rajgira|amaranth seed|ramdana|amaranth flour|rajgira atta", "grain", "A001,A002"),
        _f("oats", "oats|rolled oats|oatmeal", "grain", 389, 16.9, 66.3, 6.9, 10.6, f"{USDA} 173904"),
        _f("poha", "poha|flattened rice|aval|chivda|rice flakes", "grain", 346, 6.6, 77.3, 1.2, 2.2, NVIF),
        _f("bread", "bread|white bread|multigrain bread|brown bread|toast|pav", "grain", 265, 9.0, 49.0, 3.2, 2.7, f"{USDA} 172686 (white bread)"),
        _f("sabudana", "sabudana|sago|tapioca pearls|javvarisi", "grain", 358, 0.2, 88.7, 0.0, 0.9, f"{USDA} 168731 (tapioca pearl)"),
        _f("kuttu", "kuttu|buckwheat|kuttu atta|buckwheat flour", "grain", 335, 12.6, 70.6, 3.1, 10.0, f"{USDA} 170287 (buckwheat flour)"),
        _f("singhara atta", "singhara atta|water chestnut flour|singhare ka atta", "grain", 356, 4.4, 85.0, 0.8, 4.8, "Estimate: dried water chestnut (IFCT F016) to ~10% moisture"),

        # ── Pulses and legumes (dry) ────────────────────────────────────────
        I("toor dal", "toor dal|toor|arhar|tur dal|pigeon pea|red gram", "pulse", "B021"),
        I("moong dal", "moong dal|yellow moong|green gram dal|mung dal|dhuli moong", "pulse", "B010"),
        I("whole moong", "whole moong|sabut moong|green gram|green gram whole|mung bean|moong|mung", "pulse", "B011"),
        I("masoor dal", "masoor dal|red lentil|lentil|lentils", "pulse", "B013"),
        I("whole masoor", "whole masoor|sabut masoor|brown lentil", "pulse", "B014"),
        I("chana dal", "chana dal|bengal gram dal|split chickpea", "pulse", "B001"),
        I("urad dal", "urad dal|black gram dal|dhuli urad|urad", "pulse", "B003"),
        I("whole urad", "whole urad|sabut urad|black gram|kali dal", "pulse", "B004"),
        I("rajma", "rajma|kidney bean|kidney beans|red kidney beans", "pulse", "B020"),
        I("chickpea", "chickpea|chickpeas|chana|chole|kabuli chana|kala chana|roasted chana|bengal gram", "pulse", "B002"),
        I("besan", "besan|gram flour|chickpea flour", "pulse", "B001"),
        I("horse gram", "horse gram|kulthi|kulith|hurali|kollu", "pulse", "B012"),
        I("cowpea", "cowpea|lobia|chawli|black eyed peas|alsande", "pulse", "B005,B006"),
        I("moth bean", "moth|moth bean|matki", "pulse", "B016"),
        I("dry peas", "dry peas|safed matar|white peas|vatana|ragda", "pulse", "B017"),
        I("soybean", "soybean|soya bean|soybeans", "pulse", "B024,B025"),
        _f("soy chunks", "soy chunks|soya chunks|soya|nutrela|textured soy|soya granules", "protein", 345, 52.0, 33.0, 0.5, 13.0, f"{USDA} 174276 (defatted soy flour)"),

        # ── Milk and milk products ──────────────────────────────────────────
        I("milk", "milk|doodh|cow milk|whole milk", "dairy", "L002"),
        I("buffalo milk", "buffalo milk|bhains ka doodh", "dairy", "L001"),
        I("paneer", "paneer|cottage cheese|chhena", "protein", "L003"),
        I("khoa", "khoa|khoya|mawa", "dairy", "L004"),
        _f("toned milk", "toned milk|double toned milk|skimmed milk", "dairy", 58, 3.0, 4.7, 3.0, 0.0, "FSSAI toned-milk standard (3.0% fat, 8.5% SNF)"),
        _f("cheese", "cheese|processed cheese|cheese slice", "protein", 348, 24.0, 2.4, 27.0, 0.0, f"{USDA} 173430"),
        _f("tofu", "tofu|bean curd|soy paneer", "protein", 76, 8.1, 1.9, 4.8, 0.3, f"{USDA} 172475"),

        # ── Egg, poultry, meat, fish (raw edible portion) ───────────────────
        I("egg", "egg|eggs|anda|omelette|omelet|bhurji|boiled egg", "protein", "M001"),
        I("chicken", "chicken|murgh|murg|chicken curry cut", "protein", "N001,N002,N003,N004"),
        I("chicken breast", "chicken breast|boneless chicken", "protein", "N003"),
        I("mutton", "mutton|goat|goat meat|bakra|gosht|lamb", "protein", "O001,O002,O003"),
        I("fish", "fish|machli|machhi|meen|rohu|freshwater fish", "protein", "S006"),
        I("catla", "catla|katla|bhakur", "protein", "S002"),
        I("pomfret", "pomfret|paplet|avoli", "protein", "P055,P056,P057"),
        I("mackerel", "mackerel|bangda|bangude|ayala|surmai|seer fish|king fish", "protein", "P034"),
        I("hilsa", "hilsa|ilish|hilsha", "protein", "P017"),
        I("sardine", "sardine|mathi|chaala|tarli", "protein", "P071"),
        I("tuna", "tuna|choora", "protein", "P084"),
        I("prawn", "prawn|prawns|shrimp|jhinga|chingri|kolambi", "protein", "S008,S009"),
        I("crab", "crab|kekda|nandu", "protein", "Q002"),
        I("pork", "pork|ham", "protein", "O048,O049"),
        I("beef", "beef|buff|buffalo meat|carabeef", "protein", "O025,O027"),

        # ── Vegetables (raw) ────────────────────────────────────────────────
        I("onion", "onion|onions|pyaz|pyaaz|kanda|vengayam", "vegetable", "G017"),
        I("tomato", "tomato|tomatoes|tamatar|thakkali", "vegetable", "D076"),
        I("potato", "potato|potatoes|aloo|batata|urulai", "vegetable", "F006,F007"),
        I("sweet potato", "sweet potato|shakarkand|ratalu|genasu", "vegetable", "F013,F014"),
        I("spinach", "spinach|palak|keerai", "vegetable", "C033"),
        I("methi", "methi|fenugreek leaves|menthya soppu", "vegetable", "C020"),
        I("amaranth leaves", "amaranth leaves|chaulai|cholai|thotakura|harive", "vegetable", "C002"),
        I("mustard greens", "sarson|mustard greens|mustard leaves|sarson ka saag", "vegetable", "C026"),
        I("drumstick leaves", "drumstick leaves|moringa leaves|murungai keerai|sahjan patta", "vegetable", "C019"),
        I("cabbage", "cabbage|patta gobi|band gobi|muttaikose", "vegetable", "C015"),
        I("cauliflower", "cauliflower|gobi|phool gobi", "vegetable", "D036"),
        I("carrot", "carrot|carrots|gajar", "vegetable", "F002"),
        I("beetroot", "beetroot|beet|chukandar", "vegetable", "F001"),
        I("radish", "radish|mooli|mullangi", "vegetable", "F010"),
        I("cucumber", "cucumber|kheera|kakdi|kachumber", "vegetable", "D043"),
        I("lauki", "lauki|bottle gourd|doodhi|ghiya|sorakaya", "vegetable", "D007,D008"),
        I("tinda", "tinda|round gourd|tinde", "vegetable", "D073"),
        I("ridge gourd", "ridge gourd|turai|tori|peerkangai|beerakaya", "vegetable", "D068"),
        I("snake gourd", "snake gourd|chichinda|padwal|pudalangai", "vegetable", "D070,D071,D072"),
        I("bhindi", "bhindi|okra|lady finger|ladies finger|vendakkai", "vegetable", "D056"),
        I("karela", "karela|bitter gourd|pavakkai|kakarakaya", "vegetable", "D004,D005,D006"),
        I("beans", "beans|french beans|green beans|farasbi", "vegetable", "D049,D050"),
        I("cluster beans", "cluster beans|gavar|guar|kothavarangai", "vegetable", "D039"),
        I("brinjal", "brinjal|baingan|eggplant|aubergine|vankaya|kathirikai", "vegetable", "D010,D011,D012,D013,D014,D015"),
        I("pumpkin", "pumpkin|kaddu|lal kaddu|parangikai|sitaphal sabzi|sitaphal ki sabzi", "vegetable", "D066"),
        I("green peas", "peas|matar|green peas|hara matar", "vegetable", "D061"),
        I("capsicum", "capsicum|shimla mirch|bell pepper", "vegetable", "D033"),
        I("drumstick", "drumstick|drumsticks|sahjan|murungakkai|moringa pods", "vegetable", "D046"),
        I("raw banana", "raw banana|kacha kela|vazhakkai|plantain", "vegetable", "D063"),
        I("raw papaya", "raw papaya|kacha papita", "vegetable", "D059"),
        I("arbi", "arbi|colocasia|taro|seppankizhangu", "vegetable", "F004"),
        I("yam", "yam|suran|jimikand|elephant foot yam|senai", "vegetable", "F017"),
        I("mushroom", "mushroom|mushrooms|khumbi|button mushroom", "vegetable", "J001"),

        # ── Fruit (edible portion) ──────────────────────────────────────────
        I("banana", "banana|kela|vazhaipazham", "fruit", "E012"),
        I("apple", "apple|seb", "fruit", "E001"),
        I("guava", "guava|amrood|peru|koyya", "fruit", "E028"),
        I("papaya", "papaya|papita|ripe papaya", "fruit", "E049"),
        I("orange", "orange|santra|narangi|mosambi|sweet lime|kinnow", "fruit", "E047"),
        I("mango", "mango|aam|mambazham", "fruit", "E036,E037,E038,E039,E040"),
        I("pomegranate", "pomegranate|anar|anaar", "fruit", "E055"),
        I("grapes", "grapes|angoor", "fruit", "E022,E023,E025,E026"),
        I("watermelon", "watermelon|tarbooz|tarbuj", "fruit", "E065,E066"),
        I("pineapple", "pineapple|ananas", "fruit", "E053"),
        I("sapota", "sapota|chikoo|chiku", "fruit", "E060"),
        I("custard apple", "custard apple|sitaphal|sharifa|seetha pazham", "fruit", "E016"),
        I("amla", "amla|gooseberry|indian gooseberry|nellikai", "fruit", "E021"),
        I("dates", "dates|khajoor|kharjur", "fruit", "E017,E018"),
        I("raisins", "raisins|kishmish|munakka|dry grapes", "fruit", "E057,E058"),

        # ── Nuts and oilseeds ───────────────────────────────────────────────
        I("peanut", "peanut|peanuts|groundnut|groundnuts|moongphali|mungfali|shengdana|kadalai", "nut", "H012"),
        I("almond", "almond|almonds|badam", "nut", "H001"),
        I("cashew", "cashew|cashews|kaju|cashew nut", "nut", "H005"),
        I("walnut", "walnut|walnuts|akhrot", "nut", "H021"),
        I("coconut", "coconut|nariyal|fresh coconut|grated coconut|thengai", "nut", "H007"),
        I("dry coconut", "dry coconut|copra|khopra|desiccated coconut", "nut", "H006"),
        I("sesame", "sesame|til|gingelly|sesame seeds|ellu", "nut", "H009,H010,H011"),
        I("flaxseed", "flaxseed|flax seeds|alsi|linseed|agase", "nut", "H014"),
        I("garden cress seeds", "garden cress seeds|halim|aliv|halim seeds", "nut", "H008"),
        _f("makhana", "makhana|fox nut|lotus seed|phool makhana", "nut", 347, 9.7, 76.9, 0.1, 14.5, NVIF),
        _f("chia", "chia|chia seeds", "nut", 486, 16.5, 42.1, 30.7, 34.4, f"{USDA} 170554"),

        # ── Fats, oils and sweeteners ───────────────────────────────────────
        _f("oil", "oil|cooking oil|mustard oil|sunflower oil|groundnut oil|rice bran oil|coconut oil|sesame oil|til oil|refined oil", "fat", 884, 0.0, 0.0, 100.0, 0.0, f"{USDA} (vegetable oils, 100% fat)"),
        _f("ghee", "ghee|clarified butter|desi ghee", "fat", 900, 0.0, 0.0, 99.8, 0.0, f"{USDA} 171314 (ghee)"),
        _f("butter", "butter|makhan|white butter", "fat", 717, 0.9, 0.1, 81.1, 0.0, f"{USDA} 173410"),
        I("jaggery", "jaggery|gur|gud|vellam|bella", "sweetener", "I001"),
        _f("sugar", "sugar|cheeni|shakkar|chini|mishri", "sweetener", 387, 0.0, 99.98, 0.0, 0.0, f"{USDA} 169655"),
        _f("honey", "honey|shahad|madhu", "sweetener", 304, 0.3, 82.4, 0.0, 0.2, f"{USDA} 169640"),

        # ── Spices, condiments, aromatics ───────────────────────────────────
        I("cumin", "cumin|jeera|cumin seeds|jeera powder", "spice", "G025"),
        I("turmeric", "turmeric|haldi|manjal", "spice", "G033"),
        I("coriander seeds", "coriander seeds|dhania powder|coriander powder|dhaniya powder", "spice", "G024"),
        I("coriander", "coriander|coriander leaves|dhania|dhaniya|cilantro|kothamalli", "spice", "G009"),
        I("mint", "mint|pudina|mint leaves", "spice", "G016"),
        I("curry leaves", "curry leaves|kadi patta|karivepaku|kariveppilai", "spice", "G010"),
        I("ginger", "ginger|adrak|inji", "spice", "G014"),
        I("garlic", "garlic|lehsun|lahsun|poondu|vellulli", "spice", "G011,G012"),
        I("green chilli", "green chilli|green chillies|hari mirch|mirchi|chilli|chillies", "spice", "G008"),
        I("black pepper", "black pepper|pepper|kali mirch|milagu", "spice", "G031"),
        I("mustard seeds", "mustard seeds|rai|sarson seeds|kadugu", "spice", "H013"),
        I("fenugreek seeds", "fenugreek seeds|methi seeds|methi dana|vendhayam", "spice", "G026"),
        I("lemon", "lemon|lemon juice|nimbu|lime|elumichai", "spice", "E033"),
        I("tamarind", "tamarind|imli|puli|chinch", "spice", "E064"),
        _f("spices", "spices|spice|masala|chaat masala|garam masala|red chilli powder|chilli powder|sambar powder|rasam powder", "spice", 300, 11.0, 50.0, 8.0, 25.0, "Estimate: typical ground Indian spice blend"),
        _f("chutney", "chutney|sauce|ketchup", "spice", 120, 3.0, 12.0, 6.0, 4.0, "Estimate: mixed chutneys"),
        _f("pickle", "pickle|achar|achaar|oorugai", "spice", 160, 2.0, 8.0, 14.0, 3.0, "Estimate: oil-based Indian pickle", sodium_mg=2500.0),
        _f("salt", "salt|namak|common salt|iodised salt|sendha namak|rock salt|uppu", "spice", 0, 0.0, 0.0, 0.0, 0.0, f"{USDA} 173468 (table salt)", sodium_mg=38758.0),
        _f("water", "water|pani|neer", "spice", 0, 0.0, 0.0, 0.0, 0.0, "By definition"),
    ]
    by_name = {row.name: row for row in rows}

    rows += [
        # Curd and buttermilk are made from milk; IFCT 2017 analyses milk, not
        # curd. Composition per 100 g is taken as that of cow milk, and chaas
        # as one part curd to two parts water.
        _derived("curd", "curd|dahi|yogurt|yoghurt|raita|mosaru|thayir", "dairy",
                 [(by_name["milk"], 1.0)], f"Taken as cow milk ({IFCT_CITATION}: L002)"),
        _derived("buttermilk", "buttermilk|chaas|chhach|majjige|moru|lassi", "dairy",
                 [(by_name["milk"], 1.0), (by_name["water"], 2.0)],
                 f"One part curd (as cow milk, {IFCT_CITATION}: L002) to two parts water"),
        # Indian "sprouts" are germinated whole moong at roughly 60-65% water.
        _derived("sprouts", "sprouts|sprouted moong|sprout|moong sprouts|mixed sprouts", "pulse",
                 [(by_name["whole moong"], 0.4), (by_name["water"], 0.6)],
                 f"Whole green gram ({IFCT_CITATION}: B011) at ~60% added water"),
        _derived("mixed vegetables", "mixed vegetables|vegetables|vegetable|sabzi|subzi|kootu|avial|poriyal|stew|thoran", "vegetable",
                 [(by_name[v], 1.0) for v in ("cauliflower", "carrot", "beans", "green peas", "cabbage")],
                 f"Mean of cauliflower, carrot, beans, peas and cabbage ({IFCT_CITATION})"),
        _derived("salad", "salad|green salad|kachumber salad", "vegetable",
                 [(by_name[v], 1.0) for v in ("cucumber", "tomato", "onion", "carrot")],
                 f"Mean of cucumber, tomato, onion and carrot ({IFCT_CITATION})"),
        _derived("seasonal fruit", "seasonal fruit|fruit|fruits|fruit bowl", "fruit",
                 [(by_name[v], 1.0) for v in ("banana", "apple", "guava", "papaya", "orange")],
                 f"Mean of banana, apple, guava, papaya and orange ({IFCT_CITATION})"),
        _derived("nuts", "nuts|mixed nuts|dry fruits|dry fruit", "nut",
                 [(by_name[v], 1.0) for v in ("almond", "cashew", "walnut")],
                 f"Mean of almond, cashew and walnut ({IFCT_CITATION})"),
    ]
    return tuple(rows)


#: Ordered longest-alias-first at match time, so "moong dal" wins over "dal".
FOOD_COMPOSITION: tuple[FoodComposition, ...] = _build_table()

#: Longest alias first so a specific match beats a generic one.
_ALIAS_INDEX: list[tuple[str, FoodComposition]] = sorted(
    ((alias, food) for food in FOOD_COMPOSITION for alias in food.aliases),
    key=lambda pair: len(pair[0]),
    reverse=True,
)
_ALIAS_PATTERNS = [
    # Hyphens count as part of a word, so "non-veg" never matches "veg".
    (re.compile(rf"(?<![\w-]){re.escape(alias)}s?(?![\w-])"), food)
    for alias, food in _ALIAS_INDEX
]


def find_composition(ingredient: str) -> FoodComposition | None:
    """Resolve a free-text ingredient to a composition row, or None."""
    text = (ingredient or "").strip().lower()
    if not text:
        return None
    for pattern, food in _ALIAS_PATTERNS:
        if pattern.search(text):
            return food
    return None


# ── Household measures ──────────────────────────────────────────────────────

#: [DGI2024] Annexure I: 1 teaspoon = 5 g, 1 tablespoon = 15 g, and the
#: medium katori/cup = 200 ml. Per-food conversions below are approximate
#: household equivalents for RAW quantities, and say so.
TEASPOON_G = 5.0
TABLESPOON_G = 15.0

_HOUSEHOLD: dict[str, tuple[float, str, str]] = {
    # food name: (raw grams per unit, unit singular, unit plural)
    "atta": (30.0, "roti (approx.)", "rotis (approx.)"),
    "egg": (50.0, "egg", "eggs"),
    "bread": (30.0, "slice", "slices"),
    "banana": (100.0, "medium banana", "medium bananas"),
    "apple": (150.0, "medium apple", "medium apples"),
    "orange": (130.0, "medium orange", "medium oranges"),
    "guava": (100.0, "medium guava", "medium guavas"),
    "dates": (8.0, "date", "dates"),
    "almond": (1.2, "almond", "almonds"),
}
#: Raw grams of a dry staple that make roughly one 200 ml katori once cooked.
_KATORI_RAW_G = {"grain": 50.0, "pulse": 40.0}


def household_measure(food: FoodComposition, grams: float) -> str | None:
    """A rough kitchen equivalent for `grams` of raw food, or None if there is no sensible one."""
    if grams <= 0:
        return None
    if food.name in _HOUSEHOLD:
        per_unit, one, many = _HOUSEHOLD[food.name]
        count = grams / per_unit
        rounded = max(round(count * 2) / 2, 0.5)
        return f"{rounded:g} {one if rounded <= 1 else many}"
    if food.role in ("fat", "sweetener") or (food.role == "nut" and grams <= 30):
        spoons = grams / TEASPOON_G
        return f"{max(round(spoons * 2) / 2, 0.5):g} tsp"
    if food.role in _KATORI_RAW_G:
        katori = grams / _KATORI_RAW_G[food.role]
        return f"{max(round(katori * 4) / 4, 0.25):g} katori cooked (approx.)"
    if food.role in ("dairy",):
        return f"{max(round(grams / 200 * 4) / 4, 0.25):g} glass/katori (200 ml)"
    if food.role in ("vegetable", "fruit"):
        return f"{max(round(grams / 100 * 2) / 2, 0.5):g} katori (approx.)"
    return None


# ── The solver ──────────────────────────────────────────────────────────────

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
    #: Kitchen equivalents for `portions`, e.g. {"atta": "2 rotis (approx.)"}.
    household: dict[str, str] = field(default_factory=dict)
    #: Minerals in the meal, from the rows that carry them (IFCT rows do).
    micros: dict[str, float] = field(default_factory=dict)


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

    # Salt is seasoning, not a scalable ingredient: a pinch per dish.
    for label, food in list(scaled):
        if food.name == "salt":
            portions[label] = 1.5
            scaled = [pair for pair in scaled if pair[0] != label]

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
    micros = {key: 0.0 for key in MICRO_KEYS}
    for label, food in resolved:
        factor = portions[label] / 100
        totals["kcal"] += food.kcal * factor
        totals["protein_g"] += food.protein_g * factor
        totals["carbs_g"] += food.carbs_g * factor
        totals["fat_g"] += food.fat_g * factor
        totals["fiber_g"] += food.fiber_g * factor
        for key in MICRO_KEYS:
            micros[key] += food.micros.get(key, 0.0) * factor

    household = {}
    for label, food in resolved:
        measure = household_measure(food, portions[label])
        if measure:
            household[label] = measure

    return MealNutrition(
        calories=round(totals["kcal"], 1),
        protein_g=round(totals["protein_g"], 1),
        carbs_g=round(totals["carbs_g"], 1),
        fat_g=round(totals["fat_g"], 1),
        fiber_g=round(totals["fiber_g"], 1),
        portions={label: round(grams, 1) for label, grams in portions.items()},
        confidence="computed" if not unresolved else "estimated",
        unresolved=unresolved,
        household=household,
        micros={key: round(value, 1) for key, value in micros.items()},
    )
