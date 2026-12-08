# -*- coding: utf-8 -*-
"""特色技能：用药负担评分（0-100）。

把「药太多、太杂」变成一个能说出口的数字，并拆开告诉你分从哪来。
仅用于沟通与随访对比，不是临床量表。
"""
from medsvc import kb
from medsvc.engine import acb_burden


# 权重：每项都写清楚，方便医生质疑与调整
WEIGHTS = {
    "polypharmacy": 0.30,   # 药数
    "anticholinergic": 0.20,  # 抗胆碱负荷
    "fall_risk": 0.20,      # 跌倒相关药
    "renal": 0.15,          # 主要肾排药
    "sedative": 0.15,       # 镇静类
}


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def register(skill):
    @skill("drug_burden_score",
           "给当前用药算一个 0-100 的「用药负担」分数，并拆出药数/抗胆碱/跌倒/肾排/镇静五个分项",
           {"type": "object", "properties": {"meds": {"type": "array"}}, "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        generics = [m.get("generic") if isinstance(m, dict) else m for m in meds]
        generics = [g for g in generics if g in kb.BY_GENERIC]

        n = len(set(generics))
        acb = acb_burden(meds)["total"]
        fall = sum(1 for g in set(generics) if kb.BY_GENERIC[g].get("group") in kb.FALL_RISK_GROUPS)
        renal = sum(1 for g in set(generics) if kb.BY_GENERIC[g].get("renal"))
        sedative = sum(1 for g in set(generics) if kb.BY_GENERIC[g].get("sedative"))

        parts = {
            "polypharmacy": _clamp(n / 12.0),
            "anticholinergic": _clamp(acb / 8.0),
            "fall_risk": _clamp(fall / 6.0),
            "renal": _clamp(renal / 6.0),
            "sedative": _clamp(sedative / 5.0),
        }
        score = round(sum(parts[k] * WEIGHTS[k] for k in WEIGHTS) * 100)
        top = sorted(parts.items(), key=lambda kv: -kv[1] * WEIGHTS[kv[0]])[:2]
        detail = "、".join(f"{k} {int(v * 100)}" for k, v in top)
        level = "高" if score >= 65 else ("中" if score >= 40 else "低")
        return {
            "ok": True, "score": score, "level": level,
            "parts": {k: round(v * 100) for k, v in parts.items()},
            "counts": {"meds": n, "acb": acb, "fall": fall, "renal": renal, "sedative": sedative},
            "summary": f"用药负担 {score}/100（{level}），主要来自 {detail}",
        }
    return ["drug_burden_score"]
