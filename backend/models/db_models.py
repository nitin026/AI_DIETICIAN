"""SQLAlchemy persistence models for the AI Dietitian app."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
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
    #: Clinicians only: State Medical Council / NMC or dietitian registration.
    #: The clinician role is not usable until an admin verifies it
    #: (Telemedicine Practice Guidelines 2020: a registered practitioner).
    registration_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    registration_council: Mapped[str | None] = mapped_column(String(80), nullable=True)
    registration_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    #: "Today" is computed in this zone (check-ins, logs, streaks).
    timezone: Mapped[str] = mapped_column(String(40), default="Asia/Kolkata", server_default="Asia/Kolkata")
    #: Tokens issued before this instant are refused: set on password change
    #: and account deletion, so "sign out everywhere" really does.
    sessions_valid_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Reminders go only to this number, and only once it is verified by a
    #: one-time code (E.164, Indian mobiles: +91 and ten digits).
    phone: Mapped[str | None] = mapped_column(String(16), unique=True, nullable=True)
    phone_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: A number being verified; it replaces `phone` only when the code matches.
    phone_pending: Mapped[str | None] = mapped_column(String(16), nullable=True)
    phone_otp_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    phone_otp_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    phone_otp_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class Consent(Base):
    """
    One consent decision for one purpose (DPDP Act 2023 s.6; DPDP Rules
    2025): itemised, versioned against the notice the person saw, and
    withdrawable. Withdrawal is a timestamp, never a delete, so the record of
    what was agreed survives.
    """

    __tablename__ = "consents"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(32), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Clinic(Base):
    __tablename__ = "clinics"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ClinicMembership(Base):
    __tablename__ = "clinic_memberships"
    __table_args__ = (UniqueConstraint("clinic_id", "user_id", name="uq_clinic_member"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    clinic_id: Mapped[str] = mapped_column(String, ForeignKey("clinics.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(32), default="clinician")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CareTeam(Base):
    """
    Which clinician may see which patient. Clinicians used to see every
    patient on the platform; access now requires a row here, created only
    with the patient's consent for clinician sharing.
    """

    __tablename__ = "care_team"
    __table_args__ = (UniqueConstraint("patient_id", "clinician_id", name="uq_care_pair"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    patient_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    clinician_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    clinic_id: Mapped[str | None] = mapped_column(String, ForeignKey("clinics.id", ondelete="SET NULL"), nullable=True)
    consent_id: Mapped[str | None] = mapped_column(String, ForeignKey("consents.id", ondelete="SET NULL"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Observation(Base):
    """
    A measured value at a point in time: a lab result, weight, waist, BP.
    One row per value, coded with LOINC, so trends (HbA1c, eGFR, weight)
    can be charted and the record maps 1:1 to a FHIR R4 Observation for ABDM.
    Lab values used to be parsed and thrown away.
    """

    __tablename__ = "observations"
    __table_args__ = (Index("ix_observations_user_code_time", "user_id", "code", "effective_at"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(24), default="self")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AuditEvent(Base):
    """
    Append-only record of security-relevant actions: logins, clinician reads,
    exports, deletions, consent changes, safety escalations. Needed to detect
    and scope a breach (DPDP Rules 2025: notify within 72 hours).
    """

    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    action: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    subject_user_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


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
