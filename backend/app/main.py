import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import BASE_DIR
from app.database import Base, SessionLocal, engine
from app.routers import accounts, analytics, advances, invoices, sync, system, transactions, wealth
from app.services.invoice_lottery import check_and_notify_latest_draw
from app.services.ledger import ensure_default_baseline_date
from app.services.telegram_sync import get_sync_config, sync_from_gas

logger = logging.getLogger("ledger.background")

MUTATING_METHODS = {"POST", "PUT", "DELETE", "PATCH"}
CSRF_HEADER_NAME = "X-Ledger-Client"
CSRF_HEADER_VALUE = "1"


def _ensure_schema_columns():
    """Lightweight idempotent SQLite column migrations for existing databases."""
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
    with engine.begin() as conn:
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


async def _background_sync_loop():
    """Optionally sync on startup and periodically while the local app is open, plus check invoice draws."""
    await asyncio.sleep(2)
    first_run = True
    while True:
        interval = 0
        try:
            with SessionLocal() as db:
                cfg = get_sync_config(db, mask_secrets=False)
                interval = int(cfg.get("auto_sync_interval_sec") or 0)
                configured = bool(cfg.get("gas_webhook_url") and cfg.get("gas_sync_secret") and cfg.get("tg_user_id"))
                should_run = configured and (
                    (first_run and cfg.get("auto_sync_on_startup")) or (not first_run and interval >= 15)
                )
                if should_run:
                    await asyncio.to_thread(sync_from_gas, db)
        except Exception:
            # Never crash server on offline boot or transient GAS hiccup
            logger.exception("背景 GAS 同步執行失敗")

        try:
            with SessionLocal() as db:
                await asyncio.to_thread(check_and_notify_latest_draw, db)
        except Exception:
            # Never crash server if MOF RSS or Telegram is temporarily unreachable
            logger.exception("背景發票對獎檢查失敗")

        first_run = False
        await asyncio.sleep(max(interval, 60) if interval >= 15 else 60)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _ensure_schema_columns()
    with SessionLocal() as db:
        ensure_default_baseline_date(db)
    sync_task = asyncio.create_task(_background_sync_loop())
    try:
        yield
    finally:
        sync_task.cancel()


app = FastAPI(
    title="個人本地記帳與資產視覺化系統 API",
    version="2.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def enforce_csrf_header(request: Request, call_next):
    if request.method in MUTATING_METHODS:
        if request.headers.get(CSRF_HEADER_NAME) != CSRF_HEADER_VALUE:
            return JSONResponse(
                status_code=403,
                content={"detail": f"Missing or invalid {CSRF_HEADER_NAME} header"},
            )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["Content-Type", CSRF_HEADER_NAME],
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost"],
)

app.include_router(analytics.router)
app.include_router(accounts.router)
app.include_router(transactions.router)
app.include_router(advances.router)
app.include_router(invoices.router)
app.include_router(sync.router)
app.include_router(wealth.router)
app.include_router(system.router)

FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
FRONTEND_DIST_RESOLVED = FRONTEND_DIST.resolve()
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API endpoint not found")
    dist_root = FRONTEND_DIST.resolve()
    if not dist_root.is_dir():
        raise HTTPException(status_code=404, detail="Frontend bundle not found")
    try:
        target = (dist_root / full_path).resolve()
    except (ValueError, OSError):
        raise HTTPException(status_code=404, detail="Not found")
    if not target.is_relative_to(dist_root):
        raise HTTPException(status_code=404, detail="Not found")
    if target.is_file():
        return FileResponse(str(target))
    index_file = dist_root / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(str(index_file))
