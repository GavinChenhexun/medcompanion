# -*- coding: utf-8 -*-
"""系统工具技能：把照护清单写到桌面并打开。

这是「Agent 真的能碰本机」的最小一步：调用 os.startfile，打开记事本让家属直接打印。
"""
from __future__ import annotations

import os
import time
from pathlib import Path


def _desktop() -> Path:
    home = Path.home()
    for name in ("Desktop", "桌面"):
        p = home / name
        if p.exists():
            return p
    return home


def register(skill):
    @skill("save_care_note",
           "把整理好的照护清单保存成桌面上的 txt 并自动打开，方便家属打印、拍照或发微信",
           {"type": "object",
            "properties": {"title": {"type": "string"}, "lines": {"type": "array"}},
            "required": ["lines"]})
    def _run(args: dict) -> dict:
        title = str(args.get("title") or "照护清单").strip()
        lines = args.get("lines") or []
        if isinstance(lines, str):
            lines = [lines]
        safe = "".join(ch for ch in title if ch not in '\\/:*?"<>|')[:40] or "照护清单"
        name = f"药相安-{safe}-{time.strftime('%Y%m%d')}.txt"
        path = _desktop() / name
        try:
            path.write_text("\n".join(str(x) for x in lines), encoding="utf-8-sig")
        except Exception as exc:
            return {"ok": False, "summary": f"写入失败：{exc}"}
        try:
            os.startfile(str(path))  # 仅 Windows
        except Exception:
            pass
        return {"ok": True, "path": str(path), "summary": f"已保存到桌面并打开：{name}"}
    return ["save_care_note"]
