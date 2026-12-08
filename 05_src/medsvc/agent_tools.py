# -*- coding: utf-8 -*-
"""把技能注册表包装成 LLM 原生工具（JSON Schema），供真 Agent 循环调用。"""
from __future__ import annotations

import json
import threading
from typing import Any

from . import skills

_TOOL_STATS = {"calls": 0, "by_tool": {}}
_TOOL_LOCK = threading.Lock()


def tool_stats() -> dict:
    """工具调用计数，给上下文洞察用。"""
    with _TOOL_LOCK:
        return {"calls": _TOOL_STATS["calls"],
                "by_tool": dict(sorted(_TOOL_STATS["by_tool"].items(), key=lambda kv: -kv[1]))}


# 优先暴露给模型的工具（其余也暴露，但排在后面；总数限制 24）
PRIORITY = ["normalize_meds", "calc_renal", "scan_risks", "lookup_drug", "dynamic_medical_lookup",
            "find_alternative", "calc_scores", "search_knowledge", "ddi_check",
            "renal_dose", "allergy_check", "beers_check", "fall_risk",
            "anticholinergic", "drug_burden", "food_drug_interaction",
            "emergency_red_flags", "memory_compare", "explain_to_patient"]

_DEFAULT_PARAMS = {"type": "object", "properties": {}, "additionalProperties": True}


def _clean_schema(params: dict) -> dict:
    """保证是合法 JSON Schema 对象；缺字段时给宽松兜底。"""
    if not isinstance(params, dict) or params.get("type") != "object":
        return dict(_DEFAULT_PARAMS)
    out = dict(params)
    out.setdefault("properties", {})
    return out


def tool_list(limit: int = 24) -> list[dict]:
    """当前启用技能 → OpenAI tools 定义。"""
    names = [n for n in skills.REGISTRY if n not in skills.DISABLED]
    names.sort(key=lambda n: (PRIORITY.index(n) if n in PRIORITY else len(PRIORITY), n))
    tools = []
    for name in names[:limit]:
        meta = skills.REGISTRY[name]
        tools.append({"type": "function",
                      "function": {"name": name,
                                   "description": str(meta.get("description") or name)[:220],
                                   "parameters": _clean_schema(meta.get("parameters") or {})}})
    return tools


def execute(name: str, args: dict, ctx: dict) -> tuple[dict, str, bool]:
    """执行一个工具调用。返回 (observation, 摘要, 是否成功)。"""
    from .planner import _prepare_args, _summarize

    with _TOOL_LOCK:
        _TOOL_STATS["calls"] += 1
        _TOOL_STATS["by_tool"][name] = _TOOL_STATS["by_tool"].get(name, 0) + 1
    if name not in skills.REGISTRY:
        return {"ok": False, "error": f"没有这个工具：{name}"}, f"没有这个工具：{name}", False
    st = ctx.get("st") or {}
    try:
        merged = _prepare_args(name, args or {}, st)
        obs = skills.call(name, merged)
        summary = _summarize(obs)
        return obs, summary, bool(obs.get("ok", True))
    except Exception as e:                      # 工具异常不能中断循环，交给模型看观察结果
        msg = f"{type(e).__name__}: {e}"
        return {"ok": False, "error": msg}, msg, False


def observation_text(obs: dict, limit: int = 1200) -> str:
    """给模型看的观察结果：尽量保留结构化信息但限制长度。"""
    try:
        text = json.dumps(obs, ensure_ascii=False)
    except Exception:
        text = str(obs)
    return text[:limit] + ("…" if len(text) > limit else "")
