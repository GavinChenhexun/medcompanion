# -*- coding: utf-8 -*-
"""MedCompanion · 桌面版启动器（不依赖 pywebview / pythonnet）

窗口方案：用系统自带的 Edge（或 Chrome）以「应用模式」打开 —— 无地址栏、独立任务栏图标，
比 pywebview 稳得多（pywebview 依赖 pythonnet，打包后加载 .NET 会失败）。

    MedCompanion.exe                 # 默认：内置服务 + Edge 应用窗口 + 托盘
    MedCompanion.exe --browser       # 用默认浏览器打开（最保守）
    MedCompanion.exe --no-window     # 只起服务
    MedCompanion.exe --no-tray       # 不要托盘
    MedCompanion.exe --log           # 写启动日志

日志：%LOCALAPPDATA%\MedCompanion\startup.log
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_PORT = 8017
APP_NAME = "MedCompanion"
ICON_ICO = ROOT / "assets" / "MedCompanion.ico"
ICON_PNG = ROOT / "assets" / "logo.png"
LOG_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MedCompanion"
LOG_FILE = LOG_DIR / "startup.log"
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def _log_paths() -> list[Path]:
    out = [LOG_FILE]
    try:
        out.append(Path(ROOT) / "startup.log")
    except Exception:
        pass
    try:
        out.append(Path(os.environ.get("TEMP") or ".") / "MedCompanion-startup.log")
    except Exception:
        pass
    return out


LOG_ROTATE_BYTES = 2 * 1024 * 1024


def _rotate_log() -> None:
    """日志超过 2MB 就滚动一份 .1 备份，避免长期运行占满磁盘。"""
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_ROTATE_BYTES:
            backup = LOG_FILE.with_suffix(LOG_FILE.suffix + ".1")
            try:
                if backup.exists():
                    backup.unlink()
            except OSError:
                pass
            LOG_FILE.rename(backup)
    except OSError:
        pass


def log(msg: str) -> None:
    _rotate_log()
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n"
    for path in _log_paths():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            continue
    try:
        if sys.stdout:
            print(msg)
    except Exception:
        pass


def ensure_streams() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        f = LOG_FILE.open("a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = f
        if sys.stderr is None:
            sys.stderr = f
    except Exception:
        pass


QUIET = {"on": False}


def message_box(text: str, error: bool = False) -> None:
    if QUIET["on"]:
        log("message_box suppressed: " + text)
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10 if error else 0x40)
    except Exception:
        pass


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.35)
        return s.connect_ex(("127.0.0.1", port)) == 0


def serve(port: int) -> None:
    try:
        import uvicorn
        from medsvc.app import app
        log(f"内置服务启动，端口 {port}")
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning",
                    log_config=None, access_log=False)
    except Exception:
        log("服务异常：" + traceback.format_exc())
        message_box("内置服务启动失败，日志：\n" + str(LOG_FILE), error=True)


def wait_ready(port: int, timeout: float = 40.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if port_open(port):
            return True
        time.sleep(0.25)
    return False


def edge_profile_dir() -> Path:
    """给应用窗口单独一个 profile，避免和用户正在用的 Edge 抢配置（否则退出码 21）。"""
    path = LOG_DIR / "edge-profile"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except Exception:
        path = Path(os.environ.get("TEMP") or ".") / "MedCompanion-edge"
        path.mkdir(parents=True, exist_ok=True)
    return path


def find_browser() -> str | None:
    for exe in BROWSERS:
        if Path(exe).exists():
            return exe
    return None


def open_app_window(url: str) -> str | None:
    """用 Edge/Chrome 应用模式开独立窗口；起不来就返回 None 交给默认浏览器。"""
    exe = find_browser()
    if not exe:
        log("没找到 Edge/Chrome")
        return None
    try:
        profile = edge_profile_dir()
        proc = subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}",
                                 "--window-size=1320,900", "--no-first-run",
                                 "--no-default-browser-check", "--disable-features=Translate"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log(f"应用窗口参数：--app={url} --user-data-dir={profile}")
        time.sleep(7)
        if proc.poll() is not None:
            log(f"应用窗口进程已退出（码 {proc.returncode}），改用默认浏览器")
            return None
        log(f"应用窗口已启动：{exe}（pid {proc.pid}）")
        return exe
    except Exception:
        log("应用窗口启动失败：" + traceback.format_exc())
        return None


def open_default_browser(url: str) -> bool:
    try:
        subprocess.Popen(["cmd", "/c", "start", "", url], shell=False,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("已用 cmd start 打开默认浏览器：" + url)
        return True
    except Exception:
        log("cmd start 失败：" + traceback.format_exc())
    try:
        os.startfile(url)
        log("已用 os.startfile 打开")
        return True
    except Exception:
        log("os.startfile 失败：" + traceback.format_exc())
    try:
        import webbrowser
        webbrowser.open(url)
        log("webbrowser 打开成功")
        return True
    except Exception:
        log("webbrowser 也失败：" + traceback.format_exc())
        return False


def start_tray(url: str) -> bool:
    try:
        import pystray
        from pystray import Menu, MenuItem
        from PIL import Image
    except Exception as exc:
        log(f"托盘依赖不可用：{exc}")
        return False
    try:
        src = ICON_PNG if ICON_PNG.exists() else ICON_ICO
        if not src.exists():
            log("缺少 logo，跳过托盘")
            return False
        image = Image.open(src).convert("RGBA").resize((64, 64), Image.LANCZOS)
    except Exception:
        log("托盘图标读取失败：" + traceback.format_exc())
        return False

    def open_main(icon=None, item=None):
        if not open_app_window(url):
            open_default_browser(url)

    def quit_app(icon=None, item=None):
        log("从托盘退出")
        try:
            icon.stop()
        except Exception:
            pass
        os._exit(0)

    try:
        icon = pystray.Icon(APP_NAME, image, f"{APP_NAME} · 用药审查助手",
                            menu=Menu(MenuItem("打开主界面", open_main, default=True),
                                      Menu.SEPARATOR,
                                      MenuItem("退出 MedCompanion", quit_app)))
        threading.Thread(target=icon.run, daemon=True).start()
        log("托盘已启动")
        return True
    except Exception:
        log("托盘启动失败：" + traceback.format_exc())
        return False


def main() -> int:
    ensure_streams()
    parser = argparse.ArgumentParser(description=f"{APP_NAME} 桌面版")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-window", action="store_true")
    parser.add_argument("--browser", action="store_true", help="用默认浏览器打开")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--log", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="静默模式：不弹任何对话框，只写日志")
    parser.add_argument("--deskpet", action="store_true", help="只启动桌宠小安（连接已运行的服务）")
    args = parser.parse_args()

    if args.deskpet:
        from medsvc.deskpet import main as pet_main
        return pet_main(["--port", str(args.port)])

    log(f"===== {APP_NAME} 启动 | frozen={getattr(sys, 'frozen', False)} | ROOT={ROOT} =====")
    if not port_open(args.port):
        threading.Thread(target=serve, args=(args.port,), daemon=True).start()
    if not wait_ready(args.port):
        log("服务未就绪")
        message_box("内置服务没有启动起来。\n日志：" + str(LOG_FILE), error=True)
        return 1
    log("服务就绪")

    url = f"http://127.0.0.1:{args.port}/"
    if args.no_window:
        log("--no-window：只提供服务")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0

    if not args.no_tray:
        start_tray(url)

    if args.browser:
        ok = open_default_browser(url)
    else:
        ok = bool(open_app_window(url)) or open_default_browser(url)
    if not ok:
        log("所有打开方式失败")
        message_box("窗口打不开：没找到 Edge/Chrome。\n请手动在浏览器访问：" + url, error=True)
        return 1
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        log("致命异常：" + traceback.format_exc())
        message_box("启动失败，日志：\n" + str(LOG_FILE), error=True)
        raise SystemExit(1)