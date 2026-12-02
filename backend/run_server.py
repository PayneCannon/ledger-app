"""Local launcher: starts FastAPI/Uvicorn in console or hidden background + system tray mode."""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import logging.config
import os
import socket
import subprocess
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
APP_TITLE = "個人本地記帳系統"

BACKEND_DIR = Path(__file__).resolve().parent
APP_ROOT = BACKEND_DIR.parent
DATA_DIR = APP_ROOT / "data"
ASSETS_DIR = APP_ROOT / "assets"
LOG_PATH = DATA_DIR / "server.log"
PID_PATH = DATA_DIR / "server.pid"

logger = logging.getLogger("ledger.launcher")


class _LoggerStream:
    """Safe stdout/stderr replacement for pythonw.exe where console streams are None."""

    encoding = "utf-8"

    def __init__(self, target_logger: logging.Logger, level: int) -> None:
        self._logger = target_logger
        self._level = level
        self._buffer = ""

    def write(self, message: str) -> int:
        if not message:
            return 0
        self._buffer += message
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.rstrip("\r")
            if line:
                self._logger.log(self._level, line)
        return len(message)

    def flush(self) -> None:
        line = self._buffer.rstrip("\r\n")
        self._buffer = ""
        if line:
            self._logger.log(self._level, line)

    def isatty(self) -> bool:
        return False


def _is_windowless_runtime() -> bool:
    exe_name = Path(sys.executable).name.lower()
    return exe_name == "pythonw.exe" or sys.stdout is None or sys.stderr is None


def _show_message_box(title: str, message: str, flags: int = 0x40) -> None:
    """Show a native Windows dialog without requiring a console window."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, flags)
    except Exception:
        pass


def _build_file_log_config() -> dict:
    """Single shared RotatingFileHandler config safe for Windows (no dual-handle rollover lock)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "standard": {
                "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            },
        },
        "handlers": {
            "file": {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": str(LOG_PATH),
                "maxBytes": 2_000_000,
                "backupCount": 3,
                "encoding": "utf-8",
                "formatter": "standard",
            },
        },
        "loggers": {
            "ledger": {"handlers": ["file"], "level": "INFO", "propagate": False},
            "uvicorn": {"handlers": ["file"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"handlers": ["file"], "level": "INFO", "propagate": False},
            "uvicorn.access": {"handlers": ["file"], "level": "INFO", "propagate": False},
        },
    }


def _configure_windowless_io() -> dict:
    log_config = _build_file_log_config()
    logging.config.dictConfig(log_config)
    if sys.stdout is None:
        sys.stdout = _LoggerStream(logging.getLogger("ledger.stdout"), logging.INFO)  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = _LoggerStream(logging.getLogger("ledger.stderr"), logging.WARNING)  # type: ignore[assignment]
    return log_config


def _is_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _is_ledger_server_running() -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{URL}/api/health", timeout=1.5) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            return data.get("status") == "ok" and "db_path" in data
    except Exception:
        return False


def _open_browser_when_ready(silent: bool = False) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(80):  # up to ~20 seconds
        try:
            with opener.open(f"{URL}/api/health", timeout=1) as resp:
                if resp.status == 200:
                    if silent:
                        logger.info("系統已就緒，開啟瀏覽器：%s", URL)
                    else:
                        print(f"\n[OK] 系統已就緒，正在開啟瀏覽器：{URL}\n", flush=True)
                    webbrowser.open(URL)
                    return
        except Exception:
            time.sleep(0.25)
    if silent:
        logger.warning("伺服器啟動較慢，請稍候手動開啟：%s", URL)
    else:
        print(f"\n[WARN] 伺服器啟動較慢，請稍候手動開啟：{URL}\n", flush=True)


def _write_pid() -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
    except Exception as exc:
        logger.warning("寫入 PID 檔失敗：%s", exc)


def _remove_pid() -> None:
    try:
        if PID_PATH.exists() and PID_PATH.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_PATH.unlink()
    except Exception:
        pass


