# -*- coding: utf-8 -*-
"""老年风险画像：跌倒 / 抗胆碱 / 肾功能 / 镇静 四个维度打分并给一句话解释。"""
from medsvc import kb
from medsvc.engine import acb_burden


def register(skill):
    @skill("elder_risk_profile", "给出跌倒、抗胆碱、肾功能、镇静四个维度的老年风险画像",
           {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"}},
            "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        generics = [m.get("generic") for m in meds if isinstance(m, dict) and kb.BY_GENERIC.get(m.get("generic"))]
        acb = acb_burden(meds)["total"]
        fall = [g for g in generics if kb.BY_GENERIC[g].get("group") in kb.FALL_RISK_GROUPS]
        renal = [g for g in generics if kb.BY_GENERIC[g].get("renal")]
        sed = [g for g in generics if kb.BY_GENERIC[g].get("sedative")]
        dims = {
            "跌倒风险": (len(fall), "、".join(sorted(set(fall))[:3]) or "无"),
            "抗胆碱负荷": (acb, "ACB 总分"),
            "肾功能相关": (len(renal), "、".join(sorted(set(renal))[:3]) or "无"),
            "镇静类": (len(sed), "、".join(sorted(set(sed))[:3]) or "无"),
        }
        level = "高" if (acb >= 4 or len(fall) >= 3) else ("中" if (acb >= 2 or len(fall) >= 1) else "低")
        return {"ok": True, "level": level, "dims": dims,
                "summary": "风险画像：" + level + "（跌倒药 " + str(len(fall)) + " 种 / ACB " + str(acb) + " / 镇静 " + str(len(sed)) + " 种）"}
    return ["elder_risk_profile"]
