"""Commodity price and affordability helpers for meal planning.

The seed catalog uses approximate Indian urban retail prices in INR. Keep this
module as the single place to refresh prices from a market feed or database.
"""
from __future__ import annotations

import json
from functools import lru_cache
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from typing import Iterable


@dataclass(frozen=True)
class FoodPrice:
    name: str
    aliases: tuple[str, ...]
    category: str
    price_per_kg: float
    calories_per_100g: float
    protein_per_100g: float
    fiber_per_100g: float
    tier: str = "medium"
    default_serving_g: float = 100
    regional_multiplier: dict[str, float] | None = None

    @property
    def nutrient_density(self) -> float:
        return self.protein_per_100g * 4 + self.fiber_per_100g * 2 + self.calories_per_100g / 100

    @property
    def affordability_score(self) -> float:
        price_per_100g = self.price_per_kg / 10
        return round(self.nutrient_density / price_per_100g, 3) if price_per_100g else 0


FOOD_PRICE_CATALOG: tuple[FoodPrice, ...] = (
    FoodPrice("rice", ("rice", "chawal"), "Grains", 55, 345, 7, 1, "low", 75, {"south": 0.95, "bengal": 0.95, "east": 0.95}),
    FoodPrice("atta", ("atta", "wheat", "roti", "chapati", "phulka"), "Grains", 45, 340, 12, 11, "low", 60, {"north": 0.95, "punjabi": 0.95}),
    FoodPrice("poha", ("poha", "flattened rice"), "Grains", 70, 350, 7, 2, "low", 60),
    FoodPrice("oats", ("oats",), "Grains", 160, 389, 17, 10, "medium", 50),
    FoodPrice("ragi", ("ragi", "finger millet"), "Grains", 70, 328, 7.2, 11.2, "low", 60),
    FoodPrice("moong dal", ("moong dal", "green gram"), "Protein", 125, 334, 24, 16.3, "low", 60),
    FoodPrice("masoor dal", ("masoor", "red lentil"), "Protein", 110, 343, 25.1, 10.8, "low", 60),
    FoodPrice("chana dal", ("chana dal", "bengal gram"), "Protein", 95, 360, 20.8, 11.0, "low", 60),
    FoodPrice("toor dal", ("toor", "arhar"), "Protein", 165, 335, 22, 15, "medium", 60),
    FoodPrice("rajma", ("rajma", "kidney bean"), "Protein", 140, 333, 22.9, 24.9, "medium", 60),
    FoodPrice("chickpea", ("chickpea", "chana", "chole"), "Protein", 110, 364, 19, 17, "low", 60),
    FoodPrice("soy chunks", ("soy chunk", "soya chunk", "soybean", "soya"), "Protein", 150, 345, 52, 13, "low", 40),
    FoodPrice("egg", ("egg", "anda"), "Protein", 120, 155, 13, 0, "low", 100),
    FoodPrice("curd", ("curd", "yogurt", "dahi"), "Dairy", 80, 61, 3.5, 0, "low", 150),
    FoodPrice("milk", ("milk", "doodh"), "Dairy", 70, 61, 3.2, 0.0, "low", 200),
    FoodPrice("paneer", ("paneer",), "Protein", 420, 265, 18, 0, "high", 75),
    FoodPrice("tofu", ("tofu",), "Protein", 260, 76, 8, 1, "medium", 100),
    FoodPrice("chicken", ("chicken",), "Protein", 260, 239, 27, 0, "high", 120),
    FoodPrice("fish", ("fish", "rohu", "pomfret"), "Protein", 300, 180, 22, 0, "high", 120, {"bengal": 0.9, "coastal": 0.9, "kerala": 0.9}),
    FoodPrice("peanut", ("peanut", "groundnut"), "Nuts & Seeds", 160, 567, 26, 9, "low", 25),
    FoodPrice("almond", ("almond", "badam"), "Nuts & Seeds", 900, 579, 21, 13, "high", 20),
    FoodPrice("vegetables", ("vegetable", "sabzi", "spinach", "palak", "tomato", "onion", "carrot", "cabbage", "cauliflower"), "Vegetables", 50, 35, 2, 3, "low", 150),
    FoodPrice("seasonal fruit", ("banana", "papaya", "guava", "orange", "fruit"), "Fruits", 70, 62, 0.8, 2.2, "low", 120),
    FoodPrice("apple", ("apple",), "Fruits", 180, 52, 0.3, 2, "high", 120),
    FoodPrice("oil", ("oil",), "Fats & Oils", 160, 884, 0, 0, "low", 10),
    FoodPrice("ghee", ("ghee", "butter"), "Fats & Oils", 650, 900, 0, 0, "high", 10),

    # ---- Added so the price catalogue covers the ingredients the meal
    # planner actually uses. It held 28 foods against the composition
    # table's 79, so 21 of the 46 items in a typical week's grocery list
    # had no price at all -- and, less visibly, no budget substitute
    # either, because find_budget_substitute returns the ingredient
    # unchanged for anything it cannot look up. Energy, protein and fibre
    # are taken from services/food_composition.py so the two tables cannot
    # disagree about the same food. Prices are typical Indian retail per kg
    # and are estimates, as the grocery list says.
    FoodPrice("maida", ("maida", "refined flour", "white bread"), "Grains", 45, 348, 11, 2.7, "low", 60),
    FoodPrice("multigrain bread", ("multigrain bread", "brown bread", "toast", "bread"), "Grains", 120, 265, 9, 6, "medium", 60),
    FoodPrice("bajra", ("bajra", "pearl millet"), "Grains", 50, 348, 10.9, 11.5, "low", 60),
    FoodPrice("jowar", ("jowar", "sorghum"), "Grains", 55, 334, 10, 10.2, "low", 60),
    FoodPrice("millet", ("millet", "foxtail millet", "little millet", "samai"), "Grains", 70, 341, 9, 9, "low", 60),
    FoodPrice("semiya", ("semiya", "vermicelli", "sevai"), "Grains", 90, 350, 10, 2.5, "low", 60),
    FoodPrice("rava", ("rava", "sooji", "semolina", "suji"), "Grains", 55, 348, 10.4, 3.9, "low", 60),
    FoodPrice("corn", ("corn", "makai", "sweet corn", "bhutta"), "Grains", 60, 125, 4.7, 2.7, "low", 100),
    FoodPrice("urad dal", ("urad dal", "urad", "black gram"), "Protein", 140, 341, 24, 14, "low", 60),
    FoodPrice("besan", ("besan", "gram flour", "chilla", "cheela"), "Protein", 110, 372, 22.4, 10.8, "low", 60),
    FoodPrice("sprouts", ("sprouts", "sprouted moong", "sprout", "moong sprouts"), "Protein", 120, 120, 9, 7, "low", 80),
    FoodPrice("peas", ("peas", "matar", "green peas"), "Vegetables", 60, 81, 5.4, 5.1, "low", 80),
    FoodPrice("buttermilk", ("buttermilk", "chaas", "lassi"), "Dairy", 60, 40, 2, 0, "low", 200),
    FoodPrice("cheese", ("cheese", "processed cheese"), "Dairy", 500, 348, 24, 0, "high", 30),
    FoodPrice("mutton", ("mutton", "lamb", "goat meat"), "Protein", 750, 258, 25.6, 0, "high", 100),
    FoodPrice("prawn", ("prawn", "shrimp", "jhinga"), "Protein", 500, 99, 20.9, 0, "high", 100),
    FoodPrice("potato", ("potato", "aloo", "batata"), "Vegetables", 30, 77, 2, 2.2, "low", 100),
    FoodPrice("methi", ("methi", "fenugreek leaves"), "Vegetables", 60, 49, 4.4, 1.1, "low", 80),
    FoodPrice("cucumber", ("cucumber", "kheera", "kachumber"), "Vegetables", 40, 15, 0.7, 0.5, "low", 100),
    FoodPrice("lauki", ("lauki", "bottle gourd", "doodhi"), "Vegetables", 30, 14, 0.6, 0.5, "low", 120),
    FoodPrice("tinda", ("tinda", "round gourd", "tinde"), "Vegetables", 50, 18, 1, 1, "low", 100),
    FoodPrice("bhindi", ("bhindi", "okra", "lady finger"), "Vegetables", 60, 33, 1.9, 3.2, "low", 100),
    FoodPrice("karela", ("karela", "bitter gourd"), "Vegetables", 60, 17, 1, 2.8, "low", 80),
    FoodPrice("beans", ("beans", "french beans", "green beans"), "Vegetables", 70, 31, 1.8, 2.7, "low", 80),
    FoodPrice("brinjal", ("brinjal", "baingan", "eggplant", "aubergine"), "Vegetables", 40, 25, 1, 3, "low", 100),
    FoodPrice("pumpkin", ("pumpkin", "kaddu"), "Vegetables", 30, 26, 1, 0.5, "low", 100),
    FoodPrice("salad", ("salad", "green salad", "kachumber salad"), "Vegetables", 60, 25, 1.3, 1.8, "low", 80),
    FoodPrice("nuts", ("nuts", "mixed nuts", "dry fruits", "cashew", "kaju", "walnut"), "Nuts & Seeds", 900, 570, 18, 7, "high", 25),
    FoodPrice("makhana", ("makhana", "fox nut", "lotus seed"), "Nuts & Seeds", 900, 347, 9.7, 14.5, "high", 20),
    FoodPrice("coconut", ("coconut", "nariyal", "fresh coconut"), "Nuts & Seeds", 80, 354, 3.3, 9, "low", 50),
    FoodPrice("sesame", ("sesame", "til"), "Nuts & Seeds", 200, 573, 17.7, 11.8, "medium", 15),
    FoodPrice("jaggery", ("jaggery", "gur", "sugar", "cheeni", "honey"), "Grains", 60, 383, 0.4, 0, "low", 15),
    FoodPrice("spices", ("spices", "spice", "masala", "chaat masala", "garam masala", "turmeric", "haldi", "chilli", "pepper"), "Spices", 400, 300, 11, 25, "medium", 5),
    FoodPrice("cumin", ("cumin", "jeera", "cumin seeds", "mustard seeds", "rai"), "Spices", 500, 375, 17.8, 10.5, "medium", 5),
    FoodPrice("ginger", ("ginger", "adrak"), "Spices", 120, 80, 1.8, 2, "low", 10),
    FoodPrice("garlic", ("garlic", "lehsun"), "Spices", 200, 149, 6.4, 2.1, "low", 10),
    FoodPrice("coriander", ("coriander", "dhania", "cilantro", "curry leaves", "mint", "pudina"), "Spices", 80, 23, 2.1, 2.8, "low", 15),
    FoodPrice("lemon", ("lemon", "nimbu", "lime", "tamarind", "imli"), "Spices", 100, 29, 1.1, 2.8, "low", 15),
    FoodPrice("chutney", ("chutney", "sauce", "pickle", "achar"), "Spices", 200, 120, 3, 4, "medium", 25),
    FoodPrice("water", ("water", "pani"), "Beverages", 0, 0, 0, 0, "low", 250),

    # ---- Foods added with the IFCT 2017 composition rows (Oct 2026). Typical
    # Indian retail prices per kg; estimates, as the grocery list says. Their
    # energy, protein and fibre are filled in from food_composition below.
    FoodPrice("barley", ("barley", "jau"), "Grains", 70, 0, 0, 0, "low", 60),
    FoodPrice("maize flour", ("maize flour", "makki", "makki atta"), "Grains", 50, 0, 0, 0, "low", 60),
    FoodPrice("amaranth seed", ("rajgira", "amaranth seed", "ramdana"), "Grains", 180, 0, 0, 0, "medium", 50),
    FoodPrice("sabudana", ("sabudana", "sago", "tapioca pearls"), "Grains", 90, 0, 0, 0, "low", 50),
    FoodPrice("kuttu", ("kuttu", "buckwheat"), "Grains", 160, 0, 0, 0, "medium", 50),
    FoodPrice("whole moong", ("whole moong", "sabut moong", "mung bean"), "Protein", 120, 0, 0, 0, "low", 60),
    FoodPrice("horse gram", ("horse gram", "kulthi", "kollu"), "Protein", 110, 0, 0, 0, "low", 60),
    FoodPrice("cowpea", ("cowpea", "lobia", "chawli"), "Protein", 110, 0, 0, 0, "low", 60),
    FoodPrice("moth bean", ("moth bean", "matki"), "Protein", 120, 0, 0, 0, "low", 60),
    FoodPrice("khoa", ("khoa", "khoya", "mawa"), "Dairy", 400, 0, 0, 0, "high", 30),
    FoodPrice("catla", ("catla", "katla"), "Protein", 220, 0, 0, 0, "medium", 120, {"bengal": 0.9, "east": 0.9}),
    FoodPrice("mackerel", ("mackerel", "bangda", "surmai", "seer fish"), "Protein", 240, 0, 0, 0, "medium", 120, {"coastal": 0.85, "kerala": 0.85}),
    FoodPrice("hilsa", ("hilsa", "ilish"), "Protein", 900, 0, 0, 0, "high", 100, {"bengal": 0.9}),
    FoodPrice("sardine", ("sardine", "mathi"), "Protein", 160, 0, 0, 0, "low", 120, {"kerala": 0.8, "coastal": 0.85}),
    FoodPrice("tuna", ("tuna",), "Protein", 350, 0, 0, 0, "high", 100),
    FoodPrice("crab", ("crab", "kekda"), "Protein", 450, 0, 0, 0, "high", 120),
    FoodPrice("pork", ("pork",), "Protein", 350, 0, 0, 0, "high", 120, {"northeast": 0.85}),
    FoodPrice("beef", ("beef", "buff", "carabeef"), "Protein", 300, 0, 0, 0, "medium", 120, {"kerala": 0.9, "northeast": 0.9}),
    FoodPrice("amaranth leaves", ("amaranth leaves", "chaulai", "cholai"), "Vegetables", 40, 0, 0, 0, "low", 100),
    FoodPrice("mustard greens", ("sarson", "mustard greens", "mustard leaves"), "Vegetables", 40, 0, 0, 0, "low", 100, {"north": 0.9, "punjabi": 0.9}),
    FoodPrice("drumstick leaves", ("drumstick leaves", "moringa leaves"), "Vegetables", 80, 0, 0, 0, "low", 50, {"south": 0.8}),
    FoodPrice("beetroot", ("beetroot", "chukandar"), "Vegetables", 40, 0, 0, 0, "low", 100),
    FoodPrice("radish", ("radish", "mooli"), "Vegetables", 30, 0, 0, 0, "low", 100),
    FoodPrice("ridge gourd", ("ridge gourd", "turai", "tori"), "Vegetables", 50, 0, 0, 0, "low", 100),
    FoodPrice("snake gourd", ("snake gourd", "padwal", "chichinda"), "Vegetables", 50, 0, 0, 0, "low", 100),
    FoodPrice("capsicum", ("capsicum", "shimla mirch", "bell pepper"), "Vegetables", 80, 0, 0, 0, "low", 80),
    FoodPrice("drumstick", ("drumstick", "sahjan", "moringa pods"), "Vegetables", 80, 0, 0, 0, "low", 80, {"south": 0.85}),
    FoodPrice("arbi", ("arbi", "colocasia", "taro"), "Vegetables", 60, 0, 0, 0, "low", 100),
    FoodPrice("yam", ("yam", "suran", "jimikand"), "Vegetables", 50, 0, 0, 0, "low", 100),
    FoodPrice("mushroom", ("mushroom", "khumbi"), "Vegetables", 250, 0, 0, 0, "medium", 100),
    FoodPrice("mango", ("mango", "aam"), "Fruits", 120, 0, 0, 0, "medium", 150),
    FoodPrice("pomegranate", ("pomegranate", "anar"), "Fruits", 180, 0, 0, 0, "medium", 150),
    FoodPrice("grapes", ("grapes", "angoor"), "Fruits", 100, 0, 0, 0, "medium", 100),
    FoodPrice("watermelon", ("watermelon", "tarbooz"), "Fruits", 25, 0, 0, 0, "low", 200),
    FoodPrice("pineapple", ("pineapple", "ananas"), "Fruits", 70, 0, 0, 0, "low", 150),
    FoodPrice("sapota", ("sapota", "chikoo", "chiku"), "Fruits", 80, 0, 0, 0, "low", 100),
    FoodPrice("amla", ("amla", "gooseberry"), "Fruits", 80, 0, 0, 0, "low", 50),
    FoodPrice("dates", ("dates", "khajoor"), "Fruits", 300, 0, 0, 0, "medium", 30),
    FoodPrice("raisins", ("raisins", "kishmish"), "Fruits", 350, 0, 0, 0, "medium", 20),
    FoodPrice("flaxseed", ("flaxseed", "flax seeds", "alsi", "linseed"), "Nuts & Seeds", 200, 0, 0, 0, "low", 10),
    FoodPrice("garden cress seeds", ("garden cress seeds", "halim", "aliv"), "Nuts & Seeds", 300, 0, 0, 0, "low", 10),
    FoodPrice("chia", ("chia",), "Nuts & Seeds", 600, 0, 0, 0, "high", 10),
    FoodPrice("fenugreek seeds", ("fenugreek seeds", "methi seeds", "methi dana"), "Spices", 160, 0, 0, 0, "low", 5),
    FoodPrice("salt", ("salt", "namak"), "Spices", 25, 0, 0, 0, "low", 5),
)


