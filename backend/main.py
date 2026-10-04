"""
main.py
FastAPI application entry point.
Registers routers, middleware, error handlers, and startup events.
"""
from __future__ import annotations

import asyncio
import traceback
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger

from pathlib import Path

from fastapi.staticfiles import StaticFiles

from contextlib import asynccontextmanager

from backend.config import get_settings
from backend.services.langsmith_service import trace_run
from backend.services.llm_service import get_task_model
from backend.utils.logger import configure_logger

# ── Routers ──────────────────────────────────────────────────────────────────
from backend.routers import (
    auth_router,
    nutrients_router,
    meal_plan_router,
    ingredient_router,
    grocery_router,
    chat_router,
    chat_image_router,
    feedback_router,
    adherence_router,
    analytics_router,
    reminders_router,
    report_router,
    voice_router,
    communication_router,
    clinic_router,
    observability_router,
    metabolic_router,
    demo_router,
    profile_router,
    food_log_router,
    care_router,
    me_router,
    clinician_router,
    observation_router,
    webhook_router,
)

configure_logger()
settings = get_settings()
# Fail at import, before uvicorn binds a port, rather than on the first login.
settings.require_secure_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting AI Dietitian API …")
    try:
        from backend.services.database import healthcheck, init_db
        init_db()
        logger.info("Database initialized ({})", healthcheck()["backend"])
    except Exception as exc:
        logger.warning("Database initialization failed: {}", exc)

    # Warming the vector store constructs a sentence-transformer, which took
    # ~36 s of pure CPU. Calling it here blocked the event loop for that whole
    # time: the server was accepting connections and answering none of them.
    # It now warms in a worker thread, and retrieval loads it on demand anyway
    # if a request arrives first.
    async def _warm_vector_store() -> None:
        from backend.rag.retriever import _load_vectorstore, retrieval_status
        try:
            await asyncio.to_thread(_load_vectorstore)
            logger.info("Vector store pre-loaded")
        except Exception as exc:
            logger.warning(
                "Vector store not ready ({}). Retrieval will run on the sparse "
                "index alone -- run `python -m backend.rag.ingest` to fix it.",
                exc,
            )
        status = retrieval_status()
        if status["status"] != "ok":
            logger.warning("RAG retrieval is {}: {}", status["status"], status["detail"])

    warm_task = asyncio.create_task(_warm_vector_store())

    # Retention: once at start-up, then daily.
    async def _retention_loop() -> None:
        from backend.services.retention import purge_expired
        while True:
            try:
                await asyncio.to_thread(purge_expired)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Retention purge failed: {}", type(exc).__name__)
            await asyncio.sleep(24 * 60 * 60)

    retention_task = asyncio.create_task(_retention_loop())

    # Reminders at their IST time (services/reminder_scheduler.py).
    async def _reminder_loop() -> None:
        from backend.services.reminder_scheduler import run_once
        while True:
            try:
                result = await asyncio.to_thread(run_once)
                if result["due"]:
                    logger.info("Reminders: {} due, {} sent", result["due"], result["sent"])
            except Exception as exc:  # noqa: BLE001
                logger.warning("Reminder run failed: {}", type(exc).__name__)
            await asyncio.sleep(60)

    reminder_task = asyncio.create_task(_reminder_loop()) if settings.reminder_scheduler_enabled else None

    yield

    if reminder_task is not None:
        reminder_task.cancel()
    retention_task.cancel()
    warm_task.cancel()
    logger.info("Shutting down AI Dietitian API …")


app = FastAPI(
    title="AI Dietitian API",
    description=(
        "Personalized Indian AI Dietitian powered by hosted LLMs + RAG (ICMR-NIN 2024). "
        "⚠️ For informational purposes only — not a substitute for medical advice."
    ),
    version="1.1.0",
    # The interactive docs list every route and model: useful in development,
    # a map for an attacker in production.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)

# Content-Security-Policy for the pages this app serves. Inline styles are
# allowed (the UI uses style attributes throughout); inline *script* is not,
# so injected markup cannot run code. Plotly and Google Fonts are the only
# third-party origins.
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://cdn.plot.ly",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",
    "connect-src 'self'",
    "worker-src 'self'",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # Camera and microphone are used for meal photos and voice; nothing else.
    headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=(), payment=()")
    if not request.url.path.startswith(_DOCS_PATHS):  # Swagger UI needs its CDN and inline script
        headers.setdefault("Content-Security-Policy", CSP)
    if settings.is_production:
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.url.path.startswith("/api") or request.url.path.startswith("/chat"):
        # Health data must not sit in shared or browser caches.
        headers.setdefault("Cache-Control", "no-store")
    return response

# â”€â”€ CORS â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "X-Auth-Token", "Content-Type", "Accept"],
)


@app.middleware("http")
async def langsmith_trace_middleware(request: Request, call_next):
    start = time.perf_counter()
    inputs = {
        "method": request.method,
        "path": request.url.path,
        "client": request.client.host if request.client else None,
    }
    with trace_run("HTTP Request", "chain", inputs=inputs) as run:
        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            run.end(outputs={"error": type(exc).__name__, "duration_ms": elapsed_ms})
            if settings.enable_request_logging:
                logger.error(
                    "{} {} -> {} in {}ms",
                    request.method, request.url.path, type(exc).__name__, elapsed_ms,
                )
            raise
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        run.end(outputs={"status_code": response.status_code, "duration_ms": elapsed_ms})
        # `enable_request_logging` was a declared setting that nothing read, so
        # turning it off changed nothing and turning it on produced nothing.
        # The middleware already had every value such a line needs.
        if settings.enable_request_logging:
            logger.info(
                "{} {} -> {} in {}ms",
                request.method, request.url.path, response.status_code, elapsed_ms,
            )
        return response

