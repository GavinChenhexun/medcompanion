# -*- coding: utf-8 -*-
"""真 Agent 循环 v2：tool-calling + 会话续跑 + 自检修正 + 兜底。"""
from __future__ import annotations

import json
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
import time
from typing import Callable

from . import agent_tools, llm, selfcheck, sessions
from .agent import case_from_payload, intake, intake_report
from .engine import compute_renal
from .planner import run_agent as run_agent_rules

MAX_STEPS = 5
MAX_VERIFY_ROUNDS = 2

SYSTEM = """你是「药相安」——面向高龄多病共存老人的用药安全 Agent。

你可以调用工具获取事实（药品档案、规则核查、肾功能、相互作用、跌倒风险等）。
铁律：
1. 任何药名、剂量、成分、规则、相互作用的事实，必须来自工具结果或病例原文；禁止编造。
2. 工具返回 ok=false 或信息不足时，如实说明，不要假装知道。
3. 先想清楚「这一步查什么、为什么查」再调用；不要重复调用同一工具查同一件事。
3a. 每次调用工具前，先用一句话（不超过 40 字）说明这一步查什么、为什么查；这句话会展示给用户。
4. 工具只是手段：最终要回答「这位老人现在这些药有什么风险、下一步怎么办」。
5. 结论按风险高低排序；每条后面用括号注明依据（工具名或规则名）；不确定的单独列出。
6. 只谈用药安全，不诊断、不开处方；建议一律表述为「请医生/药师确认」。
7. 用中文输出 3~6 条要点，不要输出 JSON、不要写代码。

输出结构（简短小标题）：
【最重要的风险】
【可以怎么处理】
【还需要确认】
"""




def _case_hash(payload: dict) -> str:
    """病例指纹：患者基本信息 + 药单 + 过敏史；变了就视为另一份病例。"""
    import hashlib
    p = payload.get("patient") or {}
    meds = sorted(str((m or {}).get("raw") or "").strip() for m in (payload.get("meds") or []))
    allergies = sorted(str(x) for x in (payload.get("allergies") or []))
    raw = "|".join([
        str(p.get("name") or ""), str(p.get("age") or ""), str(p.get("sex") or ""),
        str(p.get("scr_umol") or ""), "／".join(meds), "／".join(allergies),
    ])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _ctx(payload: dict):
    case = case_from_payload(payload)
    meds_structured = intake(case)["meds"]
    report = intake_report(case)
    renal = compute_renal(case["age"], case["sex"], case["weight_kg"], case["scr_umol"])
    patient = {**case, **renal, "frail": case.get("frail", False)}
    st = {
        "case": case, "meds": meds_structured, "panel": report["panel"],
        "allergies": report["allergies"], "adr": report["adr_history"],
        "patient": patient, "findings": [], "unresolved": [],
        "alternatives": {}, "alt_queue": [], "keys": [], "trace": [], "scores": {},
        "memory": None, "skill_results": {},
    }
    return case, st


def _case_brief(case: dict, st: dict, base: dict, history: str = "") -> str:
    meds = [m.get("raw") or m.get("name") or "" for m in case.get("meds") or []]
    findings = base.get("findings") or []
    lines = []
    if history:
        lines += [history, ""]
    lines += [
        "【病例】",
        f"年龄 {case.get('age')}，性别 {case.get('sex')}，体重 {case.get('weight_kg')}kg，"
        f"肌酐 {case.get('scr_umol')}μmol/L（eGFR {st['patient'].get('egfr')}）",
        f"共病：{('、'.join(case.get('comorbidities') or []) or '未填')}",
        f"过敏史：{('、'.join(case.get('allergies') or []) or '未填')}",
        "【正在用的药】",
    ]
    lines += [f"- {x}" for x in meds[:20]]
    lines.append(f"【规则引擎已查出的风险（{len(findings)} 条，作为事实底稿）】")
    for f in findings[:8]:
        lines.append(f"- [{f.get('level')}] {f.get('title')}｜依据：{str(f.get('evidence_ref') or '')[:60]}")
    lines += ["", "请先用工具核对/补充你认为关键的点（最多 8 步），再按系统提示结构给出结论。"]
    return "\n".join(lines)