def _nutrition_from_composition(catalog: tuple[FoodPrice, ...]) -> tuple[FoodPrice, ...]:
    """
    Take energy, protein and fibre from services/food_composition.py, the one
    sourced table, so the price list can never disagree with it about a food.
    The price list used to carry its own copies, and they drifted (chicken
    stayed at a cooked 239 kcal after composition moved to IFCT raw values).
    """
    from dataclasses import replace

    from backend.services.food_composition import FOOD_COMPOSITION

    by_name = {food.name: food for food in FOOD_COMPOSITION}
    updated = []
    for item in catalog:
        food = by_name.get(item.name)
        if food is not None:
            item = replace(
                item,
                calories_per_100g=food.kcal,
                protein_per_100g=food.protein_g,
                fiber_per_100g=food.fiber_g,
            )
        updated.append(item)
    return tuple(updated)


FOOD_PRICE_CATALOG = _nutrition_from_composition(FOOD_PRICE_CATALOG)

PRICE_OVERRIDE_PATH = Path("data/food_prices.json")
GOV_PRICE_CACHE_PATH = Path("data/gov_food_prices_cache.json")
GOV_PRICE_CACHE_TTL_SECONDS = 24 * 60 * 60

BUDGET_LIMITS_INR = {
    "low": 200.0,
    "medium": 400.0,
    "high": 700.0,
}

