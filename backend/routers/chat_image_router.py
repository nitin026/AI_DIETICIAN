"""Multimodal upload support for AI coach chat and visual meal logging."""
from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.deps import assert_can_access, current_user_id
from backend.models.request_models import UserId
from backend.models.response_models import VisualMealAnalysis
from backend.services.chat_image_service import analyze_chat_upload
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])


@router.post("/chat-image")
async def analyze_chat_image(
    file: UploadFile = File(...),
    user_id: str = Depends(current_user_id),
) -> dict:
    del user_id  # identity is enforced, analysis is stateless
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        return await analyze_chat_upload(content, file.filename or "upload", file.content_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class AdherenceLogRequest(BaseModel):
    user_id: UserId
    date: str
    analysis: VisualMealAnalysis


class DirectMealLogRequest(BaseModel):
    user_id: UserId
    date: Optional[str] = None
    meal_type: str = "lunch"
    meal_name: str
    calories: float
    protein_g: float
    carbs_g: float
    fat_g: float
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
    today_str = request.date or date.today().isoformat()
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