def _final_from_digest(messages: list[dict], trace: list[dict], events) -> str:
    """步数用完：把观察摘要交给模型，要求直接给结论（不再调工具）。"""
    try:
        digest = "\n".join("- %s：%s" % (t.get("skill"), str(t.get("observation") or "")[:120]) for t in trace)
        brief = messages[0]["content"] if messages else ""
        msg2 = llm.chat_raw(
            [{"role": "user", "content": brief + "\n\n【本轮工具核对记录】\n" + digest}],
            tools=None, system=SYSTEM + "\n不要再调用工具，直接按结构给出最终结论。",
            max_tokens=700, timeout=120)
        text = str(msg2.get("content") or "").strip()
        events({"type": "final", "text": text, "step": 0})
        return text
    except Exception:
        return "（已达本轮步数上限，按已完成核对给出结论；建议医生复核）"



def _merge_findings(base_findings: list[dict], trace: list[dict]) -> list[dict]:
    """引擎结果为主、模型工具结果补充；同 key/标题只留一条，来源可追溯。"""
    merged: list[dict] = []
    seen: set[str] = set()

    def add(f, source):
        if not isinstance(f, dict):
            return
        key = str(f.get("key") or f.get("issue") or f.get("title") or "").strip()
        if not key or key in seen:
            return
        seen.add(key)
        row = dict(f)
        row.setdefault("source", source)
        merged.append(row)

    # 模型/工具先入为主，规则只补漏：同一 key 时保留 agent 来源
    for t in trace or []:
        for f in (t.get("data") or {}).get("findings") or []:
            add(f, "agent:" + str(t.get("skill") or ""))
    for f in base_findings or []:
        add(f, "rule:engine")
    return merged


