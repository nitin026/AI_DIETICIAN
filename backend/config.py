"""
config.py
Centralised application settings loaded from environment / .env file.
Supports Gemini, Ollama (local), HuggingFace (router API), and Groq.
"""
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Credentials are declared repr=False. A Settings object is printed by
    # pytest assertion rewriting and by any traceback that shows locals, and
    # it printed every API key in full when it was.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # â”€â”€ LLM Provider â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Set to: "gemini" | "ollama" | "huggingface" | "biomistral" | "groq"
    llm_provider: str = "groq"

    # Gemini (Google AI Studio)
    gemini_api_key: str = Field(default="", repr=False)
    gemini_model: str = "gemini-2.5-flash"

    # â”€â”€ Ollama (Local) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"              # any model pulled via: ollama pull <model>

    # â”€â”€ HuggingFace (New Router API) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    hf_api_token: str = Field(default="", repr=False)  # from huggingface.co/settings/tokens
    hf_model_id: str = "mistralai/Mistral-7B-Instruct-v0.3"  # free & supported model
    biomistral_model_id: str = "m/biomistral"
    biomistral_base_url: str = "http://localhost:11434"

    # ── Groq (Free & Fast - Recommended) ──────────────────────────
    groq_api_key: str = Field(default="", repr=False)  # from console.groq.com
    groq_model: str = "openai/gpt-oss-120b" # fast & reliable model
    clinical_llm_provider: str = "groq"
    clinical_llm_model: str = "openai/gpt-oss-120b"
    groq_clinical_model: str = "openai/gpt-oss-120b"
    hf_clinical_model_id: str = "aaditya/Llama3-OpenBioLLM-70B"
    cross_encoder_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # â”€â”€ Embeddings (for RAG) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # â”€â”€ Vector Store â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    vector_store_type: str = "faiss"            # "faiss" | "chroma"
    vector_store_path: str = "./rag/vector_store"
    pdf_path: str = "./data/Dietary_Guidelines_ICMR_NIN.pdf"
    #: Documents indexed for retrieval, as "path|title" pairs separated by ";".
    #: The Dietary Guidelines alone could not ground questions about the
    #: requirements themselves (EAR/RDA, protein per kg, energy by activity).
    rag_sources: str = (
        "./data/Dietary_Guidelines_ICMR_NIN.pdf|ICMR-NIN Dietary Guidelines for Indians 2024;"
        "./data/ICMR 2020 nutrient requirements.pdf|ICMR-NIN Nutrient Requirements for Indians 2020"
    )
    #: ~300 tokens. 512 characters (~100 tokens) split sentences and tables
    #: mid-way; much larger chunks would not fit four passages into a
    #: free-tier token budget.
    chunk_size: int = 1200
    chunk_overlap: int = 150
    top_k_retrieval: int = 5
    #: Cross-encoder (ms-marco) logit below which a passage is treated as
    #: irrelevant and not given to the model. Without a floor the top four
    #: were always injected, relevant or not.
    rerank_min_score: float = -4.0

    # â”€â”€ FastAPI Server â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    #: One worker until background jobs, the login throttle and rate limits
    #: live in Redis: each worker keeps its own copy, so with two a client got
    #: twice the budget and a job started on one was "not found" on the other.
    api_workers: int = 1
    #: Per-account limits on paid routes (services/rate_limit.ACTION_LIMITS).
    rate_limits_enabled: bool = True
    log_level: str = "INFO"

    # â”€â”€ LLM Request Settings â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    llm_timeout_seconds: int = 120
    llm_max_retries: int = 3

    # â”€â”€ YouTube Recipe Links â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    youtube_results_per_meal: int = 1

    # ── Messaging (services/messaging.py) ─────────────────────────────
    #: "mock" records messages without sending them; "live" sends WhatsApp
    #: through the Meta Cloud API and SMS through MSG91 with DLT templates.
    communication_provider: str = "mock"
    whatsapp_token: str = Field(default="", repr=False)
    whatsapp_phone_number_id: str = ""
    #: Signs inbound webhooks (X-Hub-Signature-256). Without it the webhook
    #: refuses every request.
    whatsapp_app_secret: str = Field(default="", repr=False)
    whatsapp_verify_token: str = Field(default="", repr=False)
    whatsapp_graph_version: str = "v21.0"
    whatsapp_template_language: str = "en"
    msg91_auth_key: str = Field(default="", repr=False)
    #: TRAI DLT: one registered template id per message kind, as JSON, e.g.
    #: {"meal": "1207...", "otp": "1207..."}. A kind without one is not sent.
    sms_dlt_templates: dict[str, str] = Field(default_factory=dict)
    #: Send saved reminders at their time. Run it in exactly one process.
    reminder_scheduler_enabled: bool = True
    # â”€â”€ Streamlit Frontend â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    backend_url: str = "http://localhost:8000"
    # ── Authentication & Security ─────────────────────────────────
    #: No default. A committed default is a public signing key: anyone who has
    #: read the repo can mint a token for any user, clinicians included.
    #: `require_secure_settings()` refuses to start without a real one.
    jwt_secret_key: str = Field(default="", repr=False)
    jwt_algorithm: str = "HS256"
    # A day, not a fortnight. Revocation (services/token_service) is a denylist
    # and is only as available as the database, so the token's own lifetime is
    # the backstop — it bounds how long a token nobody managed to revoke stays
    # usable. Raise it only with a refresh flow in place.
    jwt_access_token_expire_days: int = 1

    #: Mark the session cookie Secure. Leave false for local HTTP development —
    #: a Secure cookie is simply not sent over plain HTTP — and set it in every
    #: deployment that terminates TLS.
    cookie_secure: bool = False
    #: Trust X-Forwarded-For for rate-limiting identity. Only enable behind a
    #: proxy that overwrites it; a client can otherwise forge its own bucket.
    trust_proxy_headers: bool = False

    # ── Frontend Static Path ──────────────────────────────────────
    frontend_dir: str = "./frontend"

    # ── Demo personas ─────────────────────────────────────────────
    # Seeds fictional patient accounts and mints tokens for them. Fine for a
    # pitch environment; turn it off anywhere real accounts exist.
    # Off by default: /api/demo/activate needs no login, so leaving it on in a
    # deployment hands a session to anyone who finds the URL.
    enable_demo_personas: bool = False

    # ── Deployment environment ────────────────────────────────────
    #: "dev" | "staging" | "prod". Production refuses insecure settings outright.
    app_env: str = "dev"
    #: Lets a developer run locally with a weak JWT secret. Ignored outside dev.
    allow_insecure_dev_secret: bool = False

    # ── CORS ──────────────────────────────────────────────────────
    # Comma-separated origin allowlist. "*" was the old value; with credentials
    # in play that let any site on the internet drive this API using a logged-in
    # user's browser. Set CORS_ALLOW_ORIGINS to your deployed frontend origin.
    #: Origins allowed to call this API *with credentials*. The cookie is only
    #: sent to an origin listed here, so the two-server development setup
    #: (frontend on :8501, API on :8000) needs its origin present or a page
    #: reload silently loses the session. Replace this list in production;
    #: allow_credentials=True means a wildcard is not an option.
    cors_allow_origins: str = (
        "http://localhost:8000,http://127.0.0.1:8000,"
        "http://localhost:8501,http://127.0.0.1:8501"
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]

    # ── Production Readiness ──────────────────────────────────────
    # `storage_path` described a JSON state file that this application has not
    # used since persistence moved to SQLAlchemy; it is removed rather than left
    # as a setting an operator could set and then wonder why nothing changed.
    # Local dev default. Point at PostgreSQL in production, e.g.
    #   DATABASE_URL=postgresql+psycopg://dietitian:secret@db:5432/dietitian
    database_url: str = "sqlite:///./data/dietitian.db"
    db_pool_size: int = 5           # PostgreSQL only
    db_max_overflow: int = 10       # PostgreSQL only
    db_echo: bool = False           # log every SQL statement
    #: Log one line per request with method, path, status and duration.
    enable_request_logging: bool = True
    #: Turns of conversation given to the model as context. Read by
    #: chat_router when it loads history for a prompt.
    max_chat_history_messages: int = 16

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() in {"prod", "production"}

    def jwt_secret_problem(self) -> str | None:
        """Describe why the JWT secret is unsafe, or None when it is acceptable."""
        secret = self.jwt_secret_key or ""
        if not secret:
            return "JWT_SECRET_KEY is not set"
        if len(secret.encode("utf-8")) < 32:
            return "JWT_SECRET_KEY is shorter than 32 bytes"
        lowered = secret.lower()
        if any(marker in lowered for marker in ("change-me", "change_me", "default", "secret-key")):
            return "JWT_SECRET_KEY is a placeholder value"
        return None

    def require_secure_settings(self) -> None:
        """
        Refuse to run with settings that make the deployment exploitable.

        Called at import time by main.py and again when a token is signed or
        verified, so neither `uvicorn backend.main:app` nor a test client can
        sidestep it.
        """
        problem = self.jwt_secret_problem()
        dev_override = (
            self.app_env.strip().lower() == "dev" and self.allow_insecure_dev_secret
        )
        if problem and not dev_override:
            raise RuntimeError(
                f"{problem}. Generate one with "
                "`python -c \"import secrets; print(secrets.token_hex(32))\"` "
                "and set JWT_SECRET_KEY. For throwaway local runs only, "
                "APP_ENV=dev with ALLOW_INSECURE_DEV_SECRET=1 skips this check."
            )
        if self.is_production and self.database_url.startswith("sqlite"):
            raise RuntimeError(
                "SQLite is for development. Set DATABASE_URL to PostgreSQL when APP_ENV=prod "
                "(one writer at a time, no point-in-time recovery, file on the app server)."
            )
        if self.is_production and self.enable_demo_personas:
            raise RuntimeError(
                "ENABLE_DEMO_PERSONAS must be off when APP_ENV=prod: the demo "
                "route issues sessions without a login."
            )

    # â”€â”€ Derived helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @property
    def active_model_name(self) -> str:
        """Returns the active model name based on selected provider."""
        if self.llm_provider == "gemini":
            return self.gemini_model
        elif self.llm_provider == "groq":
            return self.groq_model
        elif self.llm_provider == "huggingface":
            return self.hf_model_id
        elif self.llm_provider == "biomistral":
            return self.biomistral_model_id
        return self.ollama_model

    @property
    def is_groq(self) -> bool:
        return self.llm_provider == "groq"

    @property
    def is_gemini(self) -> bool:
        return self.llm_provider == "gemini"

    @property
    def is_huggingface(self) -> bool:
        return self.llm_provider == "huggingface"

    @property
    def is_ollama(self) -> bool:
        return self.llm_provider == "ollama"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings singleton (loaded once at startup)."""
    return Settings()

