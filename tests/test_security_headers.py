"""
Phase 5.6: security headers, no inline script, production hides docs and
internals, safety triggers are audited.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app
from backend.models.db_models import AuditEvent
from backend.services.database import session_scope

ROOT = Path(__file__).resolve().parent.parent


def test_pages_and_api_carry_security_headers():
    client = TestClient(app)
    for path in ("/", "/privacy.html", "/api"):
        h = client.get(path).headers
        assert h["x-content-type-options"] == "nosniff", path
        assert h["x-frame-options"] == "DENY", path
        assert "frame-ancestors 'none'" in h["content-security-policy"], path
    assert client.get("/api").headers["cache-control"] == "no-store"


def test_csp_allows_no_inline_script():
    csp = TestClient(app).get("/").headers["content-security-policy"]
    script_src = next(d for d in csp.split(";") if d.strip().startswith("script-src"))
    assert "'unsafe-inline'" not in script_src and "'unsafe-eval'" not in script_src


def test_frontend_html_has_no_inline_script_or_handlers():
    # Read the files directly: the CSP above would block these at runtime.
    for page in (ROOT / "frontend").glob("*.html"):
        html = page.read_text(encoding="utf-8")
        for tag in re.findall(r"<script\b[^>]*>", html):
            assert "src=" in tag, f"{page.name}: inline <script> {tag}"
        for body in re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.S):
            assert not body.strip(), f"{page.name}: script body"
        assert not re.search(r"\son[a-z]+\s*=\s*[\"']", html), f"{page.name}: inline event handler"


def test_production_hides_docs_and_health_internals():
    env = {**os.environ,
           "APP_ENV": "production",
           "DATABASE_URL": "postgresql+psycopg://user:pw@127.0.0.1:1/none",
           "JWT_SECRET_KEY": secrets.token_urlsafe(48),
           "ENABLE_DEMO_PERSONAS": "false",
           "ALLOW_INSECURE_DEV_SECRET": "0"}
    probe = (
        "import json; from backend.main import app, health_check; import asyncio;"
        "h = asyncio.run(health_check(probe_llm=False));"
        "print(json.dumps({'docs': app.docs_url, 'openapi': app.openapi_url, 'health': h}))"
    )
    out = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["docs"] is None and result["openapi"] is None
    # The database is unreachable here: health says so, and nothing more.
    assert set(result["health"]) == {"status", "degraded_components"}
    assert "database" in result["health"]["degraded_components"]
    assert "pw" not in json.dumps(result["health"])


def test_red_flags_are_audited_without_the_message():
    client = TestClient(app)
    resp = client.post("/api/auth/signup", json={
        "email": f"sec_{uuid.uuid4().hex[:10]}@example.com", "password": "TestPass123!", "name": "Sec"})
    client.cookies.clear()
    user_id = resp.json()["user"]["id"]
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    client.post("/chat", headers=headers, json={"user_id": user_id, "message": "severe chest pain since an hour"})
    with session_scope() as db:
        events = db.query(AuditEvent).filter(AuditEvent.subject_user_id == user_id,
                                             AuditEvent.action == "safety.red_flag").all()
        assert events and events[0].detail["category"] == "cardiac"
        assert "chest" not in json.dumps(events[0].detail)
