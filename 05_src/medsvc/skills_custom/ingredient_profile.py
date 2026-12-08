# -*- coding: utf-8 -*-
"""主成分检测：拆出每个药的主成分，检查成分层面的重复、过敏与中成药风险。"""
from medsvc import kb

COMPONENT_WARN = {
    "对乙酰氨基酚": "解热镇痛成分，多个感冒药叠加会超量伤肝",
    "麻黄": "含麻黄碱类，可能升高血压、加快心率",
    "麻黄碱": "升压升心率，高血压/冠心病慎用",
    "甘草": "长期大量可致低钾、水钠潴留、血压升高",
    "大黄": "泻下成分，长期用影响电解质与肾功能",
    "伪麻黄碱": "收缩血管、升高血压",
    "扑尔敏": "第一代抗组胺，嗜睡、抗胆碱负荷",
    "氯苯那敏": "第一代抗组胺，嗜睡、抗胆碱负荷",
    "咖啡因": "与镇静药作用相反，影响睡眠",
    "氨基比林": "老一代解热镇痛药，安全性差",
}


def _ingredients_of(generic):
    drug = kb.BY_GENERIC.get(generic) if generic else None
    if not drug:
        return []
    ing = drug.get("ingredients") or []
    return [str(x) for x in ing] if ing else [generic]


def register(skill):
    @skill("ingredient_profile",
           "拆解每种药的主成分，检查成分重复、过敏命中与中成药成分风险",
           {"type": "object", "properties": {"meds": {"type": "array"}, "allergies": {"type": "array"}},
            "required": ["meds"]})
    def _run(args):
        meds = args.get("meds") or []
        allergies = [str(x) for x in (args.get("allergies") or [])]
        ing_map = {}
        for m in meds:
            g = m.get("generic") if isinstance(m, dict) else m
            if not g or g not in kb.BY_GENERIC:
                continue
            for ing in _ingredients_of(g):
                ing_map.setdefault(ing, []).append(g)

        dups, warns, allergy_hits = [], [], []
        for ing, drugs in ing_map.items():
            uniq = sorted(set(drugs))
            if len(uniq) > 1:
                dups.append({"ingredient": ing, "drugs": uniq,
                             "note": COMPONENT_WARN.get(ing, "多个药含同一成分，注意叠加")})
            if ing in COMPONENT_WARN:
                warns.append({"ingredient": ing, "drugs": uniq, "note": COMPONENT_WARN[ing]})
            for al in allergies:
                if al and (al in ing or ing in al):
                    allergy_hits.append({"allergy": al, "ingredient": ing, "drugs": uniq})

        parts = []
        if dups:
            parts.append("成分重复 %d" % len(dups))
        if warns:
            parts.append("成分需注意 %d" % len(warns))
        if allergy_hits:
            parts.append("过敏命中成分 %d" % len(allergy_hits))
        return {"ok": bool(parts), "duplicates": dups[:5], "warnings": warns[:6],
                "allergy_hits": allergy_hits[:5],
                "summary": ("；".join(parts) if parts else "各药主成分无重复、无过敏命中")}
    return ["ingredient_profile"]
