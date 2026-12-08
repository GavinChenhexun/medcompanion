# -*- coding: utf-8 -*-
"""Agent 会话存储：让「接着上次问」成立。

只存摘要与结论要点，不存完整病例原文到交付包（存 ~/.anxin/sessions/）。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path


def _dir() -> Path:
    d = Path.home() / ".anxin" / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _file(sid: str) -> Path:
    safe = "".join(ch for ch in str(sid or "") if ch.isalnum() or ch in "-_")[:64]
    return _dir() / (safe + ".json")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def get(sid: str) -> dict:
    p = _file(sid)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(sid: str, data: dict) -> dict:
    sid = sid or new_id()
    row = {"sid": sid, "updated_at": time.strftime("%Y-%m-%d %H:%M"), **(data or {})}
    _file(sid).write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    return row


def messages_for(sid: str, profile_id: str = "") -> list[dict]:
    """取这个会话的对话记录；同一个会话号换过档案，就一条都不带。

    前端把会话号存在本地，切换档案时不会自己清。不带这层核对，
    新病人会读到旧病人说过的话——「串档案」最现实的一条路。
    """
    row = get(sid) or {}
    pid = str(profile_id or "")
    stored = str(row.get("profile_id") or "")
    if pid and stored and stored != pid:
        return []
    return row.get("messages") or []


def save_messages(sid: str, messages: list[dict], profile_id: str = "",
                  limit: int = 12) -> dict:
    """存一轮对话，顺手记下这份对话属于哪份档案。"""
    row = {"messages": list(messages or [])[-limit:]}
    if str(profile_id or ""):
        row["profile_id"] = str(profile_id)
    return save(sid, row)


def append_turn(sid: str, *, case_brief: str, final: str, findings: list,
                tools_used: list, verification: dict | None = None,
                case_hash: str = "") -> dict:
    row = get(sid) or {"sid": sid, "turns": []}
    turns = row.get("turns") or []
    turns.append({
        "at": time.strftime("%Y-%m-%d %H:%M"),
        "case": (case_brief or "")[:400],
        "final": (final or "")[:1200],
        "findings": [{"title": f.get("title"), "level": f.get("level")} for f in (findings or [])[:8]],
        "tools": (tools_used or [])[:12],
        "verification": verification or {},
    })
    row["turns"] = turns[-6:]      # 只保留最近 6 轮，控制上下文
    if case_hash:
        row["case_hash"] = case_hash
    row["last_final"] = (final or "")[:1200]
    row["last_findings"] = row["turns"][-1]["findings"]
    return save(sid, row)


def history_brief(sid: str, limit: int = 600, case_hash: str = "") -> str:
    """给模型的上次会话摘要（没有、或病例不是同一份 → 返回空串）。"""
    row = get(sid)
    turns = row.get("turns") or []
    if not turns:
        return ""
    # 记忆必须绑定同一份病例：病例不同绝不读取旧结论
    if case_hash and row.get("case_hash") and row["case_hash"] != case_hash:
        return ""
    last = turns[-1]
    lines = [f"【上次会话 {last.get('at','')}】"]
    lines.append(f"上次结论：{str(last.get('final',''))[:limit]}")
    if last.get("findings"):
        lines.append("上次风险：" + "、".join(str(x.get("title")) for x in last["findings"][:5]))
    if last.get("tools"):
        lines.append("上次用过工具：" + "、".join(last["tools"]))
    lines.append("本次请在这基础上核对变化（新增/好转/仍存在），不要假装这是第一次看。")
    return "\n".join(lines)


def set_title(sid: str, title: str) -> dict:
    """给会话起个短名字：取第一句问题，去掉客套和标点。"""
    row = get(sid) or {"sid": sid}
    t = str(title or "").strip()[:24]
    if t:
        row["title"] = t
    return save(sid, row)


def list_sessions(limit: int = 20, profile_id: str = "") -> list[dict]:
    rows = []
    pid = str(profile_id or "")
    for p in _dir().glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        stored = str(d.get("profile_id") or "")
        if pid and stored and stored != pid:
            continue
        msgs = d.get("messages") or []
        first_user = next((str(m.get("content") or "") for m in msgs if m.get("role") == "user"), "")
        turns = d.get("turns") or []
        last = str(d.get("last_final") or "")
        if not last and msgs:
            last = str(msgs[-1].get("content") or "")
        rows.append({"sid": d.get("sid"), "updated_at": d.get("updated_at"),
                     "turns": len(turns) or max(1, len(msgs) // 2),
                     "title": str(d.get("title") or first_user)[:24], "last": last[:80]})
    rows.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    return rows[:limit]

def delete(sid: str) -> bool:
    p = _file(sid)
    if p.exists():
        p.unlink()
        return True
    return False


def cleanup(days: int = 30) -> int:
    """删掉超过 days 天没有更新的会话；返回删除数量。"""
    import time as _t
    cutoff = _t.time() - max(1, int(days)) * 86400
    n = 0
    for f in _dir().glob("*.json"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
                n += 1
        except OSError:
            continue
    return n


def clear_all() -> int:
    """删除所有会话文件；返回删除数量。"""
    n = 0
    for f in _dir().glob("*.json"):
        try:
            f.unlink(); n += 1
        except OSError:
            continue
    return n
