# -*- coding: utf-8 -*-
"""记忆层：保存每位患者上一次的审查摘要，供下次比对。

只存「结论指纹」，不存姓名以外的身份信息，也不存原始病历文本。
位置：~/.anxin/memory.json（不进交付包）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path


def _path() -> Path:
    d = Path.home() / ".anxin"
    d.mkdir(parents=True, exist_ok=True)
    return d / "memory.json"


def _load_all() -> dict:
    p = _path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def load(patient_name: str) -> dict | None:
    if not patient_name:
        return None
    return _load_all().get(patient_name)


def save(patient_name: str, keys: list[str], note: str = "") -> dict:
    if not patient_name:
        return {}
    data = _load_all()
    row = {"at": time.strftime("%Y-%m-%d %H:%M"), "keys": sorted(keys), "note": note}
    data[patient_name] = row
    _path().write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return row


def clear() -> None:
    p = _path()
    if p.exists():
        p.unlink()
