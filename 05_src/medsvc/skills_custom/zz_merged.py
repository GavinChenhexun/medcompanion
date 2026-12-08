# -*- coding: utf-8 -*-
"""技能合并（最后加载，故可安全地卸载被合并掉的旧技能）。

合并原则：同一个临床问题的多个技能合成一个「伞技能」，外部只看到伞名，内部复用
原有实现（调用其注册函数），因此行为不变、prompt 与返回字段保持兼容。

最终保留的自定义技能：
    allergy_fuzzy   过敏录入理解 + 模糊标准化 + 与药单/化验联动   ← 合并 allergy_intake / allergy_lab_link
    dialect_fuzzy   繁體/粵語/錯字药名 → 标准名
    ingredient_agent 主成分拆解 + 重复/过敏/总量风险             ← 合并 ingredient_profile
    route_profile   给药途径（注射/吸入/外用/口服…）
    food_drug_interaction  饮食-药物
    safety_net      红旗就医 + 症状分诊 + 跌倒风险 + 老年风险画像  ← 合并 4 个
    med_quality     剂量核对 + 减药候选 + 用药负担 + 经济替代      ← 合并 4 个
    family_brief    家属清单 + 漏服处理 + 可复制摘要               ← 合并 3 个
    save_care_note / open_local_file / open_reference
"""
from __future__ import annotations

from medsvc import skills as _skills

_MERGED_AWAY = [
    "allergy_intake", "allergy_lab_link", "ingredient_profile",
    "emergency_red_flags", "symptom_triage", "fall_risk_brief", "elder_risk_profile",
    "dose_verify", "deprescribing_candidates", "drug_burden_score", "cost_alternative",
    "caregiver_checklist", "print_friendly_summary", "missed_dose_advice",
]


def _fn(name: str):
    item = _skills.REGISTRY.get(name)
    return item["fn"] if item else None


def _call(name: str, args: dict) -> dict:
    fn = _fn(name)
    if not fn:
        return {}
    try:
        out = fn(args or {})
        return out if isinstance(out, dict) else {}
    except Exception as e:  # 合并层绝不把异常抛给规划器
        return {"ok": False, "error": f"{name}: {type(e).__name__}: {e}"}


def _sum(results: dict[str, dict], extra: list[str] | None = None) -> str:
    parts = []
    for name, out in results.items():
        text = str((out or {}).get("summary") or "").strip()
        if text:
            parts.append(text)
    for t in extra or []:
        parts.append(t)
    return "；".join(parts)[:200]


def _total_llm(results: dict[str, dict]) -> int:
    total = 0
    for out in results.values():
        try:
            total += int((out or {}).get("llm_calls") or 0)
        except Exception:
            pass
    return total


