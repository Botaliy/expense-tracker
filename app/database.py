import sqlite3
from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.db_url,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record) -> None:
    """WAL lets pages read while a receipt is being saved; NORMAL is safe with WAL."""
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    # Import models so they're registered on Base.metadata before create_all.
    from app import models  # noqa: F401
    from app.forecast import seed_default_exclusions

    # Seed only a brand-new table, so defaults the user removed stay removed.
    new_exclusions = not inspect(engine).has_table(models.ForecastExclusion.__tablename__)
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()
    _add_missing_indexes()
    if new_exclusions:
        with Session(engine) as db:
            seed_default_exclusions(db)


def _add_missing_columns() -> None:
    """Tiny forward-only migration: add nullable columns new models declare.

    ``create_all`` only creates missing tables, so a column added to a model
    would otherwise never reach an existing database. Only nullable columns are
    handled; anything more involved deserves a real migration tool.
    """
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                if not column.nullable:
                    raise RuntimeError(
                        f"Can't auto-add NOT NULL column {table.name}.{column.name}"
                    )
                col_type = column.type.compile(dialect=engine.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}'))
                for index in table.indexes:
                    if column.name in index.columns:
                        index.create(conn, checkfirst=True)


def _add_missing_indexes() -> None:
    """``create_all`` builds indexes only with a new table; add ones declared later."""
    with engine.begin() as conn:
        # Not checkfirst: SQLAlchemy's SQLite inspector doesn't see expression indexes.
        existing = set(conn.scalars(text("SELECT name FROM sqlite_master WHERE type = 'index'")))
        for table in Base.metadata.sorted_tables:
            for index in table.indexes:
                if index.name not in existing:
                    index.create(conn)
        conn.execute(text("PRAGMA optimize"))
