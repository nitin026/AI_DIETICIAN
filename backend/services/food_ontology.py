"""
services/food_ontology.py
=========================

What a person must never be served, and how to recognise it in a dish.

The meal planner's gate matched each excluded term as a whole word in the
form the user typed it. That missed almost everything that matters:

* "egg" did not match "eggs"; "peanuts" did not match "peanut", so the budget
  substitution step (almond -> peanut) put peanut into a peanut-allergic
  user's plan and the gate passed it;
* "gluten" did not block atta, maida or suji; "dairy" did not block paneer,
  curd or ghee; "fish" did not block rohu, pomfret or surmai;
* Jain, sattvic, halal and pescatarian diets and religious fasts did not exist.

Here every exclusion is expanded to a class of surface forms -- English,
Hindi, regional names, plurals and the common dishes that contain the food --
and dishes are matched on whole tokens, so "egg" matches "eggs" and "anda
curry" but never "eggplant", and "veg" never matches "non-veg".

Some phrases are explicitly *allowed* even though they contain an excluded
token, and are consumed first: "sendha namak" on a vrat day, "eggless cake",
"peanut-free", "soy-free". They are few and listed below.

None of this is a substitute for reading labels. Cross-contamination and
undeclared ingredients are outside what any meal planner can see, and the
plan says so.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable

# ── Classes ─────────────────────────────────────────────────────────────────
# Each class lists normalised phrases (lowercase, single spaces). A trailing
# plural "s"/"es" on the dish side is handled by the matcher, so only the
# singular is needed unless the plural is irregular.

CLASSES: dict[str, tuple[str, ...]] = {
    "peanut": (
        "peanut", "groundnut", "ground nut", "moongphali", "mungfali", "moongfali", "shengdana",
        "singdana", "kadalai", "kadale", "verkadalai", "peanut butter", "peanut oil",
        "groundnut oil", "chikki",
    ),
    "tree_nut": (
        "almond", "badam", "cashew", "kaju", "walnut", "akhrot", "pistachio", "pista",
        "hazelnut", "pecan", "macadamia", "brazil nut", "pine nut", "chilgoza", "dry fruit",
        "dry fruits", "mixed nut", "mixed nuts", "nut", "nuts", "marzipan", "praline",
        "kaju katli", "badam milk", "badam halwa",
    ),
    "dairy": (
        "milk", "doodh", "dudh", "curd", "dahi", "yogurt", "yoghurt", "raita", "paneer", "chhena",
        "chena", "khoa", "khoya", "mawa", "malai", "cream", "ghee", "butter", "makhan",
        "cheese", "buttermilk", "chaas", "chhach", "chhaas", "lassi", "kheer", "rabri", "rabdi",
        "rasmalai", "rasgulla", "shrikhand", "kulfi", "ice cream", "whey", "casein",
        "milk powder", "condensed milk", "dairy", "mosaru", "majjige", "moru", "thayir",
        "payasam", "basundi", "kadhi", "dahi vada", "dahi bhalla", "lassi", "malai kofta",
    ),
    "egg": (
        # Not bare "bhurji": paneer, soya and tofu bhurji are vegetarian.
        "egg", "anda", "ande", "omelette", "omelet", "egg bhurji", "anda bhurji", "egg curry", "anda curry",
        "mayonnaise", "mayo", "meringue", "muttai", "kodi guddu",
    ),
    "gluten": (
        "wheat", "atta", "maida", "suji", "sooji", "rava", "semolina", "dalia", "daliya",
        "broken wheat", "bulgur", "seitan", "barley", "jau", "rye", "roti", "chapati",
        "chapathi", "phulka", "paratha", "parotta", "puri", "poori", "naan", "kulcha",
        "bhatura", "bread", "pav", "bun", "biscuit", "cake", "pasta", "noodle", "maggi",
        "vermicelli", "semiya", "sevai", "soy sauce", "couscous", "upma", "khakhra",
        "thepla", "samosa", "kachori", "malt", "oats", "oatmeal", "dosa rava", "rava dosa",
        "rava idli", "lapsi",
    ),
    "soy": (
        "soy", "soya", "soybean", "soya bean", "tofu", "soy sauce", "soya chunk",
        "soy chunk", "nutrela", "edamame", "miso", "tempeh", "soy milk", "soya milk",
    ),
    "sesame": (
        "sesame", "til", "gingelly", "tahini", "ellu", "til oil", "sesame oil", "gajak",
        "rewri", "revdi", "til laddoo", "til ladoo", "chikki til",
    ),
    "fish": (
        "fish", "machli", "machhi", "machchi", "meen", "rohu", "catla", "katla", "pomfret",
        "paplet", "surmai", "seer fish", "king fish", "kingfish", "mackerel", "bangda",
        "ayala", "hilsa", "ilish", "sardine", "mathi", "tarli", "tuna", "bombil",
        "bombay duck", "salmon", "cod", "tilapia", "basa", "rawas", "fish sauce", "anchovy",
        "nethili", "karimeen", "pabda", "magur", "singhi", "koi", "fish curry", "fish fry",
    ),
    "shellfish": (
        "prawn", "shrimp", "jhinga", "jhinga", "chingri", "kolambi", "crab", "kekda", "lobster",
        "squid", "calamari", "octopus", "clam", "mussel", "oyster", "scallop", "tisrya",
        "kalva", "nandu", "chemmeen",
    ),
    "poultry": (
        "chicken", "murgh", "murg", "kozhi", "kodi", "turkey", "duck", "quail", "batair",
    ),
    "red_meat": (
        "mutton", "goat", "goat meat", "lamb", "gosht", "keema", "kheema", "kheema pav",
        "beef", "buff", "carabeef", "pork", "ham", "bacon", "sausage", "salami", "pepperoni",
        "lard", "liver", "kaleji", "nihari", "haleem", "rogan josh", "paya", "meat", "meats",
        "bheja", "boti", "non veg", "nonveg", "non vegetarian",
    ),
    "pork": ("pork", "ham", "bacon", "lard", "salami", "pepperoni", "pork sausage", "sorpotel"),
    "alcohol": (
        "alcohol", "wine", "beer", "rum", "brandy", "whisky", "whiskey", "vodka", "gin",
        "toddy", "feni", "rum cake", "liqueur",
    ),
    "onion_garlic": (
        "onion", "pyaz", "pyaaz", "pyaj", "kanda", "vengayam", "ulli", "eerulli", "garlic",
        "lehsun", "lahsun", "lasun", "poondu", "vellulli", "bellulli", "spring onion",
        "shallot", "leek", "chive",
    ),
    "root_vegetable": (
        "potato", "aloo", "alu", "batata", "urulai", "carrot", "gajar", "radish", "mooli",
        "mullangi", "beetroot", "beet", "chukandar", "sweet potato", "shakarkand", "ratalu",
        "yam", "suran", "jimikand", "arbi", "colocasia", "taro", "ginger", "adrak", "inji",
        "fresh turmeric", "kachi haldi", "tapioca", "cassava", "kappa", "turnip", "shalgam",
    ),
    "mushroom": ("mushroom", "khumbi", "dhingri", "button mushroom"),
    "honey": ("honey", "shahad", "madhu"),
    "brinjal": ("brinjal", "baingan", "eggplant", "aubergine", "vankaya", "kathirikai"),
    "caffeine": ("tea", "chai", "coffee", "filter coffee", "kadha chai", "cola", "energy drink"),
    "added_sugar": (
        "sugar", "cheeni", "chini", "shakkar", "jaggery", "gur", "gud", "vellam", "bella",
        "honey", "mishri", "sugar syrup", "chashni", "condensed milk", "gulab jamun",
        "jalebi", "rasgulla", "rasmalai", "laddoo", "ladoo", "laddu", "halwa", "barfi",
        "burfi", "kheer", "payasam", "mithai", "sweet", "sweets", "sheera", "kesari",
        "soft drink", "cola", "packaged juice", "sharbat",
    ),
    "high_sodium": (
        "pickle", "achar", "achaar", "oorugai", "papad", "papadum", "appalam", "namkeen",
        "bhujia", "sev", "mixture", "chips", "instant noodle", "maggi", "soy sauce",
        "salted peanut", "salted nuts", "processed cheese", "ketchup",
    ),
    "cereal_grain": (
        "rice", "chawal", "wheat", "atta", "maida", "suji", "sooji", "rava", "semolina",
        "poha", "oats", "bread", "roti", "chapati", "phulka", "paratha", "puri", "naan",
        "dosa", "idli", "upma", "khichdi", "pulao", "biryani", "pasta", "noodle", "dalia",
        "jowar", "bajra", "ragi", "maize", "makki", "corn", "barley", "millet", "vermicelli",
        "sevai", "semiya",
    ),
    "legume": (
        "dal", "daal", "dhal", "toor", "arhar", "moong", "mung", "masoor", "urad", "chana",
        "chole", "rajma", "lobia", "besan", "gram flour", "sprouts", "soybean", "kulthi",
        "horse gram", "moth", "matki", "peas", "matar", "lentil", "chickpea", "sambar",
        "dhokla", "khandvi", "pakora", "bhajiya",
    ),
    "common_salt": ("salt", "namak", "uppu", "iodised salt", "table salt"),
    # Foods with roughly 400 mg potassium or more per usual serving (IFCT 2017
    # values: toor dal 1395 mg/100 g dry, rajma ~1300, spinach 625, potato
    # ~450, banana ~350). Only excluded when kidney disease is advanced or
    # serum potassium is high; otherwise they are healthy foods.
    "high_potassium": (
        "rajma", "kidney bean", "chole", "chana", "chickpea", "kabuli chana", "soya",
        "soybean", "soy chunk", "nutrela", "palak", "spinach", "aloo", "potato", "banana",
        "coconut water", "dates", "khajoor", "raisins", "kishmish", "dry fruit", "dry fruits",
        "tomato puree", "sweet potato", "shakarkand", "arbi", "yam", "suran",
    ),
}

#: Allergy words people type that name a class rather than a food.
CLASS_ALIASES: dict[str, str] = {
    "peanut": "peanut", "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "moongphali": "peanut",
    "nut": "tree_nut", "nuts": "tree_nut", "tree nut": "tree_nut", "tree nuts": "tree_nut",
    "dry fruits": "tree_nut", "almond": "tree_nut", "cashew": "tree_nut",
    "dairy": "dairy", "milk": "dairy", "lactose": "dairy", "lactose intolerance": "dairy",
    "lactose intolerant": "dairy", "milk products": "dairy",
    "egg": "egg", "eggs": "egg",
    "gluten": "gluten", "wheat": "gluten", "celiac": "gluten", "coeliac": "gluten",
    "soy": "soy", "soya": "soy",
    "sesame": "sesame", "til": "sesame",
    "fish": "fish", "seafood": "fish",
    "shellfish": "shellfish", "prawn": "shellfish", "prawns": "shellfish", "shrimp": "shellfish",
    "crab": "shellfish", "crustacean": "shellfish",
    "meat": "red_meat", "red meat": "red_meat", "chicken": "poultry", "poultry": "poultry",
    "pork": "pork", "beef": "red_meat", "mutton": "red_meat",
    "alcohol": "alcohol",
    "onion": "onion_garlic", "garlic": "onion_garlic", "onion garlic": "onion_garlic",
    "mushroom": "mushroom", "mushrooms": "mushroom",
    "honey": "honey", "caffeine": "caffeine",
    "brinjal": "brinjal", "baingan": "brinjal", "eggplant": "brinjal",
}

#: "seafood" covers both.
_SEAFOOD = ("fish", "shellfish")

#: Phrases that contain an excluded token but are fine. Consumed before
#: exclusions are matched.
ALLOWED_PHRASES: tuple[str, ...] = (
    "sendha namak", "rock salt", "eggless", "egg free", "egg-free", "peanut free",
    "nut free", "dairy free", "gluten free", "soy free", "sugar free", "no sugar",
    "without sugar", "without onion", "without garlic", "no onion", "no garlic",
    "coconut milk", "almond milk", "soy milk", "oat milk", "peanut milk", "cashew milk",
    "coconut cream", "cocoa butter", "nutmeg", "butternut", "coconut",
    # Vrat dishes named after the grain dish they replace. Sabudana, kuttu
    # (buckwheat), singhara, rajgira and samak (barnyard millet) are the
    # permitted fasting staples, and none of them is wheat.
    "sabudana khichdi", "sabudana khichri", "samak rice", "samak ke chawal", "sama rice",
    "sama ke chawal", "vrat ke chawal", "vrat rice", "kuttu roti", "kuttu ki roti",
    "kuttu puri", "kuttu ki puri", "kuttu paratha", "singhara roti", "singhare ki roti",
    "rajgira roti", "rajgira paratha", "rajgira puri", "sabudana vada",
)
# "almond milk" is dairy-free but not nut-free, so the allow list must never
# hide a nut from a nut-allergic user: plant milks are re-checked below.
_PLANT_MILKS = {"almond milk": "tree_nut", "cashew milk": "tree_nut",
                "peanut milk": "peanut", "soy milk": "soy", "oat milk": "gluten"}


# ── Diet types and fasts ────────────────────────────────────────────────────

DIET_CLASSES: dict[str, tuple[str, ...]] = {
    "vegetarian": ("poultry", "red_meat", "fish", "shellfish", "egg"),
    "eggetarian": ("poultry", "red_meat", "fish", "shellfish"),
    "vegan": ("poultry", "red_meat", "fish", "shellfish", "egg", "dairy", "honey"),
    "non_vegetarian": (),
    "pescatarian": ("poultry", "red_meat"),
    # Halal: pork and alcohol never; whether other meat is halal-slaughtered is
    # not something a meal plan can verify, and the plan says so.
    "halal": ("pork", "alcohol"),
    # Jain: no meat, fish or egg; no onion, garlic or root vegetables; no honey,
    # mushrooms or alcohol. Brinjal is avoided by many Jain families.
    "jain": ("poultry", "red_meat", "fish", "shellfish", "egg", "onion_garlic",
             "root_vegetable", "honey", "mushroom", "alcohol", "brinjal"),
    # Sattvic: vegetarian, no onion or garlic, no mushrooms, alcohol or caffeine.
    "sattvic": ("poultry", "red_meat", "fish", "shellfish", "egg", "onion_garlic",
                "mushroom", "alcohol", "caffeine"),
}

#: Diet used for nutrient bioavailability (iron, zinc, B12) and protein floors.
NUTRITION_DIET: dict[str, str] = {
    "jain": "vegetarian", "sattvic": "vegetarian", "pescatarian": "non_vegetarian",
    "halal": "non_vegetarian",
}

FASTING_CLASSES: dict[str, tuple[str, ...]] = {
    # Navratri vrat: no cereals, pulses, onion, garlic or common salt; fruit,
    # milk, nuts, potato, sabudana, kuttu, singhara, rajgira and samak rice,
    # with sendha namak.
    "navratri": ("cereal_grain", "legume", "onion_garlic", "common_salt", "poultry",
                 "red_meat", "fish", "shellfish", "egg", "alcohol"),
    # Ekadashi: no grains or pulses (rice above all).
    "ekadashi": ("cereal_grain", "legume", "poultry", "red_meat", "fish", "shellfish",
                 "egg", "alcohol"),
    # Weekly vrat (Monday, Tuesday, Thursday...): practice varies; the common
    # form follows the Navratri pattern.
    "weekly_vrat": ("cereal_grain", "legume", "onion_garlic", "common_salt"),
    # Ramadan changes meal timing (sehri before dawn, iftar after sunset),
    # not food groups; pork and alcohol are excluded as for halal.
    "ramadan": ("pork", "alcohol"),
}
#: Foods suggested in place of the excluded ones during a vrat.
VRAT_STAPLES = ("sabudana", "kuttu", "singhara atta", "rajgira", "samak rice", "potato",
                "sweet potato", "arbi", "makhana", "peanut", "curd", "milk", "paneer",
                "seasonal fruit", "sendha namak")

#: Conditions that exclude foods outright from a generated plan.
CONDITION_CLASSES: dict[str, tuple[str, ...]] = {
    "glycaemic": ("added_sugar",),
    "hypertension": ("high_sodium",),
    "celiac": ("gluten",),
}

_LABELS = {
    "peanut": "peanut", "tree_nut": "tree nuts", "dairy": "dairy", "egg": "egg",
    "gluten": "gluten (wheat, barley, rye)", "soy": "soy", "sesame": "sesame",
    "fish": "fish", "shellfish": "shellfish", "poultry": "poultry", "red_meat": "meat",
    "pork": "pork", "alcohol": "alcohol", "onion_garlic": "onion and garlic",
    "root_vegetable": "root vegetables", "mushroom": "mushrooms", "honey": "honey",
    "brinjal": "brinjal", "caffeine": "caffeine", "added_sugar": "added sugar and sweets",
    "high_sodium": "salty processed foods (pickle, papad, namkeen)",
    "cereal_grain": "cereals and grains (fasting)", "legume": "pulses (fasting)",
    "common_salt": "common salt (use sendha namak)",
    "high_potassium": "high-potassium foods (kidney disease)",
}


# ── Matching ────────────────────────────────────────────────────────────────

def normalise(text: str) -> str:
    lowered = (text or "").lower().replace("’", "'")
    return re.sub(r"\s+", " ", re.sub(r"[^\wऀ-ॿ]+", " ", lowered)).strip()


def _lemma(token: str) -> str:
    """Crude English plural folding: eggs->egg, tomatoes->tomato, berries->berry."""
    if len(token) <= 3:
        return token
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith(("oes", "shes", "ches", "xes")):
        return token[:-2]
    if token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def _tokens(text: str) -> list[str]:
    return [_lemma(t) for t in normalise(text).split()]


def _phrase_tokens(phrase: str) -> tuple[str, ...]:
    return tuple(_lemma(t) for t in normalise(phrase).split())


def _find(seq: list[str], phrase: tuple[str, ...], taken: list[bool]) -> int | None:
    n = len(phrase)
    for i in range(len(seq) - n + 1):
        if tuple(seq[i:i + n]) == phrase and not any(taken[i:i + n]):
            return i
    return None


@lru_cache(maxsize=1)
def _allowed_tokens() -> tuple[tuple[str, ...], ...]:
    return tuple(_phrase_tokens(phrase) for phrase in ALLOWED_PHRASES)


@dataclass(frozen=True)
class Violation:
    term: str          # the phrase found in the dish
    reason: str        # human-readable class or user term
    source: str        # "allergy" | "dislike" | "diet" | "fasting" | "condition"

    def __str__(self) -> str:
        return self.term


@dataclass
class ExclusionSet:
    """Everything one user must not be served, with why."""

    #: (phrase tokens, original phrase, reason, source), longest phrase first.
    rules: list[tuple[tuple[str, ...], str, str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add_class(self, cls: str, source: str) -> None:
        for phrase in CLASSES.get(cls, ()):
            self.rules.append((_phrase_tokens(phrase), phrase, _LABELS.get(cls, cls), source))
        self._sort()

    def add_term(self, term: str, source: str) -> None:
        cleaned = normalise(term)
        if not cleaned:
            return
        cls = CLASS_ALIASES.get(cleaned)
        if cleaned == "seafood":
            for c in _SEAFOOD:
                self.add_class(c, source)
            return
        if cls:
            self.add_class(cls, source)
            if source == "allergy" and cls == "tree_nut" and cleaned in ("nut", "nuts"):
                # "Nut allergy" usually includes peanut; be safe.
                self.add_class("peanut", source)
        self.rules.append((_phrase_tokens(cleaned), cleaned, cleaned, source))
        self._sort()

    def _sort(self) -> None:
        self.rules.sort(key=lambda rule: len(rule[0]), reverse=True)
        # Index by first token: a dish is checked against the few rules that
        # could start at each of its words, not against every rule.
        self._by_first: dict[str, list] = {}
        for rule in self.rules:
            if rule[0]:
                self._by_first.setdefault(rule[0][0], []).append(rule)

    @property
    def terms(self) -> list[str]:
        return sorted({rule[1] for rule in self.rules})

    def __iter__(self):
        return iter(self.terms)

    def __bool__(self) -> bool:
        return bool(self.rules)

    def first_violation(self, name: str, ingredients: Iterable[str] = ()) -> Violation | None:
        for text in [name or "", *(ingredients or [])]:
            found = self._check(str(text))
            if found:
                return found
        return None

    def _check(self, text: str) -> Violation | None:
        seq = _tokens(text)
        if not seq:
            return None
        taken = [False] * len(seq)
        lowered = normalise(text)
        # Plant milks are allowed for dairy but still checked for their own allergen.
        for milk, cls in _PLANT_MILKS.items():
            if milk in lowered:
                for tokens, phrase, reason, source in self.rules:
                    if reason == _LABELS.get(cls):
                        return Violation(milk, reason, source)
        for tokens in _allowed_tokens():
            while (i := _find(seq, tokens, taken)) is not None:
                for j in range(i, i + len(tokens)):
                    taken[j] = True
        by_first = getattr(self, "_by_first", None)
        if by_first is None:
            self._sort()
            by_first = self._by_first
        # Longest match first at each position, as the full scan did.
        for i, token in enumerate(seq):
            if taken[i]:
                continue
            for tokens, phrase, reason, source in by_first.get(token, ()):
                n = len(tokens)
                if tuple(seq[i:i + n]) == tokens and not any(taken[i:i + n]):
                    return Violation(phrase, reason, source)
        return None


def build_exclusions(
    *,
    allergies: Iterable[str] = (),
    dislikes: Iterable[str] = (),
    diet: str = "vegetarian",
    fasting: str | None = None,
    conditions=None,
) -> ExclusionSet:
    """The full exclusion set for one person (conditions: a ConditionProfile)."""
    from backend.services.conditions import CELIAC, GLUTEN_SENSITIVITY, GLYCAEMIC, HYPERTENSION

    result = ExclusionSet()
    for item in allergies or []:
        result.add_term(str(item), "allergy")
    for item in dislikes or []:
        result.add_term(str(item), "dislike")
    for cls in DIET_CLASSES.get(diet, ()):
        result.add_class(cls, "diet")
    if diet == "halal":
        result.notes.append("Meat is not verified as halal-slaughtered; buy from a halal source.")
    if fasting and fasting != "none":
        for cls in FASTING_CLASSES.get(fasting, ()):
            result.add_class(cls, "fasting")
    if conditions is not None:
        if conditions.has_any(GLYCAEMIC):
            result.add_class("added_sugar", "condition")
        if conditions.has(HYPERTENSION):
            result.add_class("high_sodium", "condition")
        if conditions.has(CELIAC, GLUTEN_SENSITIVITY):
            result.add_class("gluten", "condition")
        if conditions.advanced_ckd:
            result.add_class("high_potassium", "condition")
            result.notes.append(
                "High-potassium foods are left out for advanced kidney disease. Leaching "
                "(soaking cut vegetables, boiling in extra water and draining) lowers "
                "potassium; ask your renal dietitian what suits you."
            )
    result.notes.append(
        "Always check packaged-food labels: undeclared ingredients and cross-contamination "
        "are outside what a meal plan can see."
    )
    return result


def nutrition_diet(diet: str) -> str:
    """Map a diet to the four classes the nutrient models understand."""
    return NUTRITION_DIET.get(diet, diet)
