"""Tests for env-file loading and database engine configuration."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect

from backend import config, database
from backend.config import Settings
from backend.database import init_db, make_engine


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "DATABASE_URL",
        "GROQ_API_KEY",
        "GROQ_WHISPER_MODEL",
        "GROQ_BASE_URL",
        "WHISPER_LANGUAGE",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "EXTRACTOR_API_KEY",
        "EXTRACTOR_BASE_URL",
        "EXTRACTOR_MODEL",
        "VOICE_EXTRACTOR_MODE",
        "SUPABASE_URL",
        "SUPABASE_SERVICE_ROLE_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_settings_resolve_backend_env_file_from_repository_root():
    assert config.REPO_ROOT == Path(__file__).resolve().parents[2]
    assert config.BACKEND_ENV_FILE == config.REPO_ROOT / "env" / ".env.backend"


def test_settings_from_env_loads_file_regardless_of_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _clear_env(monkeypatch)
    env_file = tmp_path / "custom.backend.env"
    env_file.write_text(
        "\n".join(
            [
                "# comment",
                "DATABASE_URL=postgresql+psycopg://user:pass@host:5432/postgres?sslmode=require",
                "GROQ_API_KEY=groq-file-key",
                "EXTRACTOR_API_KEY=extractor-file-key",
                "EXTRACTOR_BASE_URL=https://api.groq.com/openai/v1",
                "EXTRACTOR_MODEL=openai/gpt-oss-120b",
                "VOICE_EXTRACTOR_MODE=llm",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "BACKEND_ENV_FILE", env_file)
    monkeypatch.chdir(tmp_path)

    settings = Settings.from_env()

    assert settings.database_url == (
        "postgresql+psycopg://user:pass@host:5432/postgres?sslmode=require"
    )
    assert settings.groq_api_key == "groq-file-key"
    assert settings.extractor_api_key == "extractor-file-key"
    assert settings.extractor_base_url == "https://api.groq.com/openai/v1"
    assert settings.extractor_model == "openai/gpt-oss-120b"
    assert settings.extractor_mode == "llm"


def test_process_env_overrides_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _clear_env(monkeypatch)
    env_file = tmp_path / ".env.backend"
    env_file.write_text(
        "DATABASE_URL=postgresql://file-host/db\nGROQ_API_KEY=file-key\nVOICE_EXTRACTOR_MODE=llm\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "BACKEND_ENV_FILE", env_file)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./override.db")
    monkeypatch.setenv("GROQ_API_KEY", "process-key")
    monkeypatch.setenv("VOICE_EXTRACTOR_MODE", "mock")

    settings = Settings.from_env()

    assert settings.database_url == "sqlite:///./override.db"
    assert settings.groq_api_key == "process-key"
    assert settings.extractor_mode == "mock"


def test_blank_env_file_values_fall_back_to_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _clear_env(monkeypatch)
    env_file = tmp_path / ".env.backend"
    env_file.write_text("DATABASE_URL=\nVOICE_EXTRACTOR_MODE=\n", encoding="utf-8")
    monkeypatch.setattr(config, "BACKEND_ENV_FILE", env_file)

    settings = Settings.from_env()

    assert settings.database_url == "sqlite:///./voice_splitter.db"
    assert settings.extractor_mode == "auto"


def test_make_engine_normalizes_postgres_urls_and_enables_pre_ping(monkeypatch):
    real_create_engine = database.create_engine
    captured: list[tuple[str, dict]] = []

    def spy(url: str, **kwargs):
        captured.append((url, kwargs))
        return real_create_engine(url, **kwargs)

    monkeypatch.setattr(database, "create_engine", spy)

    for raw_url in (
        "postgres://user:pass@host:5432/postgres?sslmode=require",
        "postgresql://user:pass@host:5432/postgres?sslmode=require",
        "postgresql+psycopg://user:pass@host:5432/postgres?sslmode=require",
    ):
        engine = make_engine(raw_url)
        try:
            assert engine.url.drivername == "postgresql+psycopg"
            assert engine.pool._pre_ping is True
        finally:
            engine.dispose()

    assert [url for url, _ in captured] == [
        "postgresql+psycopg://user:pass@host:5432/postgres?sslmode=require"
    ] * 3
    assert all(kwargs["connect_args"] == {} for _, kwargs in captured)
    assert all(kwargs["pool_pre_ping"] is True for _, kwargs in captured)


def test_make_engine_sqlite_keeps_check_same_thread_and_foreign_keys(monkeypatch):
    real_create_engine = database.create_engine
    captured: list[tuple[str, dict]] = []

    def spy(url: str, **kwargs):
        captured.append((url, kwargs))
        return real_create_engine(url, **kwargs)

    monkeypatch.setattr(database, "create_engine", spy)
    engine = make_engine("sqlite:///:memory:")
    try:
        assert engine.dialect.name == "sqlite"
        assert captured == [
            (
                "sqlite:///:memory:",
                {
                    "connect_args": {"check_same_thread": False},
                    "pool_pre_ping": False,
                    "future": True,
                },
            )
        ]
        with engine.connect() as connection:
            foreign_keys = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
            assert foreign_keys == 1
    finally:
        engine.dispose()


def test_init_db_creates_all_tables(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'init.db'}")
    try:
        init_db(engine)
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert tables == {
        "users",
        "sessions",
        "groups",
        "group_memberships",
        "members",
        "expenses",
        "expense_items",
        "idempotency_keys",
        "audit_logs",
        "settlement_payments",
        "expense_payers",
    }


def test_init_db_adds_ownership_columns_to_existing_tables(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'old.db'}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, email VARCHAR(254) NOT NULL, password_hash TEXT NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, password_hash) VALUES ('u1', 'legacy.user@example.com', 'hash')"
            )
            connection.exec_driver_sql(
                "CREATE TABLE groups (id VARCHAR(36) PRIMARY KEY, name VARCHAR(120) NOT NULL)"
            )
            connection.exec_driver_sql(
                "CREATE TABLE members (id VARCHAR(36) PRIMARY KEY, group_id VARCHAR(36) NOT NULL, name VARCHAR(80) NOT NULL, name_key VARCHAR(80) NOT NULL, sort_order INTEGER NOT NULL)"
            )
            connection.exec_driver_sql(
                "CREATE TABLE expenses (id VARCHAR(36) PRIMARY KEY, group_id VARCHAR(36) NOT NULL)"
            )
        init_db(engine)
        inspector = inspect(engine)
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        group_columns = {column["name"] for column in inspector.get_columns("groups")}
        member_columns = {column["name"] for column in inspector.get_columns("members")}
        expense_columns = {column["name"] for column in inspector.get_columns("expenses")}
        with engine.connect() as connection:
            name = connection.exec_driver_sql(
                "SELECT name FROM users WHERE id = 'u1'"
            ).scalar_one()
    finally:
        engine.dispose()

    assert "name" in user_columns
    assert name == "Legacy User"
    assert "owner_user_id" in group_columns
    assert "user_id" in member_columns
    assert {"created_by_user_id", "deleted_at"} <= expense_columns
    assert "settlement_payments" in inspector.get_table_names()
