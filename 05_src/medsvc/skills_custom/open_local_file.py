# -*- coding: utf-8 -*-
"""系统工具技能：打开本机文件（限桌面/文档/下载，限常见文档类型）。

用途：家属把处方笺、化验单 PDF 存在桌面，Agent 反问「要不要打开看一下」时直接调起 PDF 阅读器。
安全边界：只允许用户目录下、只允许白名单扩展名，路径含 .. 一律拒绝。
"""
from __future__ import annotations

import os
from pathlib import Path

ALLOWED_DIRS = [Path.home() / name for name in ("Desktop", "桌面", "Documents", "文档", "Downloads", "下载")]
ALLOWED_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".txt", ".docx", ".xlsx"}


def register(skill):
    @skill("open_local_file",
           "打开本机上的处方笺/化验单文件（仅限桌面、文档、下载里的 PDF、图片、文本、Word、Excel）",
           {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]})
    def _run(args: dict) -> dict:
        raw = str(args.get("path") or "").strip()
        if not raw:
            return {"ok": False, "summary": "没有给出文件路径"}
        if ".." in raw:
            return {"ok": False, "summary": "路径不合法"}
        target = Path(raw).expanduser()
        if not target.is_absolute():
            found = None
            for d in ALLOWED_DIRS:
                cand = d / raw
                if cand.exists():
                    found = cand
                    break
            if not found:
                return {"ok": False, "summary": f"在桌面/文档/下载里没找到「{raw}」"}
            target = found
        try:
            resolved = target.resolve()
        except Exception:
            return {"ok": False, "summary": "路径解析失败"}
        if not any(str(resolved).lower().startswith(str(d.resolve()).lower()) for d in ALLOWED_DIRS if d.exists()):
            return {"ok": False, "summary": "只允许打开桌面、文档、下载里的文件"}
        if resolved.suffix.lower() not in ALLOWED_EXT:
            return {"ok": False, "summary": f"不支持的类型：{resolved.suffix}（支持 PDF/图片/文本/Word/Excel）"}
        if not resolved.exists():
            return {"ok": False, "summary": "文件不存在"}
        try:
            os.startfile(str(resolved))
        except Exception as exc:
            return {"ok": False, "summary": f"打不开：{exc}"}
        return {"ok": True, "path": str(resolved), "summary": f"已用系统默认程序打开 {resolved.name}"}
    return ["open_local_file"]
