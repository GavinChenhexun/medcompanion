# -*- coding: utf-8 -*-
"""症状分诊：把家属描述的常见症状分成「立即就医 / 尽快联系医生 / 观察」三档。"""
from medsvc import kb

IMMEDIATE = {
    "黑便": "消化道出血", "呕血": "消化道出血", "便血": "消化道出血",
    "胸痛": "心血管急症", "呼吸困难": "呼吸/心衰急症", "意识": "意识改变",
    "昏倒": "晕厥", "抽搐": "惊厥", "说不出": "卒中可能", "口角歪": "卒中可能",
    "跌倒撞头": "颅内出血风险", "高热": "感染", "少尿": "急性肾损伤",
}
SOON = {
    "头晕": "低血压或药物副作用", "乏力": "电解质/贫血/药物", "水肿": "心衰或药物",
    "心慌": "心律失常或低血糖", "恶心": "药物或胃病", "便秘": "阿片/抗胆碱副作用",
    "腹泻": "药物或感染", "皮疹": "药物过敏", "肌肉痛": "他汀相关肌病",
    "咳嗽": "ACEI 干咳", "夜尿": "心衰或前列腺", "走路不稳": "跌倒风险",
}


def register(skill):
    @skill("symptom_triage", "按家属描述的症状给出「立即就医 / 尽快联系医生 / 观察」分档建议",
           {"type": "object", "properties": {"symptoms": {"type": "array"}, "meds": {"type": "array"}},
            "required": ["symptoms"]})
    def _run(args: dict) -> dict:
        raw = args.get("symptoms") or []
        if isinstance(raw, str):
            raw = [raw]
        text = " ".join(str(x) for x in raw)
        hit_immediate = [{"symptom": k, "reason": v} for k, v in IMMEDIATE.items() if k in text]
        hit_soon = [{"symptom": k, "reason": v} for k, v in SOON.items() if k in text]
        tier = "立即就医" if hit_immediate else ("尽快联系医生" if hit_soon else "观察")
        return {"ok": bool(hit_immediate or hit_soon), "tier": tier,
                "immediate": hit_immediate, "soon": hit_soon,
                "summary": (f"分诊：{tier}" + ("（" + "、".join(h["symptom"] for h in hit_immediate[:3]) + "）" if hit_immediate else ""))}
    return ["symptom_triage"]