def register(skill):

    # ---------------------------------------------------------------- 过敏伞
    _orig_allergy = _skills.REGISTRY.get("allergy_fuzzy", {}).get("fn")

    @skill("allergy_fuzzy",
           "过敏一揽子：判药名/类别/过敏表现（含追问）、模糊标准化、与药单和化验联动命中",
           {"type": "object",
            "properties": {"text": {"type": "string"}, "allergies": {"type": "array"},
                           "meds": {"type": "array"}, "labs": {"type": "array"}}})
    def _allergy(args):
        args = dict(args or {})
        text = str(args.get("text") or "").strip()
        intake = _call_from_legacy("allergy_intake", {"text": text}) if text else {}
        results: dict[str, dict] = {}
        if intake:
            results["intake"] = intake

        allergies = list(args.get("allergies") or [])
        if text and not allergies:
            item = (intake.get("items") or [{}])[0] if intake else {}
            std = str(item.get("standard") or "").strip()
            allergies = [std] if std else ([text] if text else [])
        if allergies:
            link = _orig_allergy({"allergies": allergies, "meds": args.get("meds") or []}) if _orig_allergy else {}
            results["link"] = link or {}
        labs = list(args.get("labs") or [])
        if labs and allergies:
            results["lab"] = _call_from_legacy("allergy_lab_link",
                                               {"allergies": allergies, "labs": labs,
                                                "meds": args.get("meds") or []})

        link = results.get("link") or {}
        item = ((intake.get("items") or [{}])[0] if intake else {}) or {}
        lab = results.get("lab") or {}
        out = {
            "ok": True,
            "kind": item.get("kind") or ("class" if (link.get("suggestions") or []) else "unknown"),
            "standard": item.get("standard") or ((link.get("suggestions") or [{}])[0].get("standard")
                                                 if link.get("suggestions") else None),
            "symptom": item.get("symptom") or "",
            "related_classes": item.get("related_classes") or [],
            "ask": item.get("ask") or "",
            "followups": item.get("followups") or [],
            "suggestions": link.get("suggestions") or [],
            "hits": link.get("hits") or [],
            "lab_hits": lab.get("hits") or lab.get("allergy_hits") or [],
            "llm_calls": _total_llm(results),
            "summary": _sum(results),
        }
        if not out["ask"] and out["standard"]:
            out["ask"] = f"你是不是想输入「{out['standard']}」？"
        return out

    # ---------------------------------------------------------------- 安全网
    @skill("safety_net",
           "安全一揽子：红旗就医筛查 + 症状分诊 + 跌倒相关药物 + 老年风险画像",
           {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"},
                                             "symptoms": {"type": "array"}}, "required": ["meds"]})
    def _safety(args):
        args = args or {}
        res = {
            "red_flags": _call_from_legacy("emergency_red_flags", args),
            "triage": _call_from_legacy("symptom_triage", args),
            "fall": _call_from_legacy("fall_risk_brief", args),
            "profile": _call_from_legacy("elder_risk_profile", args),
        }
        return {"ok": True, **res, "llm_calls": _total_llm(res),
                "summary": _sum(res)}

    # ---------------------------------------------------------------- 用药质量
    @skill("med_quality",
           "用药质量一揽子：剂量区间核对 + 减药候选 + 用药负担评分 + 经济替代方向",
           {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"}},
            "required": ["meds"]})
    def _quality(args):
        args = args or {}
        res = {
            "dose": _call_from_legacy("dose_verify", args),
            "deprescribe": _call_from_legacy("deprescribing_candidates", args),
            "burden": _call_from_legacy("drug_burden_score", args),
            "cost": _call_from_legacy("cost_alternative", args),
        }
        return {"ok": True, **res, "llm_calls": _total_llm(res), "summary": _sum(res)}

    # ---------------------------------------------------------------- 家属沟通
    @skill("family_brief",
           "家属沟通一揽子：可执行照护清单 + 漏服处理原则 + 可复制到微信的纯文本摘要",
           {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"},
                                             "findings": {"type": "array"}}, "required": ["meds"]})
    def _family(args):
        args = args or {}
        res = {
            "checklist": _call_from_legacy("caregiver_checklist", args),
            "missed": _call_from_legacy("missed_dose_advice", args),
            "summary": _call_from_legacy("print_friendly_summary", args),
        }
        return {"ok": True, **res, "llm_calls": _total_llm(res), "summary": _sum(res)}

    # ---------------------------------------------------------------- 卸载被合并的旧技能
    for name in _MERGED_AWAY:
        _skills.REGISTRY.pop(name, None)


def _call_from_legacy(name: str, args: dict) -> dict:
    """被合并技能已在本次注册期间从 REGISTRY 移除，这里通过保留的原始函数表调用。"""
    fn = _LEGACY.get(name)
    if not fn:
        return {}
    try:
        out = fn(args or {})
        return out if isinstance(out, dict) else {}
    except Exception as e:
        return {"ok": False, "error": f"{name}: {type(e).__name__}: {e}"}


# 在 register 之前先抓一份旧函数引用（此时它们还都在 REGISTRY 里）
_LEGACY = {name: (_skills.REGISTRY.get(name) or {}).get("fn") for name in _MERGED_AWAY}
_LEGACY = {k: v for k, v in _LEGACY.items() if v}