# ── Routers ──────────────────────────────────────────────────────────────────
app.include_router(auth_router.router)
app.include_router(nutrients_router.router, prefix="/predict-nutrients", tags=["Nutrition"])
app.include_router(meal_plan_router.router, prefix="/generate-meal-plan", tags=["Meal Plan"])
app.include_router(ingredient_router.router, prefix="/validate-ingredients", tags=["Ingredients"])
app.include_router(grocery_router.router, prefix="/generate-grocery-list", tags=["Grocery"])
app.include_router(chat_router.router, prefix="/chat", tags=["AI Chatbot"])
app.include_router(chat_image_router.router, prefix="/api", tags=["AI Chatbot"])
app.include_router(feedback_router.router, prefix="/feedback", tags=["Feedback Learning"])
app.include_router(adherence_router.router, prefix="/adherence", tags=["Adherence Calendar"])
app.include_router(analytics_router.router, prefix="/analytics", tags=["AI Health Insights"])
app.include_router(reminders_router.router, prefix="/reminders", tags=["Reminders"])
app.include_router(report_router.router, prefix="/api", tags=["Clinical Reports"])
app.include_router(voice_router.router, prefix="/api/voice", tags=["Voice"])
app.include_router(communication_router.router, prefix="/api/communications", tags=["Communications"])
app.include_router(clinic_router.router, prefix="/api/clinic", tags=["Clinic Dashboard"])
app.include_router(observability_router.router, prefix="/api/observability", tags=["Observability"])
app.include_router(metabolic_router.router, prefix="/api/metabolic", tags=["Metabolic Intelligence"])
app.include_router(demo_router.router, prefix="/api/demo", tags=["Investor Demo"])
app.include_router(profile_router.router, prefix="/api/profile", tags=["Profile"])
app.include_router(food_log_router.router, prefix="/api/food", tags=["Food log"])
app.include_router(care_router.router, prefix="/api/care", tags=["Care team"])
app.include_router(me_router.router, prefix="/api/me", tags=["My data"])
app.include_router(clinician_router.router, prefix="/api/clinicians", tags=["Clinicians"])
app.include_router(observation_router.router, prefix="/api/observations", tags=["Measurements"])
app.include_router(webhook_router.router, prefix="/api/webhooks", tags=["Messaging webhooks"])

# ── Global exception handler ────────────────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled exception on {}: {}\n{}", request.url, exc, traceback.format_exc())
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "detail": "An unexpected error occurred. Please try again in a moment.",
            "path": str(request.url.path),
        },
    )


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"error": "Validation error", "detail": str(exc)})


# ── Health & Info ────────────────────────────────────────────────────────────
@app.get("/health", tags=["System"])
async def health_check(probe_llm: bool = True) -> dict:
    """
    Liveness and dependency status.

    `probe_llm=false` skips the provider call for callers that only need the
    process to be up (a load-balancer check, say). The probe is cached for a
    minute and bounded at 10s, so the default is safe to poll.
    """
    from backend.rag.retriever import retrieval_status
    from backend.services.database import healthcheck as db_healthcheck
    from backend.services.llm_service import probe_provider

    meal_provider, meal_model = get_task_model("meal_plan")
    db_status = db_healthcheck()

    degraded: list[str] = []
    if db_status["database"] != "ok":
        degraded.append("database")

    llm_status: dict = {"status": "not_checked"}
    if probe_llm:
        llm_status = await probe_provider(task="chat")
        if llm_status.get("status") != "ok":
            degraded.append("llm")

    # Half a retrieval index is the kind of fault that hides for months: every
    # request still succeeds, the answers are just less well grounded.
    rag_status = retrieval_status()
    if rag_status["status"] != "ok":
        degraded.append("retrieval")

    overall = "healthy" if not degraded else "degraded"
    if settings.is_production:
        # Public in production: say what is down, not which provider, model or
        # database engine runs behind it.
        return {"status": overall, "degraded_components": degraded}
    return {
        # A dead LLM means no AI feature in this product works. Reporting
        # "healthy" in that state is how the decommissioned model went unnoticed.
        "status": overall,
        "degraded_components": degraded,
        "database": db_status,
        "llm": llm_status,
        "retrieval": rag_status,
        "model": settings.active_model_name,
        "provider": settings.llm_provider,
        "meal_planning_provider": meal_provider,
        "meal_planning_model": meal_model,
    }


@app.get("/api", tags=["System"])
async def api_info() -> dict:
    return {
        "message": "AI Dietitian API",
        "disclaimer": (
            "This AI dietitian is an informational assistant and is not a substitute "
            "for professional medical advice, diagnosis, or treatment."
        ),
        "docs": None if settings.is_production else "/docs",
    }


# ── Frontend Static Mount ───────────────────────────────────────────────────
_frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
if _frontend_dir.is_dir():
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host=settings.api_host,
        port=settings.api_port,
        workers=settings.api_workers,
        reload=False,
    )
