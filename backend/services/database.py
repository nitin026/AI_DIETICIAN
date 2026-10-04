"""
services/database.py
SQLAlchemy engine/session setup that works on SQLite locally and PostgreSQL in
production, from the same DATABASE_URL.

    DATABASE_URL=sqlite:///./data/dietitian.db                   # dev default
    DATABASE_URL=postgresql+psycopg://user:pw@host:5432/dietitian  # production

Why this file changed
---------------------
`check_same_thread=False` was applied unconditionally and is *only* a SQLite
option — it tells SQLite to stop refusing connections used from a thread other
than the one that opened them. FastAPI runs sync DB work in a threadpool, so the
flag is needed there, but it is not a fix for concurrency: SQLite still takes a
whole-database write lock, so two users saving at once will hit
"database is locked". WAL mode plus a busy timeout (set below) makes that far
less likely for a local prototype; PostgreSQL removes the problem entirely and
is what you want the moment more than one person uses the app.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from loguru import logger
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, declarative_base, scoped_session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config import get_settings

settings = get_settings()


# ── URL normalisation ─────────────────────────────────────────────────────────

def normalize_database_url(raw_url: str) -> str:
    """
    Accept the URL shapes hosting providers hand out and return one SQLAlchemy
    understands.

    Heroku/Render/Railway still emit `postgres://…`, which SQLAlchemy 2.x
    rejects. We also pin an explicit driver so the choice isn't implicit.
    """
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        # psycopg 3 is the maintained driver; fall back to psycopg2 if that's
        # what is actually installed.
        try:
            import psycopg  # noqa: F401
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        except ImportError:
            url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


DATABASE_URL = normalize_database_url(settings.database_url)
_url = make_url(DATABASE_URL)
IS_SQLITE = _url.get_backend_name() == "sqlite"
IS_POSTGRES = _url.get_backend_name() == "postgresql"


# ── Engine construction ───────────────────────────────────────────────────────

def _sqlite_engine_kwargs(url) -> dict[str, Any]:
    """
    check_same_thread=False lets FastAPI's threadpool reuse connections.
    A 30s busy timeout means a blocked writer waits instead of failing instantly.
    An in-memory URL additionally needs StaticPool, or every connection would get
    its own empty database.
    """
    database = url.database or ""
    in_memory = database in {"", ":memory:"}

    kwargs: dict[str, Any] = {
        "connect_args": {"check_same_thread": False, "timeout": 30},
    }
    if in_memory:
        kwargs["poolclass"] = StaticPool
    else:
        target = Path(database)
        if not target.is_absolute():
            target = Path.cwd() / target
        target.parent.mkdir(parents=True, exist_ok=True)
    return kwargs


def _postgres_engine_kwargs() -> dict[str, Any]:
    """
    A real connection pool, plus pre-ping so connections killed by a proxy or an
    idle timeout are discarded rather than handed to a request.
    """
    return {
        "pool_pre_ping": True,
        "pool_size": int(getattr(settings, "db_pool_size", 5) or 5),
        "max_overflow": int(getattr(settings, "db_max_overflow", 10) or 10),
        "pool_recycle": 1800,        # recycle before most managed PG idle limits
        "pool_timeout": 30,
        "connect_args": {
            "application_name": "ai-dietitian",
            "connect_timeout": 10,
        },
    }


def build_engine(url: str = DATABASE_URL, **overrides: Any) -> Engine:
    """Create an Engine configured for whichever backend `url` points at."""
    parsed = make_url(url)
    backend = parsed.get_backend_name()
    if backend == "sqlite":
        kwargs = _sqlite_engine_kwargs(parsed)
    elif backend == "postgresql":
        kwargs = _postgres_engine_kwargs()
    else:                                    # MySQL and friends: sane defaults
        kwargs = {"pool_pre_ping": True}

    kwargs.update(overrides)
    kwargs.setdefault("future", True)
    kwargs.setdefault("echo", bool(getattr(settings, "db_echo", False)))

    new_engine = create_engine(url, **kwargs)
    if backend == "sqlite":
        _attach_sqlite_pragmas(new_engine)
    return new_engine


def _attach_sqlite_pragmas(target: Engine) -> None:
    """
    WAL lets readers work while a write is in flight — the single biggest
    concurrency win available to SQLite. NORMAL sync keeps writes fast without
    risking corruption under WAL, and busy_timeout makes a blocked writer wait
    rather than raise "database is locked" instantly.
    """

    @event.listens_for(target, "connect")
    def _set_pragmas(dbapi_connection, _record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()


engine = build_engine()


SessionLocal = scoped_session(
    sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        future=True,
    )
)

Base = declarative_base()


# ── Session helpers ───────────────────────────────────────────────────────────

@contextmanager
def session_scope() -> Iterator[Session]:
    """
    Transactional scope: commits on success, rolls back on error, always closes.

        with session_scope() as db:
            db.add(Profile(...))
    """
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        SessionLocal.remove()


def get_db() -> Iterator[Session]:
    """FastAPI dependency: `db: Session = Depends(get_db)`."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        SessionLocal.remove()


