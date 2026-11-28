"""Local launcher: starts FastAPI/Uvicorn and opens the browser only after the server is ready."""
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

HOST = "127.0.0.1"
PORT = 8000
URL = f"http://{HOST}:{PORT}"


def _is_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _open_browser_when_ready() -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(80):  # up to ~20 seconds
        try:
            with opener.open(f"{URL}/api/health", timeout=1) as resp:
                if resp.status == 200:
                    print(f"\n[OK] 系統已就緒，正在開啟瀏覽器：{URL}\n", flush=True)
                    webbrowser.open(URL)
                    return
        except Exception:
            time.sleep(0.25)
    print(f"\n[WARN] 伺服器啟動較慢，請稍候手動開啟：{URL}\n", flush=True)


def main() -> None:
    backend_dir = Path(__file__).resolve().parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    if _is_port_in_use(HOST, PORT):
        print("=" * 60)
        print(f"  [注意] 本機連接埠 {PORT} 已經被舊的記帳系統視窗佔用！")
        print("  請先關閉原本開啟中的黑色命令視窗，再重新執行 啟動記帳系統.bat")
        print("  （如果不關閉舊視窗，網頁會連到舊版後端導致新功能無法載入）")
        print("=" * 60)
        sys.exit(1)

    print("=" * 56)
    print("  個人本地記帳與資產視覺化系統 (100% 本地 SQLite)")
    print(f"  網址：{URL}")
    print("  請保持此視窗開啟；關閉視窗即停止服務。")
    print("=" * 56)

    if "--no-browser" not in sys.argv:
        threading.Thread(target=_open_browser_when_ready, daemon=True).start()

    uvicorn.run("app.main:app", host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
