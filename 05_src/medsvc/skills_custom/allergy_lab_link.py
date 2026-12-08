# -*- coding: utf-8 -*-
"""联动技能：把「过敏」和「化验异常」分别接到当前在吃的药上。

过敏侧：把过敏名做模糊归一（俗名/别名/同义），再看药单里哪些药属于同一类或含该成分。
化验侧：异常指标 → 受影响药物（血钾/肌酐/INR/血糖/血红蛋白）。
"""
from medsvc import kb
from medsvc.normalize import normalize


def _allergy_targets(allergy: str):
    """一个过敏名对应的 (药组, 具体药名) 集合。"""
    text = (allergy or "").strip()
    groups, drugs = set(), set()
    canon = normalize(text).get("generic")
    if canon and canon in kb.BY_GENERIC:
        drug = kb.BY_GENERIC[canon]
        drugs.add(canon)
        if drug.get("group"):
            groups.add(drug["group"])
    # 常见过敏类别关键词
    KEY = {
        "青霉素": ("penicillin",), "头孢": ("cephalosporin",), "磺胺": ("sulfonamide",),
        "阿司匹林": ("antiplatelet", "NSAID"), "NSAID": ("NSAID",),
        "布洛芬": ("NSAID",), "造影剂": ("contrast",), "碘": ("contrast",),
    }
    for key, gs in KEY.items():
        if key.lower() in text.lower():
            groups.update(gs)
    return groups, drugs


def register(skill):
    @skill("allergy_lab_link", "把过敏史与化验异常分别对到当前在用的药上（模糊匹配过敏名）",
           {"type": "object", "properties": {"meds": {"type": "array"}, "allergies": {"type": "array"},
                                             "labs": {"type": "object"}}, "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        allergies = args.get("allergies") or []
        labs = args.get("labs") or {}
        generics = [m.get("generic") for m in meds if isinstance(m, dict) and m.get("generic")]

        hits = []
        for al in allergies:
            groups, drugs = _allergy_targets(str(al))
            matched = []
            for g in generics:
                drug = kb.BY_GENERIC.get(g) or {}
                if g in drugs or (groups and drug.get("group") in groups):
                    matched.append(g)
            if matched:
                hits.append({"allergy": str(al), "matched": sorted(set(matched))})

        lab_links = []
        rules = {
            "K": ("血钾异常", ["MRA", "ACEI", "ARB", "laxative"], "血钾异常时上述药物需复核"),
            "SCR": ("肌酐升高", ["NSAID", "ACEI", "ARB", "biguanide"], "肾功能下降时需减量或停用"),
            "INR": ("INR 偏高", ["anticoagulant"], "抗凝强度过高，出血风险增加"),
            "GLU": ("血糖异常", ["SU", "insulin", "meglitinide", "SGLT2"], "低血糖或高血糖需调整方案"),
            "HB": ("贫血", ["NSAID", "antiplatelet", "anticoagulant"], "贫血时抗栓药需评估出血"),
        }
        for code, (label, groups, note) in rules.items():
            item = labs.get(code) if isinstance(labs, dict) else None
            if not item or not item.get("abnormal"):
                continue
            hit = [g for g in generics if (kb.BY_GENERIC.get(g) or {}).get("group") in groups]
            if hit:
                lab_links.append({"lab": label, "matched": sorted(set(hit)), "note": note})

        return {"ok": bool(hits or lab_links), "allergy_hits": hits, "lab_hits": lab_links,
                "summary": (f"过敏与用药撞上 {len(hits)} 处，化验异常牵动 {len(lab_links)} 处"
                            if (hits or lab_links) else "过敏与化验未发现与当前用药的直接冲突")}
    return ["allergy_lab_link"]
