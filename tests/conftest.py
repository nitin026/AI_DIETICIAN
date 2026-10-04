"""
tests/conftest.py

`TestClient(app)` only runs the FastAPI lifespan when used as a context manager,
so the suite never triggered `init_db()`. Tests passed only because a previous
`uvicorn` run had left a migrated database on disk — which meant a newly added
column broke the suite on a clean checkout while the application itself was fine.

Bring the schema up once per session instead. This is cheap (no vector store, no
model download) and makes the suite independent of whatever happens to be sitting
in ./data.
"""
from __future__ import annotations

import os
import secrets
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Isolate the suite before anything imports backend.config. Settings are cached
# and the engine is built at import time, so this has to happen here, at module
# level, not in a fixture. Environment variables beat .env in pydantic-settings.
#
# DATABASE_URL: the suite used to write into ./data/dietitian.db. After a few
# hundred runs that file held ~800 fixture accounts, 26 of them clinicians with
# a password printed in this file -- working logins if the file ever shipped.
_TEST_DB_DIR = tempfile.mkdtemp(prefix="dietitian-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TEST_DB_DIR, 'test.db').as_posix()}"
# A per-run signing key: the app now refuses placeholder secrets.
os.environ["JWT_SECRET_KEY"] = secrets.token_hex(32)
os.environ["APP_ENV"] = "dev"
# The demo routes are off by default; the suite exercises them deliberately.
os.environ.setdefault("ENABLE_DEMO_PERSONAS", "true")
# The suite signs up hundreds of accounts from one address; the limits have
# their own tests (tests/test_rate_limits.py), which switch them back on.
os.environ.setdefault("RATE_LIMITS_ENABLED", "false")
# No background reminder sends while tests run; tests call run_once directly.
os.environ.setdefault("REMINDER_SCHEDULER_ENABLED", "false")


@pytest.fixture(scope="session", autouse=True)
def _initialise_schema():
    from backend.services.database import init_db

    init_db()


@pytest.fixture
def auth_user():
    """
    Register a throwaway user and return (user_id, headers).

    Endpoints carrying clinical data now require a real signed token, so tests
    must authenticate the way the frontend does.
    """
    import uuid

    from fastapi.testclient import TestClient

    from backend.main import app

    def _make(client: TestClient | None = None) -> tuple[str, dict]:
        client = client or TestClient(app)
        email = f"fixture_{uuid.uuid4().hex[:10]}@example.com"
        resp = client.post(
            "/api/auth/signup",
            json={"email": email, "password": "TestPass123!", "name": "Fixture User"},
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        # Signup also sets the HttpOnly session cookie (audit item 18) and
        # TestClient keeps it. Cleared so that a test asserting 401 is really
        # testing the header it passed, not a cookie it forgot it had.
        client.cookies.clear()
        return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}

    return _make
