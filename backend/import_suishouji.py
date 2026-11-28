"""CLI utility to initialize the database and import a SuiShouJi .xlsx or .csv export."""
import json
import sys
from pathlib import Path

# Allow running from ledger-app/backend
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.database import Base, SessionLocal, engine
from app.services.importer import import_suishouji_file


def main():
    if len(sys.argv) < 2:
        print("Usage: python import_suishouji.py <path-to-xlsx-or-csv>")
        sys.exit(1)

    target = Path(sys.argv[1]).resolve()
    if not target.exists():
        print(f"File not found: {target}")
        sys.exit(1)

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        stats = import_suishouji_file(db, target)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
