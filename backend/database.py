"""SQLAlchemy engine, session factory, and declarative base."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Declarative base for all Voice Splitter ORM models."""


def _normalize_database_url(database_url: str) -> str:
    """Normalize PostgreSQL URLs to the psycopg (v3) SQLAlchemy driver."""
    url = database_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def make_engine(database_url: str) -> Engine:
    """Create an engine, enabling SQLite foreign keys when applicable."""
    normalized_url = _normalize_database_url(database_url)
    is_sqlite = normalized_url.startswith("sqlite")
    is_postgres = normalized_url.startswith("postgres")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(
        normalized_url,
        connect_args=connect_args,
        pool_pre_ping=is_postgres,
        future=True,
    )

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def _migrate_existing_tables(engine: Engine) -> None:
    """Add authentication/ownership columns to pre-existing tables.

    ``Base.metadata.create_all`` does not alter existing tables, so existing
    SQLite files and the Supabase PostgreSQL database need these additive
    migrations. Everything is nullable to preserve old rows safely.
    """
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    additions = (
        ("users", "name", "VARCHAR(80)", True),
        ("groups", "owner_user_id", "VARCHAR(36)", True),
        ("members", "user_id", "VARCHAR(36)", True),
        ("expenses", "created_by_user_id", "VARCHAR(36)", True),
        ("expenses", "deleted_at", "TIMESTAMP WITH TIME ZONE", False),
        ("expenses", "tax_paise", "INTEGER NOT NULL DEFAULT 0", False),
        ("expenses", "fee_paise", "INTEGER NOT NULL DEFAULT 0", False),
        ("expenses", "discount_paise", "INTEGER NOT NULL DEFAULT 0", False),
        ("settlement_payments", "upi_ref", "VARCHAR(32)", False),
        ("settlement_payments", "note", "VARCHAR(200)", False),
        ("members", "aliases_json", "TEXT", False),
        ("expenses", "category", "VARCHAR(40) NOT NULL DEFAULT 'Other'", False),
    )
    for table, column, sql_type, create_index in additions:
        if table not in table_names:
            continue
        columns = {item["name"] for item in inspect(engine).get_columns(table)}
        if column in columns:
            continue
        with engine.begin() as connection:
            connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
        if create_index:
            with engine.begin() as connection:
                connection.execute(
                    text(f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})")
                )

    if "users" in table_names:
        from backend.auth import fallback_display_name

        with engine.begin() as connection:
            rows = connection.execute(
                text("SELECT id, email FROM users WHERE name IS NULL OR TRIM(name) = ''")
            ).all()
            for user_id, email in rows:
                connection.execute(
                    text("UPDATE users SET name = :name WHERE id = :id"),
                    {"name": fallback_display_name(email), "id": user_id},
                )


def init_db(engine: Engine) -> None:
    """Create tables if they do not exist and apply additive migrations."""
    # Import models so every table is registered on Base.metadata.
    from backend import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _migrate_existing_tables(engine)


def session_scope(factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    session = factory()
    try:
        yield session
    finally:
        session.close()
