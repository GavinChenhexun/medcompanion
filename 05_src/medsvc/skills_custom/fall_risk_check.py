# -*- coding: utf-8 -*-
"""示例自定义技能：把「跌倒风险药物」单独拎出来算一遍（家庭场景最常问的一句）。"""
from medsvc import kb


def register(skill):
    @skill("fall_risk_brief", "统计当前药单里与跌倒相关的药物，并给出可先停/先减的两条方向",
           {"type": "object", "properties": {"meds": {"type": "array"}}, "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        hits = []
        for m in meds:
            g = m.get("generic") if isinstance(m, dict) else m
            drug = kb.BY_GENERIC.get(g or "")
            if drug and drug.get("group") in kb.FALL_RISK_GROUPS:
                hits.append(g)
        sedative = [g for g in hits if (kb.BY_GENERIC.get(g) or {}).get("sedative")]
        return {"ok": bool(hits), "fall_drugs": sorted(set(hits)), "sedatives": sorted(set(sedative)),
                "summary": f"跌倒相关药物 {len(set(hits))} 种，其中镇静类 {len(set(sedative))} 种"
                           + ("；优先评估镇静类" if sedative else "")}
    return ["fall_risk_brief"]
