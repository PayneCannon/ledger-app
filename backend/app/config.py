import os
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]  # ledger-app/
BACKEND_DIR = Path(__file__).resolve().parents[1]  # ledger-app/backend/
DATA_DIR = BASE_DIR / "data"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = DATA_DIR / "ledger.db"
MAPPING_PATH = BACKEND_DIR / "mapping.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = f"sqlite:///{DB_PATH.as_posix()}"


def get_default_baseline_date() -> str:
    env_val = os.getenv("LEDGER_BASELINE_DATE", "").strip()
    if env_val:
        date.fromisoformat(env_val)
        return env_val
    return date.today().replace(day=1).isoformat()


DEFAULT_BASELINE_DATE = get_default_baseline_date()