def _run_loop(base: dict, case: dict, st: dict, history: str, max_steps: int, events,
              session_id: str = "", case_hash: str = "") -> dict:
    tools = agent_tools.tool_list()
    messages: list[dict] = [{"role": "user", "content": _case_brief(case, st, base, history)}]
    events({"type": "plan", "n_tools": len(tools),
            "tools": [t["function"]["name"] for t in tools][:20],
            "resumed": bool(history),
            "message": "模型已拿到工具清单与历史会话，开始自主决策"})

    trace: list[dict] = []
    try:
        _calls0 = int(llm.stats().get("calls") or 0)
    except Exception:
        _calls0 = 0
    tool_cache: dict[str, tuple] = {}
    loop_t0 = time.perf_counter()
    prev_findings: list[dict] = []
    if session_id and history:
        try:
            prev_findings = (sessions.get(session_id) or {}).get("last_findings") or []
        except Exception:
            prev_findings = []
    final_text = ""
    calls_total = 0
    seen: set[str] = set()

    for step in range(1, max_steps + 1):
        msg = llm.chat_raw(messages, tools=tools, system=SYSTEM, max_tokens=700, timeout=75)
        calls_total += 1
        calls = msg.get("tool_calls") or []
        thought = str(msg.get("content") or "").strip()
        if not calls:
            final_text = str(msg.get("content") or "").strip()
            events({"type": "final", "text": final_text, "step": step})
            break
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        if thought:
            events({"type": "thought", "step": step, "text": thought[:300]})
        specs = []
        for call in calls:
            fn = call.get("function") or {}
            name = str(fn.get("name") or "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            specs.append((call, name, args))
            events({"type": "tool", "step": step, "name": name, "args": args})

        def _run_one(spec):
            call, name, args = spec
            key = name + "|" + json.dumps(args, ensure_ascii=False, sort_keys=True)
            if key in tool_cache:
                obs, summary, ok = tool_cache[key]
                return obs, summary, ok, 0.0, True
            t0 = time.perf_counter()
            obs, summary, ok = agent_tools.execute(name, args, {"st": st})
            ms = round((time.perf_counter() - t0) * 1000, 1)
            tool_cache[key] = (obs, summary, ok)
            return obs, summary, ok, ms, False

        if len(specs) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(specs))) as ex:
                futures = [ex.submit(_run_one, sp) for sp in specs]
                results = [f.result() for f in futures]
        else:
            results = [_run_one(specs[0])] if specs else []

        for (call, name, args), (obs, summary, ok, ms, cached) in zip(specs, results):
            events({"type": "observation", "step": step, "name": name,
                    "ok": ok, "summary": summary, "ms": ms})
            entry = {"step": step, "skill": name, "args": args, "ok": ok,
                     "observation": summary, "ms": ms, "planner": "llm-tool",
                     "thought": thought[:400], "cached": cached,
                     "output": agent_tools.observation_text(obs, limit=700)}
            if isinstance(obs, dict) and isinstance(obs.get("findings"), list) and obs["findings"]:
                entry["data"] = {"findings": obs["findings"][:30]}
            if name in ("allergy_fuzzy", "allergy_intake", "ingredient_agent") and isinstance(obs, dict):
                hits = obs.get("hits") or obs.get("allergy_hits") or []
                if hits:
                    entry.setdefault("data", {})["allergy_hits"] = hits[:10]
            trace.append(entry)
            seen.add(name)
            messages.append({"role": "tool", "tool_call_id": call.get("id") or f"call_{step}",
                             "content": agent_tools.observation_text(obs)})
        else:
            if step == max_steps:
                final_text = _final_from_digest(messages, trace, events)
                break
    if not final_text:
        final_text = _final_from_digest(messages, trace, events)

    result = dict(base)
    result["findings"] = _merge_findings(base.get("findings") or [], trace)
    if not result.get("findings"):
        made = []
        for t in trace:
            for h in (t.get("data") or {}).get("allergy_hits") or []:
                if not isinstance(h, dict):
                    continue
                drug = str(h.get("drug") or h.get("name") or "")
                level = str(h.get("level") or "high")
                if level not in ("high", "medium"):
                    level = "high"
                msg = str(h.get("message") or "").strip() or f"过敏史「{h.get('allergy') or '未注明'}」与在用药「{drug}」冲突"
                made.append({"key": "allergy:" + (drug or str(h.get("allergy") or "")),
                             "level": level, "type": "allergy",
                             "title": f"过敏风险：{drug or '在用药'}", "detail": msg,
                             "drugs": [drug] if drug else [],
                             "evidence_ref": "过敏模糊匹配（Agent 工具）",
                             "priority": 90 if level == "high" else 60})
        if made:
            result["findings"] = made[:10]

    # ---------- 自检 + 最多 2 轮修正 ----------
    verification = selfcheck.check(result, final_text,
                                  tools=[t.get("skill") for t in trace], patient=case)
    rounds = 1
    while not verification["ok"] and rounds <= MAX_VERIFY_ROUNDS:
        events({"type": "verify", "ok": False, "round": rounds,
                "issues": verification["issues"]})
        try:
            fix = llm.chat_raw(
                [{"role": "user", "content": selfcheck.correction_prompt(final_text, verification["issues"])}],
                tools=None, system=SYSTEM, max_tokens=700, timeout=75)
            calls_total += 1
            candidate = str(fix.get("content") or "").strip()
            if not candidate:
                break
            next_ver = selfcheck.check(result, candidate,
                                       tools=[t.get("skill") for t in trace], patient=case)
            if len(next_ver["issues"]) < len(verification["issues"]):
                final_text = candidate
                verification = next_ver
                events({"type": "final", "text": final_text, "step": rounds, "corrected": True})
            rounds += 1
        except Exception:
            break
    events({"type": "verify", "ok": verification["ok"], "round": rounds,
            "issues": verification["issues"]})

    try:
        calls_total = max(calls_total, int(llm.stats().get("calls") or 0) - int(_calls0 or 0))
    except Exception:
        pass
    result["mode"] = "agent"
    result["native"] = {"final": final_text, "steps": trace, "llm_calls": calls_total,
                        "tools_used": sorted(seen), "max_steps": max_steps,
                        "verification": verification}
    result["verification"] = verification
    result.setdefault("stats", {})
    result["stats"].update({"native_steps": len(trace), "native_llm_calls": calls_total,
                            "native_tools": len(seen), "verify_rounds": rounds,
                            "verified": verification["ok"],
                            "agent_seconds": round(time.perf_counter() - loop_t0, 1),
                            "cached_calls": sum(1 for t in trace if t.get("cached"))})
    if prev_findings:
        try:
            def _name(x):
                return str(x.get("title") or x.get("key") or "")

            prev_names = [_name(x) for x in prev_findings if _name(x)]
            cur_names = [_name(x) for x in (result.get("findings") or []) if _name(x)]
            comparison = {
                "added": [t for t in cur_names if t not in prev_names][:10],
                "same": [t for t in cur_names if t in prev_names][:10],
                "resolved": [t for t in prev_names if t not in cur_names][:10],
                "prev_count": len(prev_names), "cur_count": len(cur_names),
            }
            result["comparison"] = comparison
            events({"type": "compare", "comparison": comparison})
        except Exception:
            result.pop("comparison", None)
    if session_id:
        try:
            sessions.append_turn(session_id, case_brief=_case_brief(case, st, base, "")[:400],
                                 final=final_text, findings=result.get("findings") or [],
                                 tools_used=sorted(seen), verification=verification,
                                 case_hash=case_hash)
            result["session_id"] = session_id
        except Exception:
            pass
    return result


