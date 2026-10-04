"""
Phase 5.1: migrations build the schema the models describe, from nothing.

There was no baseline: `alembic upgrade head` on an empty database failed,
and the hand-written docs/database_migration.sql contradicted the models.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _alembic(*args: str, db: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db.as_posix()}"}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True)


def test_upgrade_from_empty_matches_the_models(tmp_path):
    db = tmp_path / "fresh.sqlite"
    up = _alembic("upgrade", "head", db=db)
    assert up.returncode == 0, up.stderr
    check = _alembic("check", db=db)
    assert check.returncode == 0, check.stdout + check.stderr


def test_downgrade_to_base_and_back(tmp_path):
    db = tmp_path / "cycle.sqlite"
    for args in (("upgrade", "head"), ("downgrade", "base"), ("upgrade", "head")):
        result = _alembic(*args, db=db)
        assert result.returncode == 0, (args, result.stderr)


def test_production_refuses_sqlite():
    import pytest
    from backend.config import Settings

    settings = Settings(_env_file=None, jwt_secret_key="9f2c" * 16, app_env="prod",
                        enable_demo_personas=False, database_url="sqlite:///./data/x.db")
    with pytest.raises(RuntimeError, match="SQLite"):
        settings.require_secure_settings()
