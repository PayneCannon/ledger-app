import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import BACKUP_DIR, BASE_DIR, DB_PATH
from app.database import Base, engine, ensure_schema_columns, get_db
from app.models import Account, AdvanceItem, AppSetting, Category, Transaction
from app.schemas import CategoryCreate, CategoryUpdate, SettingUpdate
from app.services import text_parser
from app.services.importer import import_suishouji_file
from app.services.ledger import get_baseline_date

router = APIRouter(prefix="/api", tags=["system"])

SQLITE_MAGIC = b"SQLite format 3\x00"
MAX_RESTORE_BYTES = 200 * 1024 * 1024  # 200 MB
REQUIRED_LEDGER_TABLES = {"accounts", "categories", "transactions"}


@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    tx_count = db.scalar(select(func.count(Transaction.id))) or 0
    acc_count = db.scalar(select(func.count(Account.id))) or 0
    cat_count = db.scalar(select(func.count(Category.id))) or 0
    open_adv = (
        db.scalar(
            select(func.count(AdvanceItem.id)).where(AdvanceItem.status.in_(["open", "partial"]))
        )
        or 0
    )
    return {
        "status": "ok",
        "db_path": str(DB_PATH),
        "transactions": tx_count,
        "accounts": acc_count,
        "categories": cat_count,
        "open_advances": open_adv,
    }


@router.get("/categories")
def list_categories(db: Session = Depends(get_db)):
    cats = list(
        db.scalars(
            select(Category).order_by(Category.tx_type.asc(), Category.parent_name.asc(), Category.name.asc())
        ).all()
    )
    count_rows = db.execute(
        select(Transaction.category_id, func.count(Transaction.id))
        .where(Transaction.category_id.is_not(None))
        .group_by(Transaction.category_id)
    ).all()
    tx_counts = {cid: int(cnt) for cid, cnt in count_rows}
    return {
        "items": [
            {
                "id": c.id,
                "parent_name": c.parent_name,
                "name": c.name,
                "tx_type": c.tx_type,
                "is_advance_related": c.is_advance_related,
                "is_active": bool(c.is_active),
                "tx_count": tx_counts.get(c.id, 0),
            }
            for c in cats
        ]
    }


@router.post("/categories")
def create_category(payload: CategoryCreate, db: Session = Depends(get_db)):
    parent_name = payload.parent_name.strip()
    name = payload.name.strip()
    if not parent_name or not name:
        raise HTTPException(status_code=400, detail="主分類與子分類名稱皆不可為空")
    if payload.tx_type not in ("expense", "income"):
        raise HTTPException(status_code=400, detail="分類類型僅支援 expense 或 income")
    exists = db.scalar(
        select(Category).where(
            Category.parent_name == parent_name,
            Category.name == name,
            Category.tx_type == payload.tx_type,
        )
    )
    if exists:
        raise HTTPException(status_code=400, detail="分類已存在")
    cat = Category(
        parent_name=parent_name,
        name=name,
        tx_type=payload.tx_type,
        is_advance_related=payload.is_advance_related,
        is_active=payload.is_active,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return {
        "id": cat.id,
        "parent_name": cat.parent_name,
        "name": cat.name,
        "tx_type": cat.tx_type,
        "is_advance_related": cat.is_advance_related,
        "is_active": bool(cat.is_active),
        "tx_count": 0,
    }


@router.put("/categories/{category_id}")
def update_category(category_id: int, payload: CategoryUpdate, db: Session = Depends(get_db)):
    cat = db.get(Category, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="找不到分類")
    data = payload.model_dump(exclude_unset=True)
    new_parent = data["parent_name"].strip() if "parent_name" in data and data["parent_name"] is not None else cat.parent_name
    new_name = data["name"].strip() if "name" in data and data["name"] is not None else cat.name
    new_type = data["tx_type"] if "tx_type" in data and data["tx_type"] is not None else cat.tx_type

    if not new_parent or not new_name:
        raise HTTPException(status_code=400, detail="主分類與子分類名稱皆不可為空")
    if new_type not in ("expense", "income"):
        raise HTTPException(status_code=400, detail="分類類型僅支援 expense 或 income")

    dup = db.scalar(
        select(Category).where(
            Category.id != category_id,
            Category.parent_name == new_parent,
            Category.name == new_name,
            Category.tx_type == new_type,
        )
    )
    if dup:
        raise HTTPException(status_code=400, detail="同類型下已存在相同的主分類／子分類名稱")

    cat.parent_name = new_parent
    cat.name = new_name
    cat.tx_type = new_type
    if "is_advance_related" in data and data["is_advance_related"] is not None:
        cat.is_advance_related = bool(data["is_advance_related"])
    if "is_active" in data and data["is_active"] is not None:
        cat.is_active = bool(data["is_active"])

    db.commit()
    db.refresh(cat)
    tx_count = db.scalar(select(func.count(Transaction.id)).where(Transaction.category_id == cat.id)) or 0
    return {
        "id": cat.id,
        "parent_name": cat.parent_name,
        "name": cat.name,
        "tx_type": cat.tx_type,
        "is_advance_related": cat.is_advance_related,
        "is_active": bool(cat.is_active),
        "tx_count": int(tx_count),
    }


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return {"baseline_date": get_baseline_date(db).isoformat()}


@router.put("/settings")
def update_settings(payload: SettingUpdate, db: Session = Depends(get_db)):
    if payload.baseline_date:
        setting = db.get(AppSetting, "baseline_date")
        if setting is None:
            setting = AppSetting(key="baseline_date", value=payload.baseline_date.isoformat())
            db.add(setting)
        else:
            setting.value = payload.baseline_date.isoformat()
        db.commit()
    return {"baseline_date": get_baseline_date(db).isoformat()}


@router.get("/import/template")
def download_import_template(fmt: str = Query(default="xlsx")):
    fmt_clean = (fmt or "xlsx").strip().lower()
    if fmt_clean not in ("xlsx", "csv"):
        raise HTTPException(status_code=400, detail="範本格式僅支援 xlsx 或 csv")
    filename = f"import_template.{fmt_clean}"
    template_path = BASE_DIR / "examples" / filename
    if not template_path.is_file():
        raise HTTPException(status_code=404, detail=f"找不到範本檔案：{filename}")
    media_type = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if fmt_clean == "xlsx"
        else "text/csv; charset=utf-8"
    )
    return FileResponse(str(template_path), filename=filename, media_type=media_type)


