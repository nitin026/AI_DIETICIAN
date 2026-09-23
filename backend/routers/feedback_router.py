"""Meal feedback and preference-learning endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.deps import assert_can_access, current_user_id
from backend.models.request_models import MealFeedbackRequest
from backend.models.response_models import FeedbackResponse
from backend.services.personalization_service import build_preference_memory
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])


@router.post("", response_model=FeedbackResponse)
async def save_feedback(
    request: MealFeedbackRequest,
    auth_id: str = Depends(current_user_id),
) -> FeedbackResponse:
    owner = assert_can_access(request.user_id, auth_id)
    payload = request.model_dump()
    payload["user_id"] = owner
    record = storage.append("meal_feedback", payload)
    memory = build_preference_memory(storage.list_records("meal_feedback", owner))
    return FeedbackResponse(saved=True, feedback=record, preference_memory=memory)


@router.get("/{user_id}")
async def list_feedback(user_id: str, auth_id: str = Depends(current_user_id)) -> dict:
    owner = assert_can_access(user_id, auth_id)
    records = storage.list_records("meal_feedback", owner)
    return {"items": records, "preference_memory": build_preference_memory(records)}