def run_agent_native(payload: dict, max_steps: int = MAX_STEPS,
                     emit: Callable[[dict], None] | None = None,
                     session_id: str = "",
                     finalize: Callable[[dict], None] | None = None) -> dict:
    events = emit or (lambda ev: None)
    base = run_agent_rules(payload, max_steps=10, prefer_llm=False)
    # 规则结果秒出：先让界面渲染一版，模型补充核查完成后再整体替换
    events({"type": "draft", "result": base})

    if not llm.status().get("available"):
        base["native"] = {"skipped": "未配置模型，使用确定性规则引擎", "steps": []}
        base["degraded"] = True
        events({"type": "degraded", "message": "未配置模型，使用确定性规则引擎"})
        events({"type": "done", "result": base})
        return base

    try:
        case, st = _ctx(payload)
        chash = _case_hash(payload)
        history = sessions.history_brief(session_id, case_hash=chash) if session_id else ""
        if session_id:
            events({"type": "session", "session_id": session_id,
                    "resumed": bool(history),
                    "case_changed": bool(session_id and not history and sessions.get(session_id))})
        result = _run_loop(base, case, st, history, max_steps, events, session_id, chash)
        if finalize:
            try:
                finalize(result)
            except Exception:
                pass
        events({"type": "done", "result": result})
        return result
    except Exception as e:
        base["native"] = {"final": "", "steps": [], "skipped": f"{type(e).__name__}: {e}",
                          "llm_calls": 0}
        base.setdefault("stats", {})["degraded"] = f"agent 循环失败，已回落规则结果：{e}"
        base["degraded"] = True
        events({"type": "degraded", "message": f"模型循环失败，已回落规则结果：{e}"})
        events({"type": "done", "result": base})
        return base


def stream_agent(payload: dict, max_steps: int = MAX_STEPS, session_id: str = "",
                 finalize: Callable[[dict], None] | None = None):
    q: "queue.Queue[dict | None]" = queue.Queue()

    def worker():
        try:
            run_agent_native(payload, max_steps=max_steps, emit=q.put, session_id=session_id,
                             finalize=finalize)
        except Exception as e:
            q.put({"type": "error", "message": f"{type(e).__name__}: {e}"})
        finally:
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()
    while True:
        ev = q.get()
        if ev is None:
            break
        yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
