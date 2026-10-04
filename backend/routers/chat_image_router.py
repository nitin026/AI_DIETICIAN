"""Multimodal upload support for AI coach chat and visual meal logging."""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.deps import assert_can_access, current_user_id, require_consent
from backend.models.request_models import UserId
from backend.models.response_models import VisualMealAnalysis
from backend.services.chat_image_service import analyze_chat_upload, nutrition_from_items
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])

#: Largest photo accepted. Read in chunks so a huge upload is refused before
#: it is all in memory (it used to be read whole, with no limit).
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_IMAGE_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF")


async def read_limited(file: UploadFile, limit: int | None = None) -> bytes:
    limit = limit or MAX_UPLOAD_BYTES
    chunks, size = [], 0
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > limit:
            raise HTTPException(status_code=413, detail=f"File is larger than {limit // (1024 * 1024)} MB.")
        chunks.append(chunk)
    return b"".join(chunks)


def _india_today() -> str:
    """'Today' for an Indian user is IST, not the server's UTC date."""
    return datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()


@router.post("/chat-image")
async def analyze_chat_image(
    file: UploadFile = File(...),
    user_id: str = Depends(require_consent("ai_processing")),
) -> dict:
    del user_id  # identity is enforced, analysis is stateless
    content = await read_limited(file)
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    # Trust the bytes, not the extension or the declared type.
    if not any(content.startswith(sig) for sig in _IMAGE_SIGNATURES):
        raise HTTPException(status_code=415, detail="Upload a JPEG, PNG or WebP photo of the meal.")
    try:
        return await analyze_chat_upload(content, file.filename or "upload", file.content_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ConfirmedItem(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    cooked_grams: float = Field(gt=0, le=2000)
    main_ingredient: Optional[str] = Field(default=None, max_length=80)


class ConfirmedMealLog(BaseModel):
    """
    What the user confirmed after reviewing the photo analysis. Nutrition is
    recomputed here from the confirmed items; numbers from the client are not
    trusted.
    """
    user_id: UserId
    date: Optional[str] = None
    meal_type: str = "lunch"
    dish_name: str = Field(min_length=1, max_length=120)
    items: list[ConfirmedItem] = Field(min_length=1, max_length=20)


@router.post("/chat-image/log-confirmed")
async def log_confirmed_meal(
    request: ConfirmedMealLog,
    auth_id: str = Depends(current_user_id),
) -> dict:
    owner = assert_can_access(request.user_id, auth_id)
    computed = nutrition_from_items([item.model_dump() for item in request.items])
    if not computed["items"]:
        raise HTTPException(status_code=422, detail="None of the items matched the food database.")
    totals = computed["totals"]
    meal_data = {
        "user_id": owner,
        "date": request.date or _india_today(),
        "meal_type": request.meal_type,
        "meal_name": request.dish_name,
        "status": "completed",
        "calories": totals["calories"],
        "protein_g": totals["protein_g"],
        "carbs_g": totals["carbs_g"],
        "fat_g": totals["fat_g"],
        "notes": "Logged from a photo after review; nutrition from IFCT 2017 for the confirmed portions.",
    }
    saved = storage.append("adherence_logs", meal_data)
    return {"status": "success", "saved": True, "log": saved, "item": meal_data,
            "unresolved": computed["unresolved"]}


class AdherenceLogRequest(BaseModel):
    user_id: UserId
    date: str
    analysis: VisualMealAnalysis


class DirectMealLogRequest(BaseModel):
    user_id: UserId
    date: Optional[str] = None
    meal_type: str = "lunch"
    meal_name: str
    calories: float = Field(ge=0, le=5000)
    protein_g: float = Field(ge=0, le=500)
    carbs_g: float = Field(ge=0, le=1000)
    fat_g: float = Field(ge=0, le=500)
    notes: Optional[str] = "Logged via AI Food Vision"


@router.post("/chat-image/log-adherence")
async def log_visual_adherence(
    request: AdherenceLogRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    analysis = request.analysis
    meal_data = {
        "user_id": assert_can_access(request.user_id, auth_id),
        "date": request.date,
        "meal_type": "visual_log",
        "meal_name": analysis.dish_name,
        "status": "completed",
        "calories": analysis.estimated_calories,
        "protein_g": analysis.protein_g,
        "carbs_g": analysis.carbs_g,
        "fat_g": analysis.fat_g,
        "notes": analysis.nutrition_assessment,
    }
    saved = storage.append("adherence_logs", meal_data)
    return {"status": "success", "saved": True, "log": saved, "item": meal_data}


@router.post("/chat-image/log-meal")
async def log_meal_direct(
    request: DirectMealLogRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    # `date` was used here without being imported, so a log with no date
    # returned 500. The default is today's date in India.
    today_str = request.date or _india_today()
    meal_data = {
        "user_id": assert_can_access(request.user_id, auth_id),
        "date": today_str,
        "meal_type": request.meal_type,
        "meal_name": request.meal_name,
        "status": "completed",
        "calories": request.calories,
        "protein_g": request.protein_g,
        "carbs_g": request.carbs_g,
        "fat_g": request.fat_g,
        "notes": request.notes or "Logged via AI Food Vision",
    }
    saved = storage.append("adherence_logs", meal_data)
    return {"status": "success", "saved": True, "item": meal_data, "log": saved}
