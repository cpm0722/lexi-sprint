"""Pytest fixtures providing isolated SQLite database and offline test settings."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.config.settings import get_settings
from backend.db.database import init_db, reset_database_engine


@pytest.fixture(autouse=True)
async def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Configure an isolated SQLite database per test without live API calls."""
    db_file = tmp_path / "test_lexisprint.db"
    db_url = f"sqlite+aiosqlite:///{db_file}"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "false")
    monkeypatch.setenv("OTEL_EXPORTER_TYPE", "none")

    get_settings.cache_clear()
    reset_database_engine(db_url)
    await init_db()
    yield db_file
    get_settings.cache_clear()
    reset_database_engine(None)
    os.environ.pop("DATABASE_URL", None)
