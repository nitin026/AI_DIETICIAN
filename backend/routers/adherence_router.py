"""Calendar adherence, hydration, sleep, mood, digestion, and weight tracking."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.deps import assert_can_access, current_user_id
from backend.models.request_models import AdherenceLogRequest
from backend.models.response_models import AdherenceResponse
from backend.services.personalization_service import adherence_summary
from backend.services.storage_service import storage

router = APIRouter(dependencies=[Depends(current_user_id)])


@router.post("", response_model=AdherenceResponse)
async def save_adherence(
    request: AdherenceLogRequest,
    auth_id: str = Depends(current_user_id),
) -> AdherenceResponse:
    owner = assert_can_access(request.user_id, auth_id)
    payload = request.model_dump()
    payload["user_id"] = owner
    record = storage.append("adherence_logs", payload)
    summary = adherence_summary(storage.list_records("adherence_logs", owner))
    return AdherenceResponse(saved=True, log=record, summary=summary)


@router.get("")
@router.get("/logs")
@router.get("/{user_id}")
async def list_adherence(
    user_id: str | None = None,
    auth_id: str = Depends(current_user_id),
) -> dict:
    owner = assert_can_access(user_id, auth_id)
    records = storage.list_records("adherence_logs", owner)
    return {"items": records, "summary": adherence_summary(records)}
