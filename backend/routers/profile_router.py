"""
routers/profile_router.py

The signed-in user's saved profile, read and written directly.

There was no way to read it back: the frontend kept the profile only in
memory, so every reload lost it and the dashboard fell back to invented
defaults (2000 kcal, BMI from 170 cm / 70 kg -- "Overweight" for everyone).
And there was no way to write it except by sending a fake chat message
("Initialize my profile targets."), which cost a model call and left a stray
message in the conversation.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.deps import current_user_id
from backend.models.request_models import HealthProfile, PreferenceProfile
from backend.services.nutrition_service import compute_baseline_nutrients
from backend.services.storage_service import storage
from backend.services.user_exclusions import saved_profiles

router = APIRouter(dependencies=[Depends(current_user_id)])


class ProfileUpdate(BaseModel):
    health_profile: HealthProfile
    preference_profile: Optional[PreferenceProfile] = None


def _payload(user_id: str) -> dict[str, Any]:
    health, prefs = saved_profiles(user_id)
    if health is None:
        return {"complete": False, "health_profile": None,
                "preference_profile": prefs.model_dump(mode="json") if prefs else None,
                "nutrients": None}
    return {
        "complete": True,
        "health_profile": health.model_dump(mode="json"),
        "preference_profile": prefs.model_dump(mode="json") if prefs else None,
        # Targets are always recomputed, never read back from storage.
        "nutrients": compute_baseline_nutrients(health, prefs),
    }


@router.get("")
async def get_profile(user_id: str = Depends(current_user_id)) -> dict[str, Any]:
    return _payload(user_id)


@router.put("")
async def put_profile(update: ProfileUpdate, user_id: str = Depends(current_user_id)) -> dict[str, Any]:
    record = {"health_profile": update.health_profile.model_dump(mode="json")}
    if update.preference_profile is not None:
        record["preference_profile"] = update.preference_profile.model_dump(mode="json")
    storage.upsert_profile(user_id, record)
    return _payload(user_id)
