# -*- coding: utf-8 -*-
"""规划器：真正的 agent 循环。

    while 还有预算:
        action = 决策(状态)        # 有模型时由模型选技能，否则用规则策略
        obs    = 执行技能(action)   # skills.REGISTRY
        状态   = 吸收(obs)          # 观察结果会影响下一步（例如发现未解析药名就补查）

与原来「固定流水线」的区别：技能是**按观察结果挑的**，不是写死的顺序；
每一步都留痕，可解释、可回放。
"""
from __future__ import annotations

import time
from typing import Any

from . import llm, memory, skills

# 这些技能只有 Agent 循环会跑（固定流水线不做），结果会单独返回给界面
EXTRA_SKILLS = ("safety_net", "med_quality", "family_brief",
                "allergy_fuzzy", "ingredient_agent", "route_profile",
                "food_drug_interaction")
from .agent import intake, intake_report, patient_sheet, propose, verify
from .engine import compute_renal

MAX_STEPS = 10


def _summarize(obs: dict) -> str:
    return str(obs.get("summary") or obs.get("error") or "完成")[:90]


def _rule_policy(st: dict) -> dict:
    """无模型时的确定性策略：顺序固定，但包含三处基于观察的分支。"""
    done = {t["skill"] for t in st["trace"]}
    case, meds = st["case"], st["meds"]

    if "normalize_meds" not in done:
        return {"skill": "normalize_meds", "args": {"meds": [m["raw"] for m in case["meds"]]},
                "reason": "先归一化药名，后面所有判断都依赖它"}
    if "calc_renal" not in done:
        return {"skill": "calc_renal",
                "args": {"age": case["age"], "sex": case["sex"],
                         "weight_kg": case["weight_kg"], "scr_umol": case["scr_umol"]},
                "reason": "肾功能决定剂量与禁忌，必须先算"}
    if "scan_risks" not in done:
        return {"skill": "scan_risks",
                "args": {"meds": meds, "patient": st["patient"], "panel": st["panel"],
                         "allergies": st["allergies"], "adr_history": st["adr"]},
                "reason": "跑规则核查，拿到全部风险后再决定补什么"}

    # 分支一：有药名没确认 → 查单药档案，给候选
    if st["unresolved"] and "lookup_drug" not in done:
        return {"skill": "lookup_drug", "args": {"name": st["unresolved"][0]},
                "reason": f"「{st['unresolved'][0]}」归一化置信度低，先查档案确认"}
    # 分支二：高危药物找替代方向（最多两条，避免刷屏）
    if len(st["alternatives"]) < 2 and st["alt_queue"]:
        drug = st["alt_queue"].pop(0)
        return {"skill": "find_alternative", "args": {"drug": drug},
                "reason": f"{drug} 属高危且可替代，补充替代方向供医生讨论"}
    if "calc_scores" not in done:
        return {"skill": "calc_scores", "args": {"meds": meds, "patient": st["patient"]},
                "reason": "给家属与医生一个可量化的沟通指标"}
    for extra in ("food_drug_interaction", "emergency_red_flags", "drug_burden_score",
                  "dose_verify", "allergy_lab_link", "ingredient_profile"):
        if extra not in done:
            return {"skill": extra, "args": {"meds": meds, "patient": st["patient"]},
                    "reason": "固定流水线不会做的补充检查（饮食冲突/红旗信号/用药负担）"}
    if "memory_compare" not in done:
        return {"skill": "memory_compare",
                "args": {"patient_name": case["name"], "keys": st["keys"]},
                "reason": "比对上次审查，看风险是减少还是新增"}
    if "explain_to_patient" not in done:
        return {"skill": "explain_to_patient", "args": {"findings": st["findings"][:4]},
                "reason": "把结论改写成家属能听懂的话"}
    return {"done": True}


def _llm_policy(st: dict) -> dict | None:
    """有模型时：让模型从技能目录里挑下一步。失败则回落规则策略。"""
    if not llm.status()["available"]:
        return None
    catalog = "\n".join(f"- {c['name']}：{c['description']}" for c in skills.catalog())
    done = [t["skill"] for t in st["trace"]]
    state = (f"已用技能：{done or '无'}\n"
             f"未确认药名：{st['unresolved'] or '无'}\n"
             f"风险数：{len(st['findings'])}（高危 {sum(1 for f in st['findings'] if f['level']=='high')}）\n"
             f"候选替代药品：{st['alt_queue'] or '无'}\n"
             f"已收集替代：{len(st['alternatives'])} 条")
    try:
        raw = llm.narrate(
            "你是一个用药审查 agent 的规划器。根据当前状态，从技能目录里选择**下一步唯一要执行**的技能。"
            "如果信息已足够得出结论，返回 done=true。只输出 JSON："
            '{"skill":"技能名","args":{...},"reason":"一句话中文理由","done":false}',
            f"技能目录：\n{catalog}\n\n当前状态：\n{state}\n\n"
            "注意：scan_risks 的 meds 参数会被系统自动填充，你只需给其他参数；"
            "不要重复执行已用过的技能（除非确实需要复查）。", timeout=45)
        data = llm._json_from(raw)
        if data.get("done"):
            return {"done": True}
        name = data.get("skill")
        if name not in skills.REGISTRY:
            return None
        return {"skill": name, "args": data.get("args") or {},
                "reason": data.get("reason") or "由规划器选择", "planner": "llm"}
    except Exception:
        return None


