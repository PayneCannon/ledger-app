import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import Base, get_db
from app.main import app
from app.models import Account, Category
from app.services import text_parser


@pytest.fixture()
def db_session() -> Session:
    """Provide a fresh isolated in-memory SQLite session for each test."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()
    text_parser._VOCAB_CACHE["loaded"] = False
    text_parser._VOCAB_CACHE["token_to_cat"] = {}
    text_parser._VOCAB_CACHE["count"] = 0
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def seeded_db(db_session: Session) -> Session:
    """Seed basic accounts and categories into an isolated in-memory database."""
    accounts = [
        Account(name="現金", account_type="cash", currency="TWD", opening_balance=10000.0, sort_order=10),
        Account(name="玉山銀行", account_type="bank", currency="TWD", opening_balance=50000.0, sort_order=20),
        Account(name="聯邦國旅卡", account_type="credit_card", currency="TWD", opening_balance=0.0, sort_order=30),
        Account(name="美金現金口袋", account_type="cash", currency="USD", opening_balance=100.0, sort_order=40),
    ]
    categories = [
        Category(parent_name="食品酒水", name="早午晚餐", tx_type="expense", is_advance_related=False),
        Category(parent_name="居家物業", name="日常用品", tx_type="expense", is_advance_related=False),
        Category(parent_name="其他雜項", name="其他支出", tx_type="expense", is_advance_related=False),
        Category(parent_name="職業收入", name="鐘點收入", tx_type="income", is_advance_related=False),
        Category(parent_name="其他收入", name="意外收入", tx_type="income", is_advance_related=False),
    ]
    db_session.add_all(accounts + categories)
    db_session.commit()
    return db_session


@pytest.fixture()
def client(seeded_db: Session) -> TestClient:
    """TestClient bound to the isolated in-memory DB without triggering background tasks."""
    def _override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app, base_url="http://127.0.0.1:8000")
    finally:
        app.dependency_overrides.clear()
