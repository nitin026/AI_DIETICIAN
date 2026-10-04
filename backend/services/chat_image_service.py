"""
services/chat_image_service.py
==============================
Food-photo analysis for the coach and for meal logging.

What changed (Oct 2026 audit, Phase 3.5)
----------------------------------------
This used to "recognise" a photo from its FILENAME when the vision model was
unavailable: any IMG_1234.jpg became "Indian Balanced Thali, 480 kcal" with
confidence 0.88 and the summary "Identified ...". The configured model
(gemini-1.5-flash) is retired, so every photo took that path. When the model
did answer, its calorie and macro guesses were used as given, and missing
fields were filled with fixed numbers (400 kcal, confidence 0.9).

Now:
* No vision model, no answer: `recognised: false` and no numbers.
* The model is asked only what it can see -- each item, its cooked portion
  in grams and a household measure, and its own confidence. Nutrition is
  computed by the app from IFCT 2017 composition data, after converting the
  cooked weight to raw with standard yield factors.
* Nothing is logged from here. The client shows the items, the user
  corrects portions, and only then logs (see chat_image_router).
* EXIF metadata (including GPS location) is stripped and large images are
  downscaled before the image leaves the server.

Photo-based estimates are rough: published evaluations of LLM vision
put energy error around 35% and protein error higher (Curr Dev Nutr 2025).
The response says so.
"""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
from typing import Any

import httpx
from loguru import logger

from backend.services import gemini_client
from backend.services.food_composition import MICRO_KEYS, find_composition, household_measure

#: Longest side, in pixels, of the image sent to the model.
MAX_IMAGE_SIDE = 1600

ESTIMATE_NOTE = (
    "Portions estimated from a photo are rough -- typically within about a third of the "
    "true amount. Check the items and portions before you log them."
)

#: Raw (as purchased) grams per gram of COOKED food, by composition role.
#: Approximate household yield factors: dry rice and millets roughly triple
#: in weight when cooked; dal is served with about 5x its dry weight of
#: water; a roti weighs ~1.25x its atta; vegetables lose ~20% water; meat and
#: fish lose ~30% (FAO/INFOODS Guidelines for Food Matching and yield
#: factors; Bognar 2002).
COOKED_TO_RAW = {
    "grain": 0.33, "pulse": 0.20, "vegetable": 1.25, "protein": 1.40, "dairy": 1.0,
    "fruit": 1.0, "nut": 1.0, "fat": 1.0, "sweetener": 1.0, "spice": 1.0,
}
#: Flatbreads are not boiled: 1 roti from ~30 g atta weighs ~38 g.
FLATBREAD_RAW_PER_COOKED = 0.80
_FLATBREADS = ("roti", "chapati", "chapathi", "phulka", "paratha", "parotta", "thepla", "naan",
               "kulcha", "puri", "poori", "bhakri", "dosa", "uttapam")


def _mime_type(filename: str, content_type: str | None = None) -> str:
    if content_type:
        return content_type
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return "application/pdf"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    if suffix == ".webp":
        return "image/webp"
    return "application/octet-stream"


def strip_and_shrink(content: bytes, mime_type: str) -> tuple[bytes, str]:
    """
    Re-encode an image without its metadata (EXIF holds GPS location, device
    and time) and no larger than MAX_IMAGE_SIDE. Non-images pass through.
    """
    if not mime_type.startswith("image/"):
        return content, mime_type
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(content)) as image:
            image = ImageOps.exif_transpose(image)  # keep orientation, drop the tag
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=85)  # no exif= argument: none written
            return out.getvalue(), "image/jpeg"
    except Exception as exc:  # noqa: BLE001 - an unreadable image is rejected by the caller
        raise ValueError(f"The image could not be read ({type(exc).__name__}).") from exc


def _raw_grams(food, item_name: str, cooked_grams: float) -> float:
    name = item_name.lower()
    if any(bread in name for bread in _FLATBREADS):
        return cooked_grams * FLATBREAD_RAW_PER_COOKED
    return cooked_grams * COOKED_TO_RAW.get(food.role, 1.0)


def nutrition_from_items(items: list[dict]) -> dict[str, Any]:
    """
    Turn [{name, cooked_grams, ...}] into per-item raw portions and totals from
    the composition table. Items that cannot be matched are listed, not guessed.
    """
    totals = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fiber_g": 0.0}
    micros = {key: 0.0 for key in MICRO_KEYS}
    resolved, unresolved = [], []
    for item in items:
        name = str(item.get("name") or "").strip()
        try:
            cooked = float(item.get("cooked_grams") or 0)
        except (TypeError, ValueError):
            cooked = 0.0
        food = find_composition(name) or find_composition(str(item.get("main_ingredient") or ""))
        if not name or food is None or cooked <= 0:
            unresolved.append(name or "unnamed item")
            continue
        raw = _raw_grams(food, name, cooked)
        factor = raw / 100.0
        totals["calories"] += food.kcal * factor
        totals["protein_g"] += food.protein_g * factor
        totals["carbs_g"] += food.carbs_g * factor
        totals["fat_g"] += food.fat_g * factor
        totals["fiber_g"] += food.fiber_g * factor
        for key in MICRO_KEYS:
            micros[key] += food.micros.get(key, 0.0) * factor
        resolved.append({
            "name": name,
            "matched_food": food.name,
            "cooked_grams": round(cooked),
            "raw_grams": round(raw, 1),
            "household_measure": item.get("household_measure") or household_measure(food, raw),
            "confidence": item.get("confidence"),
            "source": food.source,
        })
    return {
        "items": resolved,
        "unresolved": unresolved,
        "totals": {k: round(v, 1) for k, v in totals.items()} if resolved else None,
        "micros": {k: round(v, 1) for k, v in micros.items()} if resolved else None,
    }