BUDGET_TIERS = {
    "low": {"low"},
    "medium": {"low", "medium"},
    "high": {"low", "medium", "high"},
}


def budget_limit(budget: str) -> float:
    return BUDGET_LIMITS_INR.get(budget, BUDGET_LIMITS_INR["medium"])


def find_food(ingredient: str) -> FoodPrice | None:
    return _find_food_in_catalog(ingredient, _active_catalog())


def _find_food_in_catalog(ingredient: str, catalog: tuple[FoodPrice, ...]) -> FoodPrice | None:
    text = ingredient.lower()
    for food in catalog:
        if any(re.search(rf"\b{re.escape(alias)}s?\b", text) for alias in food.aliases):
            return food
    return None


def _load_price_overrides() -> tuple[FoodPrice, ...]:
    if not PRICE_OVERRIDE_PATH.exists():
        return ()
    try:
        rows = json.loads(PRICE_OVERRIDE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    foods = []
    for row in rows if isinstance(rows, list) else []:
        try:
            foods.append(
                FoodPrice(
                    name=str(row["name"]),
                    aliases=tuple(str(alias) for alias in row.get("aliases", [row["name"]])),
                    category=str(row["category"]),
                    price_per_kg=float(row["price_per_kg"]),
                    calories_per_100g=float(row.get("calories_per_100g", 0)),
                    protein_per_100g=float(row.get("protein_per_100g", 0)),
                    fiber_per_100g=float(row.get("fiber_per_100g", 0)),
                    tier=str(row.get("tier", "medium")),
                    default_serving_g=float(row.get("default_serving_g", 100)),
                    regional_multiplier=row.get("regional_multiplier"),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(foods)


def _build_data_gov_url() -> str | None:
    explicit_url = os.getenv("GOV_FOOD_PRICE_API_URL")
    if explicit_url:
        return explicit_url

    resource_id = os.getenv("DATA_GOV_FOOD_PRICE_RESOURCE_ID")
    api_key = os.getenv("DATA_GOV_API_KEY")
    if not resource_id or not api_key:
        return None

    params = urlencode({
        "api-key": api_key,
        "format": "json",
        "limit": os.getenv("DATA_GOV_FOOD_PRICE_LIMIT", "5000"),
    })
    return f"https://api.data.gov.in/resource/{resource_id}?{params}"


def _price_per_kg_from_record(record: dict) -> float | None:
    price_fields = (
        "modal_price",
        "Modal Price",
        "modal_price_rs_quintal",
        "price",
        "Price",
        "retail_price",
        "Retail Price",
    )
    raw_price = next((record.get(field) for field in price_fields if record.get(field)), None)
    if raw_price is None:
        return None
    try:
        price = float(str(raw_price).replace(",", "").strip())
    except ValueError:
        return None

    unit_text = " ".join(
        str(record.get(field, ""))
        for field in ("unit", "Unit", "price_unit", "Price Unit", "commodity_unit")
    ).lower()
    if "quintal" in unit_text or price > 1000:
        return round(price / 100, 2)
    if "100g" in unit_text or "100 g" in unit_text:
        return round(price * 10, 2)
    return round(price, 2)


def _record_name(record: dict) -> str | None:
    name_fields = ("commodity", "Commodity", "item", "Item", "food", "Food", "name", "Name")
    return next((str(record[field]).strip().lower() for field in name_fields if record.get(field)), None)


def refresh_government_prices(force: bool = False) -> int:
    """Fetch configured government commodity prices and cache normalized INR/kg rows.

    Configure either GOV_FOOD_PRICE_API_URL or DATA_GOV_FOOD_PRICE_RESOURCE_ID plus
    DATA_GOV_API_KEY. The parser accepts common data.gov.in/Agmarknet-style field
    names and stores only normalized prices used by the meal optimizer.
    """
    if (
        not force
        and GOV_PRICE_CACHE_PATH.exists()
        and time.time() - GOV_PRICE_CACHE_PATH.stat().st_mtime < GOV_PRICE_CACHE_TTL_SECONDS
    ):
        return 0

    url = _build_data_gov_url()
    if not url:
        return 0

    try:
        with urlopen(url, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return 0

    records = payload.get("records", payload if isinstance(payload, list) else [])
    normalized = []
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        name = _record_name(record)
        price_per_kg = _price_per_kg_from_record(record)
        if not name or not price_per_kg:
            continue
        normalized.append({
            "name": name,
            "aliases": [name],
            "price_per_kg": price_per_kg,
            "source": "government",
            "market": record.get("market") or record.get("Market"),
            "district": record.get("district") or record.get("District"),
            "state": record.get("state") or record.get("State"),
            "fetched_at": int(time.time()),
        })

    if not normalized:
        return 0

    GOV_PRICE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    GOV_PRICE_CACHE_PATH.write_text(json.dumps(normalized, indent=2), encoding="utf-8")
    return len(normalized)


def _load_government_price_overrides() -> tuple[FoodPrice, ...]:
    if not GOV_PRICE_CACHE_PATH.exists():
        refresh_government_prices()
    if not GOV_PRICE_CACHE_PATH.exists():
        return ()
    try:
        rows = json.loads(GOV_PRICE_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()

    foods = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        base = _find_food_in_catalog(str(row.get("name", "")), FOOD_PRICE_CATALOG)
        try:
            foods.append(
                FoodPrice(
                    name=str(row["name"]).lower(),
                    aliases=tuple(str(alias).lower() for alias in row.get("aliases", [row["name"]])),
                    category=base.category if base else "General",
                    price_per_kg=float(row["price_per_kg"]),
                    calories_per_100g=base.calories_per_100g if base else 0,
                    protein_per_100g=base.protein_per_100g if base else 0,
                    fiber_per_100g=base.fiber_per_100g if base else 0,
                    tier=base.tier if base else "medium",
                    default_serving_g=base.default_serving_g if base else 100,
                    regional_multiplier=base.regional_multiplier if base else None,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(foods)


def _active_catalog() -> tuple[FoodPrice, ...]:
    gov_overrides = _load_government_price_overrides()
    overrides = _load_price_overrides() + gov_overrides
    if not overrides:
        return FOOD_PRICE_CATALOG
    override_names = {food.name for food in overrides}
    base = tuple(food for food in FOOD_PRICE_CATALOG if food.name not in override_names)
    return overrides + base


@lru_cache(maxsize=16)
def _diet_rules(dietary_preference: str):
    from backend.services.food_ontology import build_exclusions

    return build_exclusions(diet=dietary_preference)


def _is_diet_compatible(food: FoodPrice, dietary_preference: str, exclusions=None) -> bool:
    """
    Whether `food` may substitute for something in this user's plan.

    This used to know four foods and two diets, so a vegan could be switched
    from curd to buttermilk and a peanut-allergic user from almond to peanut.
    It now asks the same ontology the meal planner's gate uses.
    """
    if _diet_rules(dietary_preference).first_violation(food.name, food.aliases):
        return False
    if exclusions is not None and exclusions.first_violation(food.name, food.aliases):
        return False
    return True


def _candidate_substitutes(
    food: FoodPrice, budget: str, dietary_preference: str, exclusions=None
) -> Iterable[FoodPrice]:
    allowed_tiers = BUDGET_TIERS.get(budget, BUDGET_TIERS["medium"])
    for candidate in _active_catalog():
        if candidate.name == food.name:
            continue
        if candidate.tier not in allowed_tiers:
            continue
        if not _is_diet_compatible(candidate, dietary_preference, exclusions):
            continue
        same_category = candidate.category == food.category
        protein_swap = food.category == "Protein" and candidate.category == "Protein"
        fat_swap = food.category == "Fats & Oils" and candidate.category == "Fats & Oils"
        if same_category or protein_swap or fat_swap:
            yield candidate


def find_budget_substitute(
    ingredient: str,
    budget: str,
    dietary_preference: str = "vegetarian",
    exclusions=None,
) -> str:
    """
    A cheaper stand-in for `ingredient`, never one this user must avoid.

    `exclusions` is the user's ExclusionSet (allergies, dislikes, diet,
    fasting). Without it the cheapest nut was chosen, which put peanut into a
    peanut-allergic user's plan.
    """
    food = find_food(ingredient)
    if not food:
        return ingredient
    if food.tier in BUDGET_TIERS.get(budget, BUDGET_TIERS["medium"]) and _is_diet_compatible(
        food, dietary_preference
    ):
        return ingredient

    candidates = list(_candidate_substitutes(food, budget, dietary_preference, exclusions))
    if not candidates:
        return ingredient

    best = max(
        candidates,
        key=lambda item: (
            item.affordability_score,
            -item.price_per_kg,
            item.protein_per_100g,
        ),
    )
    return best.name


def normalize_ingredient_for_budget(
    ingredient: str,
    budget: str,
    dietary_preference: str = "vegetarian",
    exclusions=None,
) -> str:
    return find_budget_substitute(ingredient, budget, dietary_preference, exclusions)


def estimate_ingredient_cost(
    ingredient: str, regional_cuisine: str = "", serving_g: float | None = None
) -> float | None:
    """
    Cost of one serving, or None if this ingredient is not in the catalogue.

    It used to return a flat 8.0 for anything unrecognised. That is a number
    with no provenance sitting in the same field as prices derived from a
    commodity catalogue, and it rolls silently into every meal and basket
    total. A missing price is now missing, and the callers say how much of a
    total is actually priced.
    """
    food = find_food(ingredient)
    if not food:
        return None
    multiplier = 1.0
    if food.regional_multiplier:
        region = regional_cuisine.lower()
        multiplier = next((value for key, value in food.regional_multiplier.items() if key in region), 1.0)
    grams = serving_g or food.default_serving_g
    return round((food.price_per_kg / 1000) * grams * multiplier, 2)


def estimate_meal_cost(ingredients: list[str], regional_cuisine: str = "") -> float:
    """Cost of the ingredients we have prices for. See estimate_meal_cost_detail."""
    return estimate_meal_cost_detail(ingredients, regional_cuisine)["cost_inr"]


def estimate_meal_cost_detail(ingredients: list[str], regional_cuisine: str = "") -> dict:
    """
    A meal's cost together with how much of the meal that figure covers.

    A total that quietly omits two of five ingredients looks the same as one
    that covers all five, so the coverage travels with the number.
    """
    total = 0.0
    priced: list[str] = []
    unpriced: list[str] = []
    for item in ingredients:
        cost = estimate_ingredient_cost(item, regional_cuisine)
        if cost is None:
            unpriced.append(item)
        else:
            total += cost
            priced.append(item)
    return {
        "cost_inr": round(total, 2),
        "priced_ingredients": priced,
        "unpriced_ingredients": unpriced,
        "coverage": round(len(priced) / len(ingredients), 2) if ingredients else 0.0,
    }


def calculate_meal_affordability(ingredients: list[str], meal_cost_inr: float) -> float:
    density = 0.0
    for ingredient in ingredients:
        food = find_food(ingredient)
        density += food.nutrient_density if food else 1.0
    return round(density / meal_cost_inr, 3) if meal_cost_inr > 0 else 0.0


def food_price_context(budget: str, regional_cuisine: str = "") -> dict:
    allowed_tiers = BUDGET_TIERS.get(budget, BUDGET_TIERS["medium"])
    foods = [food for food in _active_catalog() if food.tier in allowed_tiers]
    ranked = sorted(foods, key=lambda item: item.affordability_score, reverse=True)
    return {
        "budget_level": budget,
        "daily_budget_limit_inr": budget_limit(budget),
        "regional_cuisine": regional_cuisine,
        "preferred_foods": [
            {
                "name": food.name,
                "category": food.category,
                "price_per_kg_inr": food.price_per_kg,
                "affordability": food.affordability_score,
            }
            for food in ranked[:12]
        ],
        "premium_foods_allowed": budget == "high",
    }


def category_for_ingredient(ingredient: str) -> str | None:
    """
    The catalogue's category, or None when the ingredient is not in it.

    It used to answer "General" for anything unknown, which reads in a grocery
    list exactly like a real category and groups unrecognised items into a
    plausible-looking aisle that does not exist.
    """
    food = find_food(ingredient)
    return food.category if food else None
