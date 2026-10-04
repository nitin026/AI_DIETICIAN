"""Voice transcription endpoints for multilingual coach queries."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.deps import require_consent, assert_can_access, current_user_id
from backend.models.request_models import UserId
from backend.services.language_service import transcribe_audio
from backend.services.voice_assistant_service import handle_voice_query

router = APIRouter(dependencies=[Depends(current_user_id)])

class VoiceAssistantRequest(BaseModel):
    user_id: UserId
    transcript: str = Field(..., min_length=1, max_length=1000)
    caller: str = "+91XXXXXXXXXX"
    detected_language: str | None = None


@router.post("/transcribe")
async def transcribe_voice(
    file: UploadFile = File(...),
    source_language: str | None = Form(default=None),
    user_id: str = Depends(require_consent("ai_processing")),
) -> dict:
    from backend.services.rate_limit import enforce
    from backend.services.uploads import LIMITS, read_limited, sniff

    enforce("voice", f"user:{user_id}")
    content = await read_limited(file, LIMITS["audio"])
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded audio is empty.")
    if not (sniff(content) or "").startswith("audio/"):
        raise HTTPException(status_code=415, detail="Upload a voice recording (WebM, Ogg, WAV, MP3 or M4A).")
    return await transcribe_audio(
        content,
        file.filename or "voice.webm",
        file.content_type,
        source_language=source_language,
    )


@router.post("/assistant")
async def voice_assistant(
    request: VoiceAssistantRequest,
    auth_id: str = Depends(current_user_id),
) -> dict:
    payload = request.model_dump()
    payload["user_id"] = assert_can_access(request.user_id, auth_id)
    from backend.services import consent_service, red_flags

    if not consent_service.has(payload["user_id"], "ai_processing"):
        transcript = payload.get("transcript") or payload.get("message") or ""
        flag = red_flags.screen(transcript)
        return {"transcript": transcript, "intent": "medical_risk" if flag else "ai_off",
                "risk_level": "high" if flag else "low", "answered_by_model": False,
                "answer": flag.message if flag else "The AI coach is switched off in your privacy settings, so this question was not sent to an AI provider. You can turn it on in Settings, or use “Ask a dietitian” to reach the clinic team."}
    try:
        return await handle_voice_query(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
