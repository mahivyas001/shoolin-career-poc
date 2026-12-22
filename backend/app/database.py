from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine():
    settings = get_settings()
    url = settings.database_url
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True, future=True)


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def run_safe_migrations(target_engine=None) -> None:
    """Safely add new columns to existing tables without dropping or wiping data."""
    eng = target_engine or engine
    if eng.dialect.name == "postgresql":
        stmts = [
            "ALTER TABLE files ADD COLUMN IF NOT EXISTS candidate_id VARCHAR(36) REFERENCES candidates(id)",
            "ALTER TABLE files ADD COLUMN IF NOT EXISTS mime_type VARCHAR(120) NOT NULL DEFAULT 'application/pdf'",
            "ALTER TABLE files ADD COLUMN IF NOT EXISTS storage_path VARCHAR(500) NOT NULL DEFAULT ''",
            "ALTER TABLE files ADD COLUMN IF NOT EXISTS file_status VARCHAR(30) NOT NULL DEFAULT 'active'",
            "ALTER TABLE files ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(128) UNIQUE",
            "UPDATE files SET file_status = 'deleted' WHERE is_deleted = TRUE AND file_status = 'active'",
        ]
        with eng.begin() as conn:
            for stmt in stmts:
                conn.execute(text(stmt))