def _not_recognised(filename: str, mime_type: str, reason: str) -> dict:
    return {
        "filename": filename,
        "content_type": mime_type,
        "recognised": False,
        "reason": reason,
        "summary": reason,
        "items": [],
        "analysis": None,
    }


VISION_PROMPT = (
    "You are helping log an Indian meal from a photo. List ONLY what you can actually see.\n"
    "For each distinct food item return: name (common Indian name, e.g. 'phulka', 'toor dal', "
    "'bhindi sabzi', 'jeera rice', 'curd'), main_ingredient (the raw ingredient, e.g. 'atta', "
    "'toor dal', 'bhindi', 'rice'), cooked_grams (your estimate of the cooked portion), "
    "household_measure (e.g. '2 phulkas', '1 katori'), and confidence (0-1).\n"
    "Do NOT estimate calories or nutrients -- they are computed separately.\n"
    "If the image is not food, return an empty items list and say what it is in 'note'.\n"
    'Return JSON: {"items": [{"name": "", "main_ingredient": "", "cooked_grams": 0, '
    '"household_measure": "", "confidence": 0.0}], "dish_name": "", "note": ""}'
)


async def analyze_chat_upload(content: bytes, filename: str, content_type: str | None = None) -> dict:
    """Identify the foods in a photo and compute their nutrition, or say it could not."""
    mime_type = _mime_type(filename, content_type)
    if not mime_type.startswith("image/"):
        raise ValueError("Upload a photo of the meal (JPEG, PNG or WebP). Lab reports go to Upload report.")
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return _not_recognised(filename, mime_type,
                               "Photo recognition is not configured on this server, so nothing was estimated.")

    image, mime_type = strip_and_shrink(content, mime_type)
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": VISION_PROMPT},
                {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(image).decode("ascii")}},
            ],
        }],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1000,
                             "responseMimeType": "application/json"},
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                gemini_client.url(gemini_client.model("GEMINI_VISION_MODEL")),
                headers=gemini_client.headers(key),
                json=payload,
            )
            response.raise_for_status()
        data = response.json()
        candidates = data.get("candidates") or []
        if not candidates:
            # A safety block returns no candidates; this used to raise KeyError.
            return _not_recognised(filename, mime_type, "The photo could not be analysed.")
        text = "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", []))
        parsed = json.loads(text or "{}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Food photo analysis failed: {}", type(exc).__name__)
        return _not_recognised(filename, mime_type,
                               "Photo recognition is unavailable right now, so nothing was estimated.")

    items = parsed.get("items") if isinstance(parsed, dict) else None
    if not items:
        note = (parsed.get("note") if isinstance(parsed, dict) else "") or "No food was recognised in the photo."
        return _not_recognised(filename, mime_type, str(note))

    computed = nutrition_from_items(items)
    if not computed["items"]:
        return {
            **_not_recognised(filename, mime_type,
                              "The foods in the photo could not be matched to the food database."),
            "unresolved": computed["unresolved"],
        }
    confidences = [float(i["confidence"]) for i in computed["items"]
                   if isinstance(i.get("confidence"), (int, float))]
    confidence = round(min(confidences), 2) if confidences else None
    dish_name = (parsed.get("dish_name") or " + ".join(i["name"] for i in computed["items"]))[:120]
    totals = computed["totals"]
    summary = (
        f"Looks like {dish_name}: about {totals['calories']:.0f} kcal and {totals['protein_g']:.0f} g "
        f"protein (computed from IFCT 2017 for the portions shown). {ESTIMATE_NOTE}"
    )
    return {
        "filename": filename,
        "content_type": mime_type,
        "recognised": True,
        "dish_name": dish_name,
        "items": computed["items"],
        "unresolved": computed["unresolved"],
        "nutrition": totals,
        "micros": computed["micros"],
        "confidence_score": confidence,
        "summary": summary,
        "estimate_note": ESTIMATE_NOTE,
        "suggested_message": f"I just ate {dish_name} (~{totals['calories']:.0f} kcal). How does this fit my targets?",
        # Kept for clients that read the old shape; now computed, not guessed.
        "analysis": {
            "dish_name": dish_name,
            "estimated_calories": totals["calories"],
            "protein_g": totals["protein_g"],
            "carbs_g": totals["carbs_g"],
            "fat_g": totals["fat_g"],
            "fiber_g": totals["fiber_g"],
            "confidence_score": confidence if confidence is not None else 0.0,
            "nutrition_assessment": ESTIMATE_NOTE,
        },
    }

