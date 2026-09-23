"""SQLAlchemy persistence models for the AI Dietitian app."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from backend.services.database import Base


_last_now: datetime | None = None
_now_lock = threading.Lock()


def utc_now() -> datetime:
    """
    The current time, guaranteed to be strictly increasing within this process.

    `datetime.now()` is only as fine-grained as the platform clock, and on
    Windows that is about 15.6 ms — so a burst of inserts all receive the
    *identical* timestamp, down to the microsecond. Rows ordered by created_at
    then have no defined order at all: five chat messages written in one tick
    came back shuffled, and a conversation displayed out of sequence.

    It mattered more once list_records grew a limit (audit item 19), because
    the order no longer only decides how rows are displayed — it decides which
    rows survive the cut.

    Nudging forward by a microsecond when the clock has not moved keeps
    insertion order recoverable without a schema change. Across processes the
    real elapsed time exceeds the granularity anyway.
    """
    global _last_now
    with _now_lock:
        now = datetime.now(timezone.utc)
        if _last_now is not None and now <= _last_now:
            now = _last_now + timedelta(microseconds=1)
        _last_now = now
        return now


def new_id() -> str:
    return str(uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    #: "patient" (default) or one of deps.CLINICIAN_ROLES. Gates cross-patient views.
    role: Mapped[str] = mapped_column(String(32), default="patient", nullable=False, server_default="patient")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class RevokedToken(Base):
    """
    Access tokens that have been logged out and must no longer be accepted.

    Rows are removed once the token they name has expired anyway -- see
    services/token_service.purge_expired -- so this does not grow without bound.
    """

    __tablename__ = "revoked_tokens"

    #: The token's `jti` claim.
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String, index=True, nullable=False)
    #: When the token would have expired on its own; the row is disposable after.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Profile(Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    health_profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    preference_profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    daily_targets: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    meal_plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    grocery_list: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String, index=True)
    role: Mapped[str] = mapped_column(String)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class MealFeedback(Base):
    __tablename__ = "meal_feedback"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String, index=True)
    date: Mapped[str | None] = mapped_column(String, nullable=True)
    day: Mapped[str | None] = mapped_column(String, nullable=True)
    meal_type: Mapped[str | None] = mapped_column(String, nullable=True)
    meal_name: Mapped[str] = mapped_column(String, default="")
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    liked: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    difficulty: Mapped[str | None] = mapped_column(String, nullable=True)
    taste_preference: Mapped[str | None] = mapped_column(String, nullable=True)
    feedback_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    digestion: Mapped[str | None] = mapped_column(String, nullable=True)
    hunger_level: Mapped[str | None] = mapped_column(String, nullable=True)
    energy_level: Mapped[str | None] = mapped_column(String, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AdherenceLog(Base):
    __tablename__ = "adherence_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String, index=True)
    date: Mapped[str] = mapped_column(String, index=True)
    meal_type: Mapped[str] = mapped_column(String, default="")
    meal_name: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="completed")
    meals_completed: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    hydration_ml: Mapped[float | None] = mapped_column(Float, nullable=True)
    water_ml: Mapped[float | None] = mapped_column(Float, nullable=True)
    sleep_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    mood: Mapped[str | None] = mapped_column(String, nullable=True)
    digestion: Mapped[str | None] = mapped_column(String, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    calories: Mapped[float | None] = mapped_column(Float, nullable=True)
    protein_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    carbs_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    fat_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String, index=True)
    reminder_type: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str] = mapped_column(String)
    time: Mapped[str | None] = mapped_column(String, nullable=True)
    schedule: Mapped[str | None] = mapped_column(String, nullable=True)
    frequency: Mapped[str | None] = mapped_column(String, nullable=True)
    channel: Mapped[str | None] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CommunicationMessage(Base):
    __tablename__ = "communication_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String, index=True)
    channel: Mapped[str] = mapped_column(String, index=True)
    direction: Mapped[str] = mapped_column(String, index=True)
    message_type: Mapped[str] = mapped_column(String, default="freeform")
    recipient: Mapped[str | None] = mapped_column(String, nullable=True)
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="queued", index=True)
    provider: Mapped[str] = mapped_column(String, default="mock")
    provider_message_id: Mapped[str | None] = mapped_column(String, nullable=True)
    intent: Mapped[str | None] = mapped_column(String, nullable=True)
    risk_level: Mapped[str] = mapped_column(String, default="low", index=True)
    related_reminder_id: Mapped[str | None] = mapped_column(String, nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
