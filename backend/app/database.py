from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def ensure_schema_columns(target_engine=None) -> None:
    """Lightweight idempotent SQLite column migrations for existing/restored databases."""
    eng = target_engine or engine
    migrations = {
        "categories": [
            ("is_active", "BOOLEAN NOT NULL DEFAULT 1"),
        ],
        "assets": [
            ("strategy", "VARCHAR(40) NOT NULL DEFAULT 'long_term'"),
            ("institution", "VARCHAR(60)"),
            ("is_archived", "BOOLEAN NOT NULL DEFAULT 0"),
        ],
        "asset_trades": [
            ("linked_tx_id", "INTEGER"),
            ("fx_rate", "FLOAT"),
            ("exit_tag", "VARCHAR(40)"),
        ],
        "loan_payments": [
            ("principal_tx_id", "INTEGER"),
        ],
    }
    with eng.begin() as conn:
        for table_name, col_defs in migrations.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            }
            if not existing:
                continue
            for col_name, col_sql in col_defs:
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_sql}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