@router.post("/import/suishouji")
async def upload_suishouji(file: UploadFile = File(...), db: Session = Depends(get_db)):
    suffix = Path(file.filename or "upload.xlsx").suffix.lower()
    if suffix not in (".xlsx", ".xlsm", ".csv"):
        raise HTTPException(status_code=400, detail="僅支援 .xlsx 或 .csv 檔案")

    content = await file.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        stats = import_suishouji_file(db, tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return stats


@router.post("/system/backup")
def create_db_backup():
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="找不到資料庫檔案")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"ledger_{ts}.db"

    src_conn = sqlite3.connect(str(DB_PATH))
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    return {
        "backup_file": str(dest),
        "filename": dest.name,
        "size_bytes": dest.stat().st_size,
    }


@router.post("/system/restore")
async def restore_db_backup(file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw_name = Path(file.filename or "backup.db").name
    suffix = Path(raw_name).suffix.lower()
    if suffix not in (".db", ".sqlite", ".sqlite3"):
        raise HTTPException(status_code=400, detail="僅支援還原 .db / .sqlite / .sqlite3 備份檔案")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="上傳的備份檔案為空")
    if len(content) > MAX_RESTORE_BYTES:
        raise HTTPException(status_code=400, detail="備份檔案超過 200 MB 上限")
    if not content.startswith(SQLITE_MAGIC):
        raise HTTPException(status_code=400, detail="檔案格式錯誤，並非有效的 SQLite 資料庫檔案")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        # 1. Validate SQLite integrity and required ledger schema before touching live DB
        try:
            check_conn = sqlite3.connect(str(tmp_path))
            try:
                integrity = check_conn.execute("PRAGMA integrity_check").fetchone()
                if not integrity or str(integrity[0]).lower() != "ok":
                    raise HTTPException(status_code=400, detail="備份資料庫完整性檢查失敗，檔案可能已損毀")
                tables = {
                    row[0]
                    for row in check_conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                missing_tables = REQUIRED_LEDGER_TABLES - tables
                if missing_tables:
                    raise HTTPException(
                        status_code=400,
                        detail=f"此 SQLite 檔案並非本記帳系統資料庫（缺少資料表：{', '.join(sorted(missing_tables))}）",
                    )
            finally:
                check_conn.close()
        except HTTPException:
            raise
        except sqlite3.DatabaseError as exc:
            raise HTTPException(status_code=400, detail=f"無法讀取備份資料庫：{exc}")

        # 2. Always create a safety backup of the current live DB before overwriting
        pre_backup_name = None
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        if DB_PATH.exists():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            pre_dest = BACKUP_DIR / f"pre_restore_{ts}.db"
            cur_src = sqlite3.connect(str(DB_PATH))
            cur_dst = sqlite3.connect(str(pre_dest))
            try:
                cur_src.backup(cur_dst)
            finally:
                cur_dst.close()
                cur_src.close()
            pre_backup_name = pre_dest.name

        # 3. Release SQLAlchemy connections and safely hot-restore via sqlite3.backup()
        db.close()
        engine.dispose()

        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        restore_src = sqlite3.connect(str(tmp_path))
        restore_dst = sqlite3.connect(str(DB_PATH))
        try:
            restore_src.backup(restore_dst)
            restore_dst.commit()
        finally:
            restore_dst.close()
            restore_src.close()

        # 4. Run idempotent schema upgrades for older backups & clear parser cache
        Base.metadata.create_all(bind=engine)
        ensure_schema_columns(engine)
        text_parser._VOCAB_CACHE["loaded"] = False
        text_parser._VOCAB_CACHE["token_to_cat"] = {}
        text_parser._VOCAB_CACHE["count"] = 0

        # 5. Read restored summary counts
        verify_conn = sqlite3.connect(str(DB_PATH))
        try:
            tx_count = int(verify_conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])
            acc_count = int(verify_conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
            cat_count = int(verify_conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0])
        finally:
            verify_conn.close()

        return {
            "status": "ok",
            "restored_from": raw_name,
            "pre_restore_backup": pre_backup_name,
            "transactions": tx_count,
            "accounts": acc_count,
            "categories": cat_count,
        }
    finally:
        tmp_path.unlink(missing_ok=True)
