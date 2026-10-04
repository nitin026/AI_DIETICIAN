"""
routers/food_log_router.py

Log what was actually eaten, in household servings: search, free-text or
spoken parsing ("2 roti aur ek katori dal"), and a log that stores computed
nutrition (IFCT 2017), not numbers the client sends.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.deps import assert_can_access, current_user_id
from backend.models.request_models import UserId
from backend.services import food_log
from backend.services.storage_service import storage
from backend.services.user_exclusions import exclusions_for_user

router = APIRouter(dependencies=[Depends(current_user_id)])


@router.get("/search")
async def search_dishes(q: str = Query(min_length=1, max_length=60)) -> dict:
    return {"results": food_log.search(q)}


class ParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=400)


@router.post("/parse")
async def parse_food_text(request: ParseRequest, user_id: str = Depends(current_user_id)) -> dict:
    """Turn typed or spoken text into items to confirm. Nothing is stored."""
    parsed = food_log.parse(request.text)
    exclusions = exclusions_for_user(user_id)
    # Logging is a record, so an allergen is not refused -- but it is flagged.
    for item in parsed["items"]:
        dish = food_log.dish_by_id(item["dish_id"])
        violation = exclusions.first_violation(dish["name"], list(dish["ingredients"]))
        if violation and violation.source == "allergy":
            item["warning"] = f"Contains {violation.reason}, which you listed as an allergy."
    parsed["totals"] = food_log.totals(parsed["items"])
    return parsed


class LogItem(BaseModel):
    dish_id: str = Field(min_length=1, max_length=60)
    servings: float = Field(gt=0, le=20)


class FoodLogRequest(BaseModel):
    user_id: UserId
    date: Optional[str] = None
    meal_type: Literal["breakfast", "mid_morning_snack", "lunch", "evening_snack", "dinner", "other"] = "other"
    items: list[LogItem] = Field(min_length=1, max_length=20)


@router.post("/log")
async def log_food(request: FoodLogRequest, auth_id: str = Depends(current_user_id)) -> dict:
    owner = assert_can_access(request.user_id, auth_id)
    described = []
    for item in request.items:
        dish = food_log.dish_by_id(item.dish_id)
        if dish is None:
            raise HTTPException(status_code=422, detail=f"Unknown dish '{item.dish_id}'.")
        described.append(food_log.describe(dish, item.servings))
    totals = food_log.totals(described)
    record = {
        "user_id": owner,
        "date": request.date or datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
        "meal_type": request.meal_type,
        "meal_name": ", ".join(f"{d['servings']:g} x {d['name']}" for d in described)[:200],
        "status": "completed",
        "calories": totals["calories"],
        "protein_g": totals["protein_g"],
        "carbs_g": totals["carbs_g"],
        "fat_g": totals["fat_g"],
        "notes": "Food log; nutrition from IFCT 2017 for standard household recipes.",
    }
    saved = storage.append("adherence_logs", record)
    return {"status": "success", "saved": True, "log": saved, "items": described, "totals": totals}