ONCE_SKILLS = {"normalize_meds", "calc_renal", "scan_risks", "calc_scores",
               "memory_compare", "explain_to_patient"}


def _prepare_args(name: str, args: dict, st: dict) -> dict:
    """规划器（尤其模型）经常给不全参数：这里统一兜底，技能才不会白跑。"""
    case = st["case"]
    a = dict(args or {})
    if name == "scan_risks":
        a.update({"meds": st["meds"], "patient": st["patient"], "panel": st["panel"],
                  "allergies": st["allergies"], "adr_history": st["adr"]})
    elif name == "calc_renal":
        a.update({"age": case["age"], "sex": case["sex"],
                  "weight_kg": case["weight_kg"], "scr_umol": case["scr_umol"]})
    elif name == "calc_scores":
        a.update({"meds": st["meds"], "patient": st["patient"] or case})
    elif name == "find_alternative":
        if not a.get("drug"):
            a["drug"] = (st["alt_queue"][0] if st["alt_queue"]
                         else next((f["drugs"][0] for f in st["findings"]
                                    if f["level"] == "high" and f.get("drugs")), ""))
    elif name == "lookup_drug":
        if not a.get("name"):
            a["name"] = (st["unresolved"][0] if st["unresolved"]
                         else (st["alt_queue"][0] if st["alt_queue"] else ""))
    elif name == "search_knowledge":
        if not a.get("query") and st["findings"]:
            a["query"] = str(st["findings"][0].get("drugs", [""])[0] if st["findings"][0].get("drugs")
                             else st["findings"][0]["title"][:4])
    elif name == "explain_to_patient":
        a.setdefault("findings", st["findings"][:4])
    elif name == "memory_compare":
        a.setdefault("patient_name", case["name"])
        a.setdefault("keys", st["keys"])
    # 自定义技能：统一给通用上下文，作者不用猜参数名
    if name not in {"normalize_meds", "calc_renal", "scan_risks", "find_alternative",
                    "lookup_drug", "search_knowledge", "explain_to_patient", "memory_compare",
                    "calc_scores"}:
        a.setdefault("meds", st["meds"])
        a.setdefault("allergies", case.get("allergies") or [])
        a.setdefault("patient", st["patient"] or case)
        a.setdefault("findings", st["findings"])
    return a


