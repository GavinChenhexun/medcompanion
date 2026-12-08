# -*- coding: utf-8 -*-
"""定时提醒：企业微信群机器人 + 本地待办事件 + 可选唤起微信窗口。

配置保存在 ~/.anxin/reminders.json（只在本机，不随交付包分发）。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

CONFIG_FILE = Path.home() / ".anxin" / "reminders.json"

DEFAULT = {
    "enabled": False,
    "webhook": "",
    "open_wechat": False,
    "patient": "",
    "reminders": [],      # [{time:"08:00", label:"早餐后", meds:["络活喜 5mg"], enabled:true}]
}

_state = {
    "config": dict(DEFAULT),
    "sent": set(),        # "YYYY-MM-DD|HH:MM|label"
    "pending": [],        # 待前端弹窗的事件
    "last": "",           # 上次发送结果描述
    "next": "",
}
_lock = threading.Lock()
_started = False


def load_config() -> dict:
    cfg = dict(DEFAULT)
    try:
        if CONFIG_FILE.exists():
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
    except Exception:
        pass
    cfg["reminders"] = [r for r in (cfg.get("reminders") or []) if isinstance(r, dict) and r.get("time")]
    with _lock:
        _state["config"] = cfg
        _refresh_next()
    return cfg


def save_config(cfg: dict) -> dict:
    data = {
        "enabled": bool(cfg.get("enabled")),
        "webhook": str(cfg.get("webhook") or "").strip(),
        "open_wechat": bool(cfg.get("open_wechat")),
        "patient": str(cfg.get("patient") or "").strip(),
        "reminders": [],
    }
    for r in cfg.get("reminders") or []:
        if not isinstance(r, dict):
            continue
        hhmm = str(r.get("time") or "").strip()
        if len(hhmm) != 5 or hhmm[2] != ":":
            continue
        data["reminders"].append({
            "time": hhmm,
            "label": str(r.get("label") or "").strip(),
            "meds": [str(x) for x in (r.get("meds") or []) if str(x).strip()][:30],
            "enabled": bool(r.get("enabled", True)),
        })
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    with _lock:
        _state["config"] = data
        _refresh_next()
    return data


def _refresh_next() -> None:
    cfg = _state["config"]
    if not cfg.get("enabled"):
        _state["next"] = ""
        return
    now = datetime.now()
    best = None
    for r in cfg.get("reminders") or []:
        if not r.get("enabled", True):
            continue
        try:
            t = datetime.strptime(str(r["time"]), "%H:%M").replace(
                year=now.year, month=now.month, day=now.day)
        except Exception:
            continue
        if t <= now:
            t = t + timedelta(days=1)
        if best is None or t < best:
            best = t
    _state["next"] = best.strftime("%m-%d %H:%M") if best else ""


def _wechat_path() -> str:
    cands = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tencent" / "WeChat" / "WeChat.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tencent" / "WeChat" / "WeChat.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tencent" / "Weixin" / "Weixin.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tencent" / "Weixin" / "Weixin.exe",
    ]
    for p in cands:
        if p.exists():
            return str(p)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Tencent\WeChat") as k:
            v, _ = winreg.QueryValueEx(k, "InstallPath")
            p = Path(v) / "WeChat.exe"
            if p.exists():
                return str(p)
    except Exception:
        pass
    return ""


def wechat_available() -> bool:
    return bool(_wechat_path())


def _launch_wechat() -> bool:
    p = _wechat_path()
    if not p:
        return False
    try:
        subprocess.Popen([p], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
        return True
    except Exception:
        return False


def _webhook_ok(url: str) -> bool:
    return str(url or "").startswith("https://qyapi.weixin.qq.com/cgi-bin/webhook/send")


def send_webhook(webhook: str, text: str, timeout: int = 8) -> tuple[bool, str]:
    if not _webhook_ok(webhook):
        return False, "webhook 地址格式不对（应以 https://qyapi.weixin.qq.com/cgi-bin/webhook/send 开头）"
    payload = json.dumps({"msgtype": "text", "text": {"content": text[:1800]}},
                         ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(webhook, data=payload,
                                 headers={"Content-Type": "application/json; charset=utf-8"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        data = json.loads(raw) if raw.strip().startswith("{") else {}
        if data.get("errcode", 0) == 0:
            return True, "已发送到企业微信群"
        return False, f"企业微信返回错误：{raw[:160]}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}：{e.read()[:120].decode('utf-8', 'replace')}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def build_message(reminder: dict, patient: str = "", extra: str = "") -> str:
    meds = [str(x) for x in (reminder.get("meds") or [])]
    lines = ["【药相安 · 吃药提醒】"]
    who = f"{patient} · " if patient else ""
    lines.append(f"{who}{reminder.get('time', '')} {reminder.get('label', '')}".strip())
    if meds:
        lines.append("这次要吃：")
        for i, m in enumerate(meds[:20], 1):
            lines.append(f"{i}. {m}")
        if len(meds) > 20:
            lines.append(f"…… 共 {len(meds)} 种")
    else:
        lines.append("到点了，请核对今天的药单。")
    if extra:
        lines.append(extra)
    lines.append("（在药相安里可生成复诊清单；本提醒不构成诊断或处方）")
    return "\n".join(lines)


def _due_now() -> list[dict]:
    cfg = _state["config"]
    if not cfg.get("enabled"):
        return []
    now = datetime.now()
    hhmm = now.strftime("%H:%M")
    today = now.strftime("%Y-%m-%d")
    due = []
    for r in cfg.get("reminders") or []:
        if not r.get("enabled", True) or str(r.get("time")) != hhmm:
            continue
        key = f"{today}|{hhmm}|{r.get('label','')}"
        if key in _state["sent"]:
            continue
        _state["sent"].add(key)
        due.append(r)
    return due


def _fire(reminder: dict) -> None:
    cfg = _state["config"]
    text = build_message(reminder, cfg.get("patient", ""))
    sent_ok, detail = (False, "未配置企业微信 webhook（只做本地提醒）")
    webhook = str(cfg.get("webhook") or "")
    if webhook:
        sent_ok, detail = send_webhook(webhook, text)
    opened = _launch_wechat() if cfg.get("open_wechat") else False
    with _lock:
        _state["pending"].append({
            "id": f"{reminder.get('time')}|{reminder.get('label','')}|{time.time():.0f}",
            "time": reminder.get("time", ""),
            "label": reminder.get("label", ""),
            "meds": [str(x) for x in (reminder.get("meds") or [])],
            "text": text,
            "sent": sent_ok,
            "detail": detail,
            "wechat_opened": opened,
            "at": datetime.now().strftime("%H:%M:%S"),
        })
        _state["last"] = f"{datetime.now().strftime('%m-%d %H:%M')} {reminder.get('time')} {detail}"
        _refresh_next()


def _loop() -> None:
    while True:
        try:
            for r in _due_now():
                _fire(r)
        except Exception:
            pass
        time.sleep(10)


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    load_config()
    threading.Thread(target=_loop, daemon=True, name="med-reminders").start()


def status() -> dict:
    with _lock:
        cfg = _state["config"]
        return {
            "enabled": bool(cfg.get("enabled")),
            "webhook_set": bool(cfg.get("webhook")),
            "open_wechat": bool(cfg.get("open_wechat")),
            "n_reminders": len(cfg.get("reminders") or []),
            "next": _state["next"],
            "last": _state["last"],
            "wechat_available": wechat_available(),
            "pending": len(_state["pending"]),
        }


def pending() -> list[dict]:
    with _lock:
        return list(_state["pending"])


def ack(ids: list[str]) -> int:
    ids = {str(x) for x in (ids or [])}
    with _lock:
        before = len(_state["pending"])
        _state["pending"] = [p for p in _state["pending"] if p.get("id") not in ids]
        return before - len(_state["pending"])


def send_now(reminder: dict | None = None, webhook: str = "", patient: str = "") -> tuple[bool, str]:
    cfg = dict(_state["config"])
    if reminder is None:
        rs = [r for r in cfg.get("reminders") or [] if r.get("enabled", True)]
        reminder = rs[0] if rs else {"time": datetime.now().strftime("%H:%M"),
                                     "label": "测试提醒", "meds": []}
    text = build_message(reminder, patient or cfg.get("patient", ""), "（这是一条测试提醒）")
    hook = webhook or cfg.get("webhook", "")
    ok, detail = send_webhook(hook, text)
    with _lock:
        _state["pending"].append({
            "id": f"test|{time.time():.0f}", "time": reminder.get("time", ""),
            "label": reminder.get("label", ""), "meds": reminder.get("meds") or [],
            "text": text, "sent": ok, "detail": detail, "wechat_opened": False,
            "at": datetime.now().strftime("%H:%M:%S"),
        })
        _state["last"] = f"{datetime.now().strftime('%m-%d %H:%M')} {detail}"
    return ok, detail
