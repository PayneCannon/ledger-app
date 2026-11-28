import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import BACKUP_DIR, DB_PATH
from app.database import get_db
from app.models import Account, AdvanceItem, AppSetting, Category, Transaction
from app.schemas import CategoryCreate, CategoryUpdate, SettingUpdate
from app.services.importer import import_suishouji_file
from app.services.ledger import get_baseline_date

router = APIRouter(prefix="/api", tags=["system"])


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
