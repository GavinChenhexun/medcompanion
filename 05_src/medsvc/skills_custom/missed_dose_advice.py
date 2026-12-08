# -*- coding: utf-8 -*-
"""漏服了怎么办：按药物类别给通用原则（不做个体化剂量建议）。"""
from medsvc import kb

RULES = {
    "anticoagulant": "抗凝药漏服不要自行补双倍；想起时距下次服药近就跳过，并记录告知医生。",
    "DOAC": "漏服若距下次给药不足一半间隔则跳过；不要双倍补服；出血异常及时就医。",
    "antiplatelet": "漏服一次一般想起即补（若未接近下次），但支架术后需告知医生。",
    "SU": "漏服不要补；下一次照常，避免低血糖；出现冷汗心慌先补糖。",
    "insulin": "漏打一针不要自行加倍，监测血糖并联系医生。",
    "meglitinide": "漏服不要补（餐时药），下次随餐正常服。",
    "BZD": "漏服不要补双倍；避免自行加量造成次日跌倒。",
    "Z-drug": "漏服不要补；次日白天困倦时避免驾车与独自行走。",
    "digoxin": "漏服超过 12 小时不要补，按原计划下一次；出现恶心视物发黄需就医。",
    "thyroid": "漏服可当天补，但不要一次吃两片；与早餐间隔 30-60 分钟。",
}


def register(skill):
    @skill("missed_dose_advice", "按药物类别说明漏服后的通用处理原则（不替代医嘱）",
           {"type": "object", "properties": {"meds": {"type": "array"}}, "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        seen, out = set(), []
        for m in meds:
            g = m.get("generic") if isinstance(m, dict) else m
            drug = kb.BY_GENERIC.get(g or "")
            grp = (drug or {}).get("group")
            if grp in RULES and grp not in seen:
                seen.add(grp)
                out.append({"group": grp, "advice": RULES[grp]})
        return {"ok": bool(out), "items": out[:6],
                "summary": (f"给出 {len(out)} 条漏服处理原则" if out else "没有涉及特殊漏服规则的药")}
    return ["missed_dose_advice"]