# ── Schema bootstrap ──────────────────────────────────────────────────────────

def _alembic_is_managing() -> bool:
    """True once `alembic upgrade head` has stamped this database."""
    try:
        with engine.connect() as conn:
            return conn.dialect.has_table(conn, "alembic_version")
    except Exception:
        return False


#: Columns added after the first release, as {table: {column: DDL type + default}}.
#: create_all only creates *missing tables* — it will not add a column to a table
#: that already exists, so a dev database created before a column was introduced
#: stays silently out of date until the first query against it fails. These are
#: replayed additively on SQLite startup. Production goes through Alembic.
_SQLITE_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "users": {
        "role": "VARCHAR(32) NOT NULL DEFAULT 'patient'",
        # Phase 5 (migration 0002_phase5).
        "registration_number": "VARCHAR(64)",
        "registration_council": "VARCHAR(80)",
        "registration_verified": "BOOLEAN NOT NULL DEFAULT 0",
        "timezone": "VARCHAR(40) NOT NULL DEFAULT 'Asia/Kolkata'",
        "sessions_valid_after": "DATETIME",
        # Phase 5.9 (migration 0004). SQLite cannot add a UNIQUE column with
        # ALTER TABLE; uniqueness on old dev databases comes from migrations.
        "phone": "VARCHAR(16)",
        "phone_verified_at": "DATETIME",
        "phone_pending": "VARCHAR(16)",
        "phone_otp_hash": "VARCHAR(128)",
        "phone_otp_expires_at": "DATETIME",
        "phone_otp_attempts": "INTEGER NOT NULL DEFAULT 0",
    },
}

#: Tables added after release. create_all() builds them, but only for a database
#: it can see; this list exists so the intent is written down next to the
#: columns rather than being implicit in the model imports.
_POST_RELEASE_TABLES = (
    "revoked_tokens", "consents", "clinics", "clinic_memberships", "care_team",
    "observations", "audit_events",
)


def _apply_sqlite_additive_columns() -> None:
    """Add any missing post-release columns to an existing SQLite database."""
    with engine.begin() as conn:
        for table, columns in _SQLITE_ADDITIVE_COLUMNS.items():
            if not conn.dialect.has_table(conn, table):
                continue                      # create_all will build it correctly
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            for column, ddl in columns.items():
                if column in existing:
                    continue
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
                logger.info("Added missing column {}.{} to the local database.", table, column)


def init_db(force_create_all: bool = False) -> None:
    """
    Bring the schema up on startup.

    On SQLite (dev) we keep create_all so a fresh clone just works. Once Alembic
    is in play — or on any non-SQLite backend — create_all is skipped, because it
    silently ignores column changes and would leave your migrations lying about
    the real schema. Run `alembic upgrade head` in your deploy step instead.
    """
    from backend.models import db_models  # noqa: F401  (registers the mappers)

    safe_url = _url.render_as_string(hide_password=True)

    if _alembic_is_managing() and not force_create_all:
        logger.info(f"Database schema is Alembic-managed ({safe_url}); skipping create_all.")
        return

    if IS_SQLITE or force_create_all:
        Base.metadata.create_all(bind=engine)
        if IS_SQLITE:
            _apply_sqlite_additive_columns()
        logger.info(f"Database ready ({safe_url}) — tables ensured via create_all.")
        return

    logger.warning(
        f"Database {safe_url} has no alembic_version table. "
        "Run `alembic upgrade head` before serving traffic; not creating tables automatically."
    )


def healthcheck() -> dict[str, Any]:
    """Cheap liveness probe for /health."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"database": "ok", "backend": _url.get_backend_name()}
    except Exception as exc:  # noqa: BLE001
        # The raw error can carry the host, user and database name; it goes to
        # the log, and /health says only that the database is unreachable.
        logger.error("Database health check failed: {}", exc)
        return {"database": "error", "backend": _url.get_backend_name(), "detail": type(exc).__name__}