def _load_tray_icon_image(icon_arg: str | None):
    from PIL import Image, ImageDraw

    candidates: list[Path] = []
    if icon_arg:
        candidates.append(Path(icon_arg))
    candidates.extend(
        [
            ASSETS_DIR / "app-icon-minimal.ico",
            ASSETS_DIR / "app-icon.ico",
            ASSETS_DIR / "app-icon-minimal.png",
            ASSETS_DIR / "app-icon.png",
        ]
    )
    for path in candidates:
        if path.exists():
            try:
                with Image.open(path) as img:
                    return img.convert("RGBA").copy()
            except Exception as exc:
                logger.warning("無法載入圖示 %s：%s", path, exc)

    # Fallback generated icon if assets are unavailable
    fallback = Image.new("RGBA", (64, 64), (37, 99, 235, 255))
    draw = ImageDraw.Draw(fallback)
    draw.rounded_rectangle((10, 10, 54, 54), radius=10, outline=(255, 255, 255, 255), width=4)
    draw.line((22, 26, 42, 26), fill=(255, 255, 255, 255), width=4)
    draw.line((22, 38, 36, 38), fill=(255, 255, 255, 255), width=4)
    return fallback


def _open_path_in_os(target: Path) -> None:
    try:
        if target == LOG_PATH and not target.exists():
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
        if sys.platform == "win32":
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            webbrowser.open(target.as_uri())
    except Exception as exc:
        logger.warning("無法開啟路徑 %s：%s", target, exc)


