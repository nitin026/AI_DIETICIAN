"""
services/food_log.py
====================

Logging what a person actually ate, in Indian household servings.

The app could only record whether a PLANNED meal was eaten ("ate it all /
some / skipped"). Anything off-plan -- the samosa at work, a second roti --
was invisible, so "today's intake" was a guess. This module provides:

* a catalogue of everyday Indian dishes (data/indian_dishes.json), each with
  a household serving (1 roti, 1 katori, 1 glass, 1 plate) defined by its raw
  ingredients, so nutrition comes from IFCT 2017 rather than a guess;
* search over dish names and their Hindi/regional aliases;
* a deterministic parser for what people type or say: "2 roti, 1 katori dal
  aur ek glass chaas", "do idli sambar", "half plate poha".
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.services.food_composition import MICRO_KEYS, find_composition

CATALOGUE_PATH = Path(__file__).resolve().parents[2] / "data" / "indian_dishes.json"

#: Quantity words in English, Hindi (Roman and Devanagari) and common Hinglish.
_NUMBER_WORDS = {
    "half": 0.5, "aadha": 0.5, "adha": 0.5, "आधा": 0.5,
    "one": 1, "a": 1, "an": 1, "ek": 1, "एक": 1,
    "one and half": 1.5, "dedh": 1.5, "डेढ़": 1.5,
    "two": 2, "do": 2, "दो": 2, "dhai": 2.5, "ढाई": 2.5,
    "three": 3, "teen": 3, "तीन": 3, "four": 4, "char": 4, "chaar": 4, "चार": 4,
    "five": 5, "paanch": 5, "panch": 5, "पांच": 5, "six": 6, "chhe": 6, "छह": 6,
}
#: Serving words that may sit between the number and the dish; they do not
#: change the count ("2 katori dal" = 2 servings of dal).
_UNIT_WORDS = {
    "katori", "katoris", "bowl", "bowls", "cup", "cups", "glass", "glasses", "plate", "plates",
    "piece", "pieces", "pc", "pcs", "serving", "servings", "handful", "mutthi", "slice", "slices",
    "tbsp", "spoon", "chamach", "कटोरी", "गिलास", "प्लेट", "कप",
}
_QUANTITY_BOUNDARY = re.compile(
    r"(?<=[^\s,;+])\s+(?=(?:\d+(?:\.\d+)?|\d+/\d+|ek|do|teen|char|chaar|paanch|aadha|half|one|two|three|four|एक|दो|तीन|चार|आधा)\s)"
)
_SPLIT = re.compile(r"\s*(?:,|;|\+|\band\b|\baur\b|\bwith\b|\bke saath\b|\bthen\b|और|के साथ)\s*", re.IGNORECASE)


@lru_cache(maxsize=1)
def catalogue() -> list[dict]:
    return json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _alias_index() -> list[tuple[str, dict]]:
    pairs = [(alias.lower(), dish) for dish in catalogue() for alias in dish["aliases"] + [dish["name"].lower()]]
    return sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)


def dish_by_id(dish_id: str) -> dict | None:
    return next((dish for dish in catalogue() if dish["id"] == dish_id), None)


@lru_cache(maxsize=256)
def _per_serving(dish_id: str) -> dict[str, Any]:
    dish = dish_by_id(dish_id)
    totals = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fiber_g": 0.0}
    micros = {key: 0.0 for key in MICRO_KEYS}
    for ingredient, grams in dish["ingredients"].items():
        food = find_composition(ingredient)
        if food is None:
            continue
        factor = grams / 100.0
        totals["calories"] += food.kcal * factor
        totals["protein_g"] += food.protein_g * factor
        totals["carbs_g"] += food.carbs_g * factor
        totals["fat_g"] += food.fat_g * factor
        totals["fiber_g"] += food.fiber_g * factor
        for key in MICRO_KEYS:
            micros[key] += food.micros.get(key, 0.0) * factor
    return {**{k: round(v, 1) for k, v in totals.items()},
            "micros": {k: round(v, 1) for k, v in micros.items()}}


def describe(dish: dict, servings: float = 1.0) -> dict[str, Any]:
    per = _per_serving(dish["id"])
    scaled = {k: round(v * servings, 1) for k, v in per.items() if k != "micros"}
    return {
        "dish_id": dish["id"],
        "name": dish["name"],
        "serving": dish["serving"],
        "servings": servings,
        "nutrition": scaled,
        "per_serving": {k: v for k, v in per.items() if k != "micros"},
        "source": "Computed from IFCT 2017 for the standard household recipe",
    }


def search(query: str, limit: int = 10) -> list[dict]:
    q = (query or "").strip().lower()
    if not q:
        return []
    seen: dict[str, tuple[int, dict]] = {}
    for alias, dish in _alias_index():
        if q in alias:
            rank = 0 if alias == q else 1 if alias.startswith(q) else 2
            if dish["id"] not in seen or rank < seen[dish["id"]][0]:
                seen[dish["id"]] = (rank, dish)
    ranked = sorted(seen.values(), key=lambda item: (item[0], item[1]["name"]))
    return [describe(dish) for _, dish in ranked[:limit]]


def _match_dish(text: str) -> dict | None:
    for alias, dish in _alias_index():
        if re.search(rf"(?<![\w]){re.escape(alias)}s?(?![\w])", text):
            return dish
    return None


def _quantity(words: list[str]) -> tuple[float, list[str]]:
    """Leading quantity (digits, fractions or number words), and the rest."""
    if not words:
        return 1.0, words
    first = words[0]
    if re.fullmatch(r"\d+(\.\d+)?", first):
        return float(first), words[1:]
    if re.fullmatch(r"\d+/\d+", first):
        top, bottom = first.split("/")
        return float(top) / float(bottom), words[1:]
    two = " ".join(words[:3])
    if two in _NUMBER_WORDS:
        return float(_NUMBER_WORDS[two]), words[3:]
    if first in _NUMBER_WORDS:
        return float(_NUMBER_WORDS[first]), words[1:]
    return 1.0, words


def parse(text: str) -> dict[str, Any]:
    """
    "2 roti, ek katori dal aur 1 glass chaas" -> items with servings.
    Unrecognised pieces are returned for the user to fix, never guessed.
    """
    items, unresolved = [], []
    # "3 roti 2 katori dal" has no separator: a quantity mid-sentence starts a
    # new item.
    text = _QUANTITY_BOUNDARY.sub(", ", (text or "").lower())
    for chunk in _SPLIT.split(text):
        chunk = chunk.strip(" .!?")
        if not chunk:
            continue
        words = chunk.split()
        count, rest = _quantity(words)
        rest = [w for w in rest if w not in _UNIT_WORDS]
        phrase = " ".join(rest)
        # One chunk can name several dishes ("do idli sambar"): the count goes
        # to the first, the rest are one serving each.
        dishes = _all_dishes(phrase)
        if not dishes:
            unresolved.append(chunk)
            continue
        count = max(0.25, min(count, 20.0))
        for position, dish in enumerate(dishes):
            items.append(describe(dish, count if position == 0 else 1.0))
    return {"items": items, "unresolved": unresolved}


def _all_dishes(text: str) -> list[dict]:
    """Every dish named in `text`, in order, longest alias first, no overlaps."""
    taken = [False] * len(text)
    found: list[tuple[int, dict]] = []
    for alias, dish in _alias_index():
        for match in re.finditer(rf"(?<![\w]){re.escape(alias)}s?(?![\w])", text):
            start, end = match.span()
            if any(taken[start:end]):
                continue
            for i in range(start, end):
                taken[i] = True
            found.append((start, dish))
    found.sort(key=lambda pair: pair[0])
    seen, ordered = set(), []
    for _, dish in found:
        if dish["id"] not in seen:
            seen.add(dish["id"])
            ordered.append(dish)
    return ordered


def totals(items: list[dict]) -> dict[str, float]:
    out = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fiber_g": 0.0}
    for item in items:
        for key in out:
            out[key] += float(item["nutrition"].get(key) or 0)
    return {k: round(v, 1) for k, v in out.items()}
