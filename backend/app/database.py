"""SQLAlchemy engine, session factory and FastAPI dependency."""

from collections.abc import Iterator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _sqlite_foreign_keys(dbapi_conn, _record) -> None:
        """SQLite ignores foreign keys by default; enforce them so a deleted row cannot leave orphans behind."""
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from . import models  # noqa: F401 — so the tables register with Base

    Base.metadata.create_all(bind=engine)
    _migrate()


def _migrate() -> None:
    """Small in-place upgrades for databases created by older versions (keeps existing data)."""
    insp = inspect(engine)
    if "questions" in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns("questions")}
        # The fixed, rule-engine error codes per question were removed (categories are now created by the LLM).
        if "target_misconception_codes" in cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE questions DROP COLUMN target_misconception_codes"))
        # Column of an older version that is no longer used.
        if "bank_key" in cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE questions DROP COLUMN bank_key"))
    if "assessments" in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns("assessments")}
        if "learning_objective" in cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE assessments DROP COLUMN learning_objective"))
