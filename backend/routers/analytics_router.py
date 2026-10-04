"""AI health insights and nutrition analytics endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.deps import assert_can_access, current_user_id

from backend.models.request_models import AnalyticsRequest
from backend.models.response_models import AnalyticsResponse
from backend.services.nutrient_reference import score_nutrient_adequacy
from backend.services.personalization_service import adherence_summary, build_preference_memory
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])


@router.post("", response_model=AnalyticsResponse)
async def analytics(
    request: AnalyticsRequest,
    auth_id: str = Depends(current_user_id),
) -> AnalyticsResponse:
    owner = assert_can_access(request.user_id, auth_id)
    feedback = storage.list_records("meal_feedback", owner)
    adherence_records = storage.list_records("adherence_logs", owner)
    adherence = adherence_summary(adherence_records)
    preference_memory = build_preference_memory(feedback)
    targets = request.daily_targets or {}
    # Score only what was measured. Passing the targets as the intake made
    # every nutrient 100/100, and that fabricated 100 was 55% of the
    # health score.
    adequacy = score_nutrient_adequacy(targets, request.nutrient_intake)

    nutrient_score = adequacy.get("overall_score")
    adherence_score = adherence.get("average_score", 0)
    if nutrient_score is None:
        health_score = round(adherence_score, 1)
    else:
        health_score = round((nutrient_score * 0.55) + (adherence_score * 0.45), 1)
    risk = "low" if adherence_score >= 75 else "medium" if adherence_score >= 45 else "high"

    insights = []
    if nutrient_score is None:
        insights.append("Log what you eat to see how your vitamins and minerals compare with your targets.")
    elif nutrient_score < 75:
        insights.append("Several micronutrient targets need attention; add diverse vegetables, pulses, dairy/fortified foods, nuts, and seeds.")
    if adherence.get("skipped_meals", 0) > adherence.get("completed_meals", 0):
        insights.append("Skipped meals are becoming frequent; plan lower-effort backup meals and snacks.")
    if preference_memory.get("disliked_meals"):
        insights.append("Future meal plans should down-rank repeatedly disliked meals.")
    if not insights:
        insights.append("Current nutrition and adherence signals look stable. Keep variety high across grains, pulses, vegetables, fruits, and protein foods.")

    return AnalyticsResponse(
        user_id=owner,
        nutrient_adequacy=adequacy,
        adherence=adherence,
        preference_memory=preference_memory,
        health_score=health_score,
        predicted_adherence_risk=risk,
        insights=insights,
    )