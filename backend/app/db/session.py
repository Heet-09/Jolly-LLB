from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import get_settings

engine = create_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# BigInteger PKs don't autoincrement on SQLite (used in tests); fall back to Integer there.
from sqlalchemy import BigInteger, Integer  # noqa: E402

BigIntPK = BigInteger().with_variant(Integer, "sqlite")


# create_all() never alters existing tables, so columns added after first deploy are
# applied here. Names are constants (never user input), so the f-string DDL is safe.
_ADDED_COLUMNS = {
    "conversations": [("title", "VARCHAR(255)")],
    "messages": [("sources", "TEXT")],
    "documents": [("content_hash", "VARCHAR(64)")],
    "users": [("is_admin", "BOOLEAN NOT NULL DEFAULT 0")],
}


def ensure_columns() -> None:
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            existing = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in columns:
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
