"""Create an online consistent backup of ledger.db into data/backups/."""
import datetime
import pathlib
import sqlite3
import sys


def main() -> None:
    base_dir = pathlib.Path(__file__).resolve().parent.parent
    src = base_dir / "data" / "ledger.db"
    if not src.exists():
        print(f"[ERROR] 找不到資料庫：{src}")
        sys.exit(1)

    dst_dir = base_dir / "data" / "backups"
    dst_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = dst_dir / f"ledger_{ts}.db"

    c1 = sqlite3.connect(str(src))
    c2 = sqlite3.connect(str(dst))
    try:
        c1.backup(c2)
    finally:
        c2.close()
        c1.close()

    print(f"[OK] 資料庫備份成功：{dst.resolve()} ({dst.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
