# -*- coding: utf-8 -*-
"""特色技能：红旗症状筛查。

把「必须马上就医」的情况单独拎出来。这是家庭场景里最该自动化的一步：
老人说不出严重程度，家属不知道该不该跑急诊。
"""
from medsvc import kb


def register(skill):
    @skill("emergency_red_flags",
           "筛查必须立即就医的红旗情况（黑便、跌倒后头部撞击且在用抗栓药、意识改变等）",
           {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"}},
            "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        patient = args.get("patient") or {}
        symptoms = " ".join(patient.get("symptoms") or [])
        groups: set[str] = set()
        for m in meds:
            g = m.get("generic") if isinstance(m, dict) else m
            drug = kb.BY_GENERIC.get(g or "")
            if drug:
                groups.add(drug.get("group"))
        flags = []

        antithrombotic = bool(groups & {"anticoagulant", "DOAC", "antiplatelet"})
        sedative = bool(groups & {"BZD", "Z-drug", "antipsychotic", "opioid", "TCA", "NaSSA"})

        if antithrombotic and "黑便" in symptoms:
            flags.append({"level": "立即", "text": "在用抗栓药 + 黑便：警惕消化道出血，今天就该急诊"})
        if antithrombotic and "跌倒" in symptoms:
            flags.append({"level": "立即", "text": "在用抗栓药 + 近跌倒：若撞到头，需排除颅内出血，不要等"})
        if sedative and any(k in symptoms for k in ("意识", "嗜睡", "糊涂", "谵妄")):
            flags.append({"level": "立即", "text": "在用镇静类药 + 意识改变：可能药物蓄积或感染，需评估"})
        if "胸痛" in symptoms:
            flags.append({"level": "立即", "text": "胸痛：无论是否与用药相关，都应先按急症处理"})
        if "低血糖" in symptoms or "冷汗" in symptoms:
            sug = groups & {"SU", "insulin", "meglitinide"}
            if sug:
                flags.append({"level": "尽快", "text": "在用低血糖高风险药 + 低血糖表现：先补糖，再尽快联系医生调方案"})
        if not flags:
            flags.append({"level": "无", "text": "本次录入的症状里没有红旗信号（仍需家属日常留意）"})

        return {"ok": True, "flags": flags,
                "summary": "；".join(f["text"] for f in flags[:2]) if len(flags) > 1
                           else flags[0]["text"]}
    return ["emergency_red_flags"]