def run_agent(payload: dict, max_steps: int = MAX_STEPS, prefer_llm: bool = True) -> dict:
    from .agent import case_from_payload

    case = case_from_payload(payload)
    if not case["meds"]:
        raise ValueError("请至少录入一条用药记录")

    meds = intake(case)["meds"]                    # 结构化的药单（含剂量/时长/适应证）
    report = intake_report(case)                    # 检验面板 + 过敏史
    st: dict[str, Any] = {
        "case": case, "meds": meds, "panel": report["panel"],
        "allergies": report["allergies"], "adr": report["adr_history"],
        "patient": {}, "findings": [], "unresolved": [], "alternatives": {},
        "alt_queue": [], "keys": [], "trace": [], "scores": {}, "memory": None,
        "skill_results": {},
    }

    for step in range(1, max_steps + 1):
        if step > 3:
            patient = dict(case)
            patient.update(compute_renal(case["age"], case["sex"], case["weight_kg"], case["scr_umol"]))
            patient["frail"] = case.get("frail", False)
            if not st["patient"] or st["patient"].get("egfr") is None:
                st["patient"] = patient
        action = (_llm_policy(st) if (prefer_llm and step > 1) else None) or _rule_policy(st)
        if action.get("done"):
            break
        name = action["skill"]
        # 模型选中了已经做过的「一次性」技能 → 回落到规则策略，避免原地打转
        done_now = {t["skill"] for t in st["trace"]}
        dup_alt = (name == "find_alternative" and any(
            t["skill"] == "find_alternative" and t["observation"].startswith(str((action.get("args") or {}).get("drug", "")))
            for t in st["trace"]))
        if (name in ONCE_SKILLS and name in done_now) or dup_alt:
            action = _rule_policy(st)
            if action.get("done"):
                break
            name = action["skill"]
        args = _prepare_args(name, action.get("args") or {}, st)

        t0 = time.perf_counter()
        obs = skills.call(name, args)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        st["skill_results"][name] = obs
        st["trace"].append({"step": step, "skill": name, "reason": action.get("reason", ""),
                            "planner": action.get("planner", "rules"),
                            "ok": bool(obs.get("ok")), "observation": _summarize(obs), "ms": ms})
        # 患者版措辞是收尾技能，做完即结束
        if name == "explain_to_patient":
            break

        # ---------------- 吸收观察结果 ----------------
        if name == "calc_renal" and obs.get("ok"):
            st["patient"] = {**case, "egfr": obs["egfr"], "crcl": obs["crcl"],
                             "stage": obs["stage"], "frail": case.get("frail", False)}
        elif name == "scan_risks" and obs.get("ok"):
            st["findings"] = obs["findings"]
            st["keys"] = [f["key"] for f in obs["findings"]]
            st["alt_queue"] = [d for f in obs["findings"] if f["level"] == "high"
                               for d in (f.get("drugs") or [])][:2]
            if not st["patient"]:
                st["patient"] = {**case, **compute_renal(case["age"], case["sex"],
                                                         case["weight_kg"], case["scr_umol"])}
        elif name == "normalize_meds" and obs.get("ok"):
            st["unresolved"] = obs.get("unresolved") or []
        elif name == "find_alternative" and obs.get("ok"):
            st["alternatives"][obs["generic"]] = obs.get("alternatives") or []
        elif name == "calc_scores" and obs.get("ok"):
            st["scores"] = obs
        elif name == "memory_compare":
            st["memory"] = obs if obs.get("ok") else {"first_time": True, "summary": obs.get("summary")}
        # 规划器给的技能若参数为空，下一轮由规则策略补齐
    # ---------------- 组装最终结果 ----------------
    proposals = propose(st["findings"], meds, st["patient"] or case)
    proposals = verify(proposals)
    sheet = patient_sheet(case, st["findings"], proposals, report)

    # 记忆：先把「与上次的差异」定下来，再把本次作为新基线写入
    if st["memory"] is None:
        st["memory"] = {"first_time": True, "summary": "该患者没有历史记录，本次已作为基线保存"}
    memory.save(case["name"], st["keys"],
                note=f"{len(st['findings'])} 条风险 / {len(proposals)} 条提案")

    acb = st["scores"].get("acb")
    return {
        "mode": "agent",
        "case": {"case_id": case["case_id"], "name": case["name"], "age": case["age"],
                 "sex": case["sex"], "weight_kg": case["weight_kg"], "frail": case.get("frail", False),
                 "comorbidities": case["comorbidities"], "symptoms": case["symptoms"]},
        "patient": st["patient"] or case,
        "meds": meds,
        "report": {"mode": report["mode"], "error": report["error"], "panel": report["panel"],
                   "allergies": report["allergies"], "adr_history": report["adr_history"],
                   "raw_text": report["raw_text"]},
        "questions": [],
        "findings": st["findings"],
        "proposals": proposals,
        "alternatives": st["alternatives"],
        "scores": {k: v for k, v in st["scores"].items() if k != "summary"},
        "memory": st["memory"],
        "acb": {"total": acb if acb is not None else 0, "contributors": {}},
        "steps": [{"id": t["step"], "name": t["skill"], "status": "done",
                   "detail": t["observation"], "ms": t["ms"]} for t in st["trace"]],
        "trace": st["trace"],
        "patient_sheet": sheet,
        "stats": {
            "n_meds": len(case["meds"]),
            "n_high": sum(1 for f in st["findings"] if f["level"] == "high"),
            "n_medium": sum(1 for f in st["findings"] if f["level"] == "medium"),
            "n_proposals": len(proposals),
            "n_steps": len(st["trace"]),
            "skills": sorted({t["skill"] for t in st["trace"]}),
            "extras": {k: v for k, v in (st.get("skill_results") or {}).items() if k in EXTRA_SKILLS},
            "planner": "llm" if any(t["planner"] == "llm" for t in st["trace"]) else "rules",
            "llm_steps": sum(1 for t in st["trace"] if t["planner"] == "llm"),
            "llm_provider": llm.status().get("label") if llm.status().get("available") else None,
            "llm_model": llm.status().get("text_model") if llm.status().get("available") else None,
            "llm_available": bool(llm.status().get("available")),
            "kb_version": __import__("medsvc.kb", fromlist=["KB_VERSION"]).KB_VERSION,
        },
        "agent": {"max_steps": max_steps, "used_steps": len(st["trace"])},
    }
