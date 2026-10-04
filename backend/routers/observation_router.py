"""
routers/observation_router.py

The signed-in person's measurements over time (services/observation_service).
Report values are stored only when the person confirms them: extraction can
misread a number, and a wrong HbA1c on a chart is worse than a gap.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.deps import current_user_id
from backend.services import observation_service

router = APIRouter(dependencies=[Depends(current_user_id)])


class ObservationIn(BaseModel):
    values: dict[str, float | None] = Field(min_length=1)
    source: Literal["self", "report"] = "self"
    #: The date the sample was taken (the report date), not today.
    effective_date: date | None = None


@router.post("")
async def add_observations(body: ObservationIn, user_id: str = Depends(current_user_id)) -> dict:
    try:
        stored = observation_service.record(user_id, body.values, body.source, body.effective_date)
    except observation_service.ObservationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"stored": stored}


@router.get("/series")
async def get_series(keys: list[str] = Query(default=["weight", "waist", "hba1c", "fbs"]),
                     user_id: str = Depends(current_user_id)) -> dict:
    units = {k: observation_service.CODES[k][2] for k in keys if k in observation_service.CODES}
    names = {k: observation_service.CODES[k][1] for k in units}
    return {"series": observation_service.series(user_id, keys), "units": units, "names": names}


@router.get("/latest")
async def get_latest(user_id: str = Depends(current_user_id)) -> dict:
    return {"latest": observation_service.latest_values(user_id)}
