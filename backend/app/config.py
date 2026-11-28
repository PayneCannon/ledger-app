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
DEFAULT_BASELINE_DATE = "2026-11-01"
