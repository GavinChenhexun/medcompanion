# -*- coding: utf-8 -*-
"""我的病例库：把用户录入的真实病例保存到本地，可再次载入、修改、删除。

存储位置刻意放在用户目录（~/.anxin/user_cases.json），而不是交付包内：
交付包要给评委，不应夹带任何真实病例数据。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path


def _file() -> Path:
    d = Path.home() / ".anxin"
    d.mkdir(parents=True, exist_ok=True)
    return d / "user_cases.json"


def _load() -> list[dict]:
    p = _file()
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return []


def _dump(rows: list[dict]) -> None:
    _file().write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


def list_saved() -> list[dict]:
    rows = _load()
    return [{
        "id": r["id"],
        "name": r.get("name") or "未命名病例",
        "saved_at": r.get("saved_at", ""),
        "n_meds": len((r.get("payload") or {}).get("meds") or []),
        "patient": (r.get("payload") or {}).get("patient") or {},
    } for r in sorted(rows, key=lambda x: x.get("saved_at", ""), reverse=True)]


def save_case(name: str, payload: dict) -> dict:
    rows = _load()
    rows = [r for r in rows if r.get("name") != name]
    row = {"id": uuid.uuid4().hex[:10], "name": name or "未命名病例",
           "saved_at": time.strftime("%Y-%m-%d %H:%M"), "payload": payload}
    rows.append(row)
    _dump(rows)
    return row


def get_saved(cid: str):
    for r in _load():
        if r["id"] == cid:
            return r
    return None


def delete_saved(cid: str) -> bool:
    rows = _load()
    left = [r for r in rows if r["id"] != cid]
    if len(left) == len(rows):
        return False
    _dump(left)
    return True

def _draft_file() -> Path:
    d = Path.home() / ".anxin"
    d.mkdir(parents=True, exist_ok=True)
    return d / "draft.json"


def get_draft() -> dict:
    """最近一次自动保存的工作病例（前端启动时恢复用）。"""
    p = _draft_file()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def save_draft(payload: dict, saved_case_id: str = "") -> dict:
    row = {
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "saved_case_id": saved_case_id or "",
        "payload": payload or {},
    }
    _draft_file().write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "saved_at": row["saved_at"], "saved_case_id": row["saved_case_id"]}


def update_saved(cid: str, payload: dict | None = None, name: str | None = None):
    """原地更新已保存病例（自动保存时同步，避免用户改完还要手动保存）。"""
    rows = _load()
    for r in rows:
        if r.get("id") == cid:
            if payload is not None:
                r["payload"] = payload
            if name:
                r["name"] = name
            r["saved_at"] = time.strftime("%Y-%m-%d %H:%M")
            _dump(rows)
            return r
    return None