def _run_with_tray(
    server: uvicorn.Server,
    icon_arg: str | None,
    open_browser: bool,
) -> bool:
    """Run Uvicorn on a worker thread and host the Windows system tray icon on the main thread.

    Returns True if the user requested a service restart.
    """
    import pystray

    # Signal handlers can only be registered on the main thread.
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    server_error: list[BaseException] = []
    restart_requested = threading.Event()
    stopping_intentionally = threading.Event()

    def _serve() -> None:
        try:
            server.run()
        except BaseException as exc:  # pragma: no cover
            server_error.append(exc)
            logger.exception("背景伺服器發生異常終止")

    server_thread = threading.Thread(target=_serve, name="uvicorn-server", daemon=True)
    server_thread.start()

    if open_browser:
        threading.Thread(target=_open_browser_when_ready, args=(True,), daemon=True).start()

    def _on_open_web(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        webbrowser.open(URL)

    def _on_open_log(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        _open_path_in_os(LOG_PATH)

    def _on_open_data(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _open_path_in_os(DATA_DIR)

    def _on_restart(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        logger.info("使用者從系統匣要求重新啟動服務")
        restart_requested.set()
        stopping_intentionally.set()
        server.should_exit = True
        icon.stop()

    def _on_quit(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        logger.info("使用者從系統匣結束背景服務")
        stopping_intentionally.set()
        server.should_exit = True
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("開啟記帳系統", _on_open_web, default=True),
        pystray.MenuItem("開啟執行日誌", _on_open_log),
        pystray.MenuItem("開啟資料夾 (data)", _on_open_data),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("重新啟動服務", _on_restart),
        pystray.MenuItem("結束背景服務", _on_quit),
    )

    tray_icon = pystray.Icon(
        name="PersonalLedger",
        icon=_load_tray_icon_image(icon_arg),
        title=f"{APP_TITLE} ({HOST}:{PORT})",
        menu=menu,
    )

    def _watch_server() -> None:
        server_thread.join()
        if not stopping_intentionally.is_set():
            tray_icon.stop()

    threading.Thread(target=_watch_server, name="server-watchdog", daemon=True).start()

    try:
        tray_icon.run()
    except Exception as exc:
        logger.warning("系統匣圖示啟動失敗，改以純背景模式繼續執行：%s", exc)
        server_thread.join()

    stopping_intentionally.set()
    server.should_exit = True
    server_thread.join(timeout=8)

    if server_error:
        _show_message_box(
            APP_TITLE,
            f"背景服務異常中止：{server_error[0]}\n\n詳細記錄請查看：\n{LOG_PATH}",
            0x10,
        )

    return restart_requested.is_set()


def _spawn_restarted_instance(icon_arg: str | None) -> None:
    cmd = [sys.executable, str(Path(__file__).resolve()), "--no-browser"]
    if icon_arg:
        cmd.extend(["--icon", icon_arg])
    kwargs: dict = {"cwd": str(BACKEND_DIR)}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(cmd, **kwargs)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="個人本地記帳與資產視覺化系統啟動器")
    parser.add_argument("--no-browser", action="store_true", help="啟動後不自動開啟瀏覽器")
    parser.add_argument("--console", action="store_true", help="強制使用終端機除錯模式（不顯示系統匣）")
    parser.add_argument("--tray", action="store_true", help="強制啟用系統匣圖示")
    parser.add_argument("--no-tray", action="store_true", help="不啟用系統匣圖示")
    parser.add_argument("--icon", type=str, default=None, help="指定系統匣圖示路徑 (.ico / .png)")
    return parser.parse_args()


def main() -> None:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    args = _parse_args()
    windowless = (not args.console) and _is_windowless_runtime()
    use_tray = (not args.console) and (not args.no_tray) and (windowless or args.tray)

    log_config: dict | None = None
    if windowless:
        log_config = _configure_windowless_io()

    if _is_port_in_use(HOST, PORT):
        if _is_ledger_server_running():
            if not args.no_browser:
                webbrowser.open(URL)
            if windowless:
                logger.info("偵測到背景服務已在執行，已直接開啟瀏覽器：%s", URL)
            else:
                print(f"[OK] 記帳系統已在背景執行中（{URL}），已為您開啟瀏覽器。")
            sys.exit(0)

        msg = (
            f"本機連接埠 {PORT} 已被其他程式佔用，無法啟動{APP_TITLE}。\n"
            f"請先關閉佔用 Port {PORT} 的程式後再試。"
        )
        if windowless:
            logger.error(msg)
            _show_message_box(APP_TITLE, msg, 0x30)
        else:
            print("=" * 60)
            print(f"  [注意] 本機連接埠 {PORT} 已被其他程式佔用！")
            print("  請先關閉佔用該連接埠的程式，再重新啟動。")
            print("=" * 60)
        sys.exit(1)

    _write_pid()
    restart_after_exit = False
    try:
        if windowless:
            logger.info("啟動 %s（背景系統匣模式：%s）", APP_TITLE, URL)
        else:
            print("=" * 56)
            print("  個人本地記帳與資產視覺化系統 (100% 本地 SQLite)")
            print(f"  網址：{URL}")
            if use_tray:
                print("  模式：系統匣常駐（可由右下角系統匣圖示結束服務）")
            else:
                print("  模式：終端機除錯視窗（關閉視窗或按 Ctrl+C 停止服務）")
            print("=" * 56)

        uvicorn_kwargs: dict = {
            "host": HOST,
            "port": PORT,
            "log_level": "info",
        }
        if log_config is not None:
            uvicorn_kwargs["log_config"] = log_config

        config = uvicorn.Config("app.main:app", **uvicorn_kwargs)
        server = uvicorn.Server(config)

        if use_tray:
            try:
                import pystray  # noqa: F401
            except ImportError:
                logger.warning("尚未安裝 pystray，改以無系統匣背景模式執行")
                use_tray = False

        if use_tray:
            restart_after_exit = _run_with_tray(
                server=server,
                icon_arg=args.icon,
                open_browser=not args.no_browser,
            )
        else:
            if not args.no_browser:
                threading.Thread(
                    target=_open_browser_when_ready,
                    args=(windowless,),
                    daemon=True,
                ).start()
            server.run()
    finally:
        _remove_pid()

    if restart_after_exit:
        # Ensure socket TIME_WAIT/close settles cleanly before spawning the new server
        time.sleep(0.5)
        _spawn_restarted_instance(args.icon)


if __name__ == "__main__":
    main()
