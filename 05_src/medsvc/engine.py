# -*- coding: utf-8 -*-
"""推理引擎：七个工具全部是纯函数，不调用大模型，可单元测试、可审计。

工具清单
  check_duplicate      重复用药（按药理组 + 成分级）
  check_ddi            药物相互作用（查表，不做推理）
  check_pim            潜在不适当用药（Beers 2023 / STOPP v3 / 中国 2017）
  compute_renal        肌酐清除率与 eGFR 双公式
  check_renal_dose     肾功能剂量调整
  acb_burden           抗胆碱能负荷
  check_indication     适应证与疗程核查
  fall_risk            跌倒风险药物（FRIDs）
  polypharmacy         多重用药计数
"""
from __future__ import annotations

from typing import Any

from . import kb
from .normalize import acb_of, components, groups_of_generic

LEVEL_WEIGHT = {"high": 50, "medium": 30, "low": 15}


# ---------------------------------------------------------------- 基础换算
def compute_renal(age: int, sex: str, weight_kg: float, scr_umol: float) -> dict[str, Any]:
    """肌酐清除率（Cockcroft-Gault）与 eGFR（CKD-EPI 2021）双公式计算。"""
    scr = scr_umol / 88.4  # μmol/L → mg/dL
    female = sex.upper().startswith("F")
    crcl = (140 - age) * weight_kg / (72 * scr) * (0.85 if female else 1.0)

    kappa = 0.7 if female else 0.9
    alpha = -0.241 if female else -0.302
    ratio = scr / kappa
    egfr = 142 * (min(ratio, 1.0) ** alpha) * (max(ratio, 1.0) ** -1.200) * (0.9938 ** age)
    if female:
        egfr *= 1.012

    if egfr >= 90:
        stage = "G1"
    elif egfr >= 60:
        stage = "G2"
    elif egfr >= 45:
        stage = "G3a"
    elif egfr >= 30:
        stage = "G3b"
    elif egfr >= 15:
        stage = "G4"
    else:
        stage = "G5"
    return {
        "crcl": round(crcl, 1),
        "egfr": round(egfr, 1),
        "stage": stage,
        "note": "两个公式结果不一致时以临床综合判断为准",
    }


# ---------------------------------------------------------------- 工具 1：重复用药
def check_duplicate(meds: list[dict]) -> list[dict]:
    findings: list[dict] = []
    # 1) 同一通用名重复出现（跨院/多科各开一份）
    seen: dict[str, list[str]] = {}
    for m in meds:
        g = m.get("generic")
        if g:
            seen.setdefault(g, []).append(m.get("raw", g))
    for g, raws in seen.items():
        if len(raws) > 1:
            findings.append({
                "type": "dup", "key": f"dup:same:{g}", "level": "high",
                "title": f"同一药物重复出现：{g}",
                "detail": f"「{'」「'.join(raws)}」指向同一药物，可能来自不同科室或不同医院，存在叠加过量风险。",
                "drugs": sorted(set(raws)), "evidence_id": f"EV-DUP-SAME-{g}",
                "evidence_ref": "老年人多重用药安全管理专家共识", "confidence": "high",
            })

    # 2) 同类药物叠加（含复方成分）
    bucket: dict[str, dict] = {}
    for m in meds:
        g = m.get("generic")
        if not g:
            continue
        for comp in components(g):
            for grp in groups_of_generic(comp):
                if grp in kb.DUP_GROUPS:
                    bucket.setdefault(grp, {"generics": set(), "meds": set()})
                    bucket[grp]["generics"].add(comp)
                    bucket[grp]["meds"].add(g)
    for grp, info in bucket.items():
        if len(info["generics"]) >= 2:
            gens = sorted(info["generics"])
            findings.append({
                "type": "dup", "key": f"dup:{grp}", "level": "high",
                "title": f"同类药物叠加：{_group_name(grp)}",
                "detail": f"{'、'.join(gens)} 属于同一药理类别，同时使用属于重复治疗，不增加获益而叠加不良反应。",
                "drugs": gens, "evidence_id": f"EV-DUP-{grp}",
                "evidence_ref": "老年人多重用药安全管理专家共识; STOPP/START v3", "confidence": "high",
            })
    return findings


_GROUP_CN = {
    "PPI": "质子泵抑制剂", "NSAID": "非甾体抗炎药", "BZD": "苯二氮䓬类", "Z-drug": "非苯二氮䓬类催眠药",
    "statin": "他汀类", "ACEI": "ACEI 类", "ARB": "ARB 类", "SU": "磺脲类",
    "antiplatelet": "抗血小板药", "antihistamine1": "第一代抗组胺药",
    "anticholinergic_urinary": "抗胆碱能泌尿药",
}


def _group_name(grp: str) -> str:
    return _GROUP_CN.get(grp, grp)


# ---------------------------------------------------------------- 工具 2：相互作用
def check_ddi(meds: list[dict]) -> list[dict]:
    present_generics: dict[str, str] = {}
    present_groups: set[str] = set()
    for m in meds:
        g = m.get("generic")
        if not g:
            continue
        for comp in components(g):
            present_generics.setdefault(comp, g)
            present_groups |= groups_of_generic(comp)

    def hit(token: str) -> str | None:
        if token in present_generics:
            return present_generics[token]
        # 「anticholinergic」代表整个抗胆碱能家族（含泌尿选择性抗胆碱药）
        wanted = {token}
        if token == "anticholinergic":
            wanted |= {"anticholinergic_urinary"}
        if token in present_groups or (present_groups & wanted):
            for g, parent in present_generics.items():
                if groups_of_generic(g) & wanted:
                    return parent
        return None

    findings: list[dict] = []
    for row in kb.DDI:
        a = hit(row["a"])
        b = hit(row["b"])
        if a and b and a != b:
            level = {"contraindicated": "high", "major": "high", "moderate": "medium", "minor": "low"}[row["severity"]]
            findings.append({
                "type": "ddi", "key": f"ddi:{row['a']}|{row['b']}", "level": level,
                "issue": f"ddi:{'|'.join(sorted([a, b]))}",
                "title": f"药物相互作用：{a} × {b}",
                "detail": row["mechanism"] + "。处理建议：" + row["handling"],
                "drugs": [a, b], "evidence_id": f"EV-DDI-{row['a']}-{row['b']}",
                "evidence_ref": row["evidence_ref"], "confidence": "high",
            })
    return findings


# ---------------------------------------------------------------- 工具 3：潜在不适当用药
def _rule_matches(rule: dict, med: dict) -> bool:
    m = rule.get("match", {})
    g = med.get("generic") or ""
    comps = components(g) if g else []
    comp_groups: set[str] = set()
    for c in comps:
        comp_groups |= groups_of_generic(c)
    if m.get("any"):
        return True
    if m.get("drug") and g in m["drug"]:
        return True
    if m.get("group") and comp_groups & set(m["group"]):
        return True
    if m.get("ingredient"):
        # match only if the compound's ingredients include it (already mapped to components)
        names = set(comps) | set(kb.BY_GENERIC.get(g, {}).get("ingredients", []))
        if set(m["ingredient"]) & names:
            return True
    if "acb_gte" in m:
        best = max((acb_of(c) for c in comps), default=0)
        if best >= int(m["acb_gte"]):
            return True
    return False


def _cond_ok(cond: dict, med: dict, patient: dict) -> bool:
    if "min_age" in cond and patient.get("age", 0) < cond["min_age"]:
        return False
    if "min_drug_count" in cond:
        if len({m.get("generic") for m in patient.get("_meds", []) if m.get("generic")}) < cond["min_drug_count"]:
            return False
    if "min_duration_weeks" in cond:
        d = med.get("duration_weeks")
        if d is None or d < cond["min_duration_weeks"]:
            return False
    if "egfr_lt" in cond and patient.get("egfr", 999) >= cond["egfr_lt"]:
        return False
    if "egfr_gte" in cond and patient.get("egfr", 0) < cond["egfr_gte"]:
        return False
    if "with_group" in cond:
        others = set()
        current = med.get("generic") or ""
        current_comps = set(components(current)) if current else set()
        for o in patient.get("_meds", []):
            og = o.get("generic") or ""
            # 被查的这个药不能和自己「联用」：同一条药物记录（或同一通用名）要排除
            if og and (og == current or set(components(og)) == current_comps):
                continue
            for c in components(og):
                others |= groups_of_generic(c)
        if not (others & set(cond["with_group"])):
            return False
    if "without_group" in cond:
        others: set[str] = set()
        for o in patient.get("_meds", []):
            for c in components(o.get("generic") or ""):
                others |= groups_of_generic(c)
        if others & set(cond["without_group"]):
            return False
    if "comorbidity_any" in cond:
        text = " ".join(patient.get("comorbidities", []))
        if not any(k in text for k in cond["comorbidity_any"]):
            return False
    if "requires_indication" in cond:
        if (med.get("indication") or "").strip():
            return False
    if "dose_gte" in cond:
        dg = cond["dose_gte"]
        if med.get("unit") != dg["unit"] or med.get("dose") is None:
            return False
        if med["dose"] < dg["value"]:
            return False
    if "dose_gt" in cond:
        dg = cond["dose_gt"]
        if med.get("unit") != dg["unit"] or med.get("dose") is None:
            return False
        if med["dose"] <= dg["value"]:
            return False
    return True


def check_pim(meds: list[dict], patient: dict) -> list[dict]:
    findings: list[dict] = []
    for rule in kb.RULES:
        if rule.get("match", {}).get("any"):
            if _cond_ok(rule.get("condition", {}), {"duration_weeks": 0}, patient):
                n = len({m.get("generic") for m in meds if m.get("generic")})
                findings.append(_pim_finding(rule, ["共 %d 种药物" % n], f"poly:{n}"))
            continue
        for med in meds:
            if _rule_matches(rule, med) and _cond_ok(rule.get("condition", {}), med, patient):
                findings.append(_pim_finding(rule, [med.get("generic") or med.get("raw")],
                                             f"{rule['rule_id']}:{med.get('generic') or med.get('raw')}"))
    return findings


def _pim_finding(rule: dict, drugs: list[str], suffix: str) -> dict:
    return {
        "type": "pim", "key": f"pim:{rule['rule_id']}:{suffix}", "level": rule.get("risk_level", "medium"),
        "issue": f"pim:{rule['issue']}" if rule.get("issue") else None,
        "title": rule["title"], "detail": rule["recommendation"], "drugs": drugs,
        "evidence_id": f"EV-{rule['rule_id']}", "evidence_ref": rule.get("evidence_ref", ""),
        "confidence": "high", "action_type": rule.get("action_type"),
        "taper_id": rule.get("taper_id"), "source": rule.get("source", ""),
    }


# ---------------------------------------------------------------- 工具 5：肾功能剂量
def check_renal_dose(meds: list[dict], patient: dict) -> list[dict]:
    egfr = patient.get("egfr", 999)
    findings: list[dict] = []
    for med in meds:
        g = med.get("generic")
        for row in kb.RENAL.get(g, []):
            if egfr < row["egfr_lt"]:
                findings.append({
                    "type": "renal", "key": f"renal:{g}:{row['egfr_lt']}", "level": "high" if row["level"] in ("禁用", "避免") else "medium",
                    "title": f"肾功能不全需调整：{g}",
                    "detail": f"患者 eGFR {egfr} mL/min/1.73m²，该药说明书要求 eGFR < {row['egfr_lt']} 时{row['level']}：{row['action']}",
                    "drugs": [g], "evidence_id": f"EV-RENAL-{g}-{row['egfr_lt']}",
                    "evidence_ref": f"{g} 说明书（肾功能不全项）", "confidence": "high",
                })
                break
    return findings


# ---------------------------------------------------------------- 工具 6：抗胆碱负荷
def acb_burden(meds: list[dict]) -> dict[str, Any]:
    """每个药只按「主成分与拆解成分中较高者」计一次，避免复方与成分重复相加。"""
    total = 0
    contributors: dict[str, int] = {}
    for m in meds:
        comps = components(m.get("generic") or "")
        scored = sorted(((c, acb_of(c)) for c in comps), key=lambda x: -x[1])
        if not scored or scored[0][1] == 0:
            continue
        name, score = scored[0]
        total += score
        contributors[name] = max(contributors.get(name, 0), score)
    return {"total": total, "contributors": contributors, "high": total >= 3}


# ---------------------------------------------------------------- 工具 7：适应证与疗程
def check_indication(meds: list[dict], patient: dict) -> list[dict]:
    findings: list[dict] = []
    for med in meds:
        g = med.get("generic")
        drug = kb.BY_GENERIC.get(g or "")
        if not drug:
            continue
        if drug["group"] in kb.NEED_INDICATION and not (med.get("indication") or "").strip():
            findings.append({
                "type": "indication", "key": f"indication:{g}", "level": "medium",
                "title": f"缺少明确适应证：{g}",
                "detail": f"{g} 未见记录适应证与计划疗程，无法判断是否仍需继续使用；建议与患者/医师确认后决定是否降阶。",
                "drugs": [g], "evidence_id": f"EV-IND-{g}",
                "evidence_ref": "老年人多重用药安全管理专家共识", "confidence": "medium",
            })
    return findings


# ---------------------------------------------------------------- 跌倒风险
def fall_risk(meds: list[dict], patient: dict) -> list[dict]:
    hits: list[str] = []
    for m in meds:
        g = m.get("generic")
        if not g:
            continue
        if groups_of_generic(g) & kb.FALL_RISK_GROUPS:
            hits.append(g)
    symptoms = " ".join(patient.get("symptoms", []))
    if len(hits) >= 3 or ("跌倒" in symptoms and hits):
        return [{
            "type": "fall", "key": "fall:frids", "level": "high",
            "title": f"跌倒风险药物共 {len(hits)} 种",
            "detail": f"{'、'.join(sorted(set(hits)))} 均与跌倒风险相关（镇静、体位性低血压或低血糖）；"
                      f"患者症状记录为「{symptoms or '无'}」，建议优先评估镇静类与降压类药物的必要性。",
            "drugs": sorted(set(hits)), "evidence_id": "EV-FALL-FRIDS",
            "evidence_ref": "AGS Beers Criteria 2023; STOPP/START v3", "confidence": "high",
        }]
    return []


# ---------------------------------------------------------------- 工具 8：过敏与不良反应史
def check_allergy(meds: list[dict], allergies: list[str], adr_history: list[dict]) -> list[dict]:
    """过敏史与既往不良反应史是一次性的硬约束，优先级高于所有常规规则。"""
    findings: list[dict] = []
    for a in allergies or []:
        rule = next((r for r in kb.ALLERGY if r["allergy"] and r["allergy"] in a), None)
        if not rule:
            continue
        hit: list[str] = []
        for m in meds:
            g = m.get("generic")
            if not g:
                continue
            for comp in components(g):
                if comp in rule.get("match_drugs", []) or (groups_of_generic(comp) & set(rule.get("match_groups", []))):
                    hit.append(g)
                    break
        if hit:
            findings.append({
                "type": "allergy", "key": f"allergy:{rule['allergy']}", "level": "high",
                "title": f"过敏禁忌：{rule['label']}，仍在服用 {'、'.join(sorted(set(hit)))}",
                "detail": f"患者记录「{a}」过敏，当前药单中 {'、'.join(sorted(set(hit)))} 属于同一类/同一药物。"
                          + rule.get("cross_note", "").rstrip("。") + "。立即与医师核实，确认后须停用并更换替代方案。",
                "drugs": sorted(set(hit)), "evidence_id": f"EV-ALLERGY-{rule['allergy']}",
                "evidence_ref": rule.get("evidence_ref", ""), "confidence": "high",
                "action_type": "stop",
            })
    for adr in adr_history or []:
        drug, reaction = adr.get("drug", ""), adr.get("reaction", "")
        if not drug:
            continue
        for m in meds:
            g = m.get("generic")
            if not g:
                continue
            same = g == drug or (kb.BY_GENERIC.get(drug, {}).get("group") and
                                 kb.BY_GENERIC.get(drug, {}).get("group") == kb.BY_GENERIC.get(g, {}).get("group"))
            if same:
                findings.append({
                    "type": "allergy", "key": f"adr:{drug}", "level": "medium",
                    "title": f"既往不良反应史：{drug} 曾出现{reaction}",
                    "detail": f"同一药物或其同一药理类别（{g}）再次使用有复发风险，建议换用其他类别。",
                    "drugs": [g], "evidence_id": f"EV-ADR-{drug}",
                    "evidence_ref": "药品说明书; 老年人多重用药安全管理专家共识", "confidence": "high",
                    "action_type": "switch",
                })
    return findings


# ---------------------------------------------------------------- 工具 9：检验异常 × 用药
LAB_RULES: list[dict] = [
    {"code": "K", "status": "low", "groups": ["digoxin"], "level": "high",
     "title": "低钾血症合并地高辛",
     "detail": "低钾显著增加地高辛中毒与恶性心律失常风险；应先纠正血钾（目标 4.0-5.0 mmol/L）再评估地高辛剂量。",
     "action": "monitor", "ref": "地高辛说明书; DDInter 2.0"},
    {"code": "K", "status": "low", "groups": ["diuretic_loop", "diuretic_thiazide"], "level": "medium",
     "title": "低钾血症合并利尿剂",
     "detail": "利尿剂致钾丢失，当前血钾偏低，需评估补钾或调整利尿方案，并排查同时使用的排钾药物。",
     "action": "monitor", "ref": "利尿剂说明书"},
    {"code": "K", "status": "low", "drugs": ["复方甘草片"], "level": "high",
     "title": "低钾血症合并含甘草制剂",
     "detail": "甘草酸致假性醛固酮增多、排钾；与利尿剂或地高辛叠加可致严重低钾与心律失常。建议停用甘草制剂。",
     "action": "stop", "ref": "中国老年人潜在不适当用药判断标准(2017年版)"},
    {"code": "K", "status": "high", "groups": ["MRA", "ACEI", "ARB"], "level": "high",
     "title": "高钾血症合并保钾药物",
     "detail": "血钾偏高时继续使用保钾利尿剂或 RAS 抑制剂有高钾危象风险，需复查血钾与肾功能并评估调整。",
     "action": "reduce", "ref": "药品说明书"},
    {"code": "NA", "status": "low", "groups": ["SSRI", "diuretic_thiazide"], "level": "medium",
     "title": "低钠血症合并 SSRI/噻嗪类",
     "detail": "SSRI 与噻嗪类均可致低钠血症，老年人风险更高；需监测血钠并评估替代方案。",
     "action": "monitor", "ref": "STOPP/START v3"},
    {"code": "HB", "status": "low", "groups": ["anticoagulant", "DOAC", "antiplatelet"], "level": "high",
     "title": "贫血状态下使用抗栓药物",
     "detail": "血红蛋白偏低时抗栓治疗的出血耐受性下降，需评估出血来源（尤其消化道）与抗栓强度。",
     "action": "reassess_target", "ref": "STOPP/START v3"},
    {"code": "PLT", "status": "low", "groups": ["anticoagulant", "DOAC", "antiplatelet"], "level": "high",
     "title": "血小板降低时使用抗栓药物",
     "detail": "血小板计数偏低叠加抗栓药物显著增加出血风险，需与医师确认是否调整方案。",
     "action": "reassess_target", "ref": "药品说明书"},
    {"code": "ALT", "status": "high", "groups": ["statin"], "level": "medium",
     "title": "转氨酶升高合并他汀",
     "detail": "转氨酶升高需鉴别他汀相关肝损与其他病因；超过正常上限 3 倍时通常需停药并复查。",
     "action": "monitor", "ref": "他汀说明书; 血脂异常防治指南"},
    {"code": "CK", "status": "high", "groups": ["statin"], "level": "medium",
     "title": "肌酸激酶升高合并他汀",
     "detail": "需排查他汀相关肌病，询问肌痛、乏力症状，必要时停药观察。",
     "action": "monitor", "ref": "他汀说明书"},
    {"code": "HBA1C", "status": "low", "groups": ["SU", "insulin"], "level": "high",
     "title": "血糖控制过严（HbA1c 偏低）合并磺脲类/胰岛素",
     "detail": "老年人 HbA1c 偏低提示过度治疗，低血糖风险显著增加；建议放宽血糖目标并简化降糖方案。",
     "action": "reduce", "ref": "AGS Beers Criteria 2023; 中国老年糖尿病诊疗指南"},
    {"code": "GLU", "status": "low", "groups": ["SU", "insulin"], "level": "high",
     "title": "低血糖合并磺脲类/胰岛素",
     "detail": "已出现低血糖，需立即评估降糖方案强度，老年人低血糖可致跌倒、认知损害与心血管事件。",
     "action": "reduce", "ref": "中国老年糖尿病诊疗指南"},
    {"code": "INR", "status": "high", "groups": ["anticoagulant"], "level": "high",
     "title": "INR 超出治疗窗",
     "detail": "INR 偏高提示出血风险增加，需评估华法林剂量与近期用药变化（含抗生素、中成药）。",
     "action": "reduce", "ref": "华法林说明书"},
    {"code": "ALB", "status": "low", "groups": ["anticoagulant"], "level": "medium",
     "title": "低白蛋白合并高蛋白结合率药物",
     "detail": "白蛋白偏低时华法林游离药物浓度升高，抗凝作用增强，需下调剂量并加密监测 INR。",
     "action": "reduce", "ref": "华法林说明书"},
]


def check_labs(panel: dict | None, meds: list[dict]) -> list[dict]:
    """检验异常 × 当前用药的交叉规则。"""
    if not panel:
        return []
    findings: list[dict] = []
    groups: set[str] = set()
    generics: set[str] = set()
    for m in meds:
        g = m.get("generic")
        if not g:
            continue
        for comp in components(g):
            generics.add(comp)
            groups |= groups_of_generic(comp)
    for rule in LAB_RULES:
        item = next((i for i in panel.get("items", [])
                     if i["code"] == rule["code"] and i["status"] == rule["status"]), None)
        if not item:
            continue
        matched_drugs = sorted(generics & set(rule.get("drugs", [])))
        if not matched_drugs:
            matched_drugs = sorted({m.get("generic") for m in meds
                                    if m.get("generic") and groups_of_generic(m["generic"]) & set(rule.get("groups", []))})
        if not matched_drugs:
            continue
        findings.append({
            "type": "lab", "key": f"lab:{rule['code']}:{rule['status']}:{rule['title']}",
            "level": rule["level"],
            "title": f"{rule['title']}（{item['name']} {item['value']:g} {item['unit']}）",
            "detail": rule["detail"],
            "drugs": matched_drugs, "evidence_id": f"EV-LAB-{rule['code']}-{rule['status']}",
            "evidence_ref": rule["ref"], "confidence": "high", "action_type": rule["action"],
        })
    return findings


# ---------------------------------------------------------------- 工具 10：个体化治疗目标
def goal_targets(patient: dict, panel: dict | None = None) -> list[dict]:
    """高龄/衰弱者的血糖与血压目标应放宽，这是「该减药」而不是「该加药」的依据。"""
    findings: list[dict] = []
    aged = patient.get("age", 0) >= 80 or patient.get("frail")
    if not aged or not panel:
        return findings
    hba1c = next((i for i in panel.get("items", []) if i["code"] == "HBA1C"), None)
    if hba1c and hba1c["value"] < 7.0:
        findings.append({
            "type": "goal", "key": "goal:hba1c", "level": "medium",
            "title": f"高龄/衰弱者 HbA1c {hba1c['value']:g}% 目标过严",
            "detail": "对 80 岁以上或衰弱老年人，HbA1c 目标可放宽至 7.5%-8.0%，"
                      "以避免低血糖、跌倒与多重用药；据此可简化降糖方案。",
            "drugs": [], "evidence_id": "EV-GOAL-HBA1C",
            "evidence_ref": "中国老年糖尿病诊疗指南; AGS Beers Criteria 2023",
            "confidence": "high", "action_type": "reassess_target",
        })
    return findings


# ---------------------------------------------------------------- 去重合并
def _dedupe(findings: list[dict]) -> list[dict]:
    """同一规则对多个药触发、或同一临床问题被多套标准命中时，合并为一条并保留全部出处。"""
    merged: dict[str, dict] = {}
    for f in findings:
        key = f.get("issue") or f["evidence_id"]
        if key not in merged:
            merged[key] = dict(f)
            merged[key]["keys"] = [f["key"]]
            merged[key]["evidence_refs"] = [f["evidence_ref"]] if f.get("evidence_ref") else []
            merged[key]["sources"] = [f["source"]] if f.get("source") else []
            continue
        cur = merged[key]
        if f["key"] not in cur["keys"]:
            cur["keys"].append(f["key"])
        cur["drugs"] = sorted(set(cur.get("drugs", [])) | set(f.get("drugs", [])))
        if f.get("evidence_ref") and f["evidence_ref"] not in cur["evidence_refs"]:
            cur["evidence_refs"].append(f["evidence_ref"])
        if f.get("source") and f["source"] not in cur["sources"]:
            cur["sources"].append(f["source"])
        if LEVEL_WEIGHT.get(f["level"], 0) > LEVEL_WEIGHT.get(cur["level"], 0):
            cur["level"] = f["level"]
        cur["priority"] = max(cur.get("priority", 0), f.get("priority", 0))
    for cur in merged.values():
        cur["evidence_ref"] = "；".join(cur.pop("evidence_refs")) or ""
        n_src = len(cur.pop("sources"))
        if n_src > 1:
            cur["title"] = cur["title"] + f"（{n_src} 套标准一致命中）"
    return list(merged.values())


# ---------------------------------------------------------------- 汇总


_FAMILY = {
    "allergy": ("立即核对并联系开药医生，确认是否停用或换药；不要自己把全部药停掉。",
                "这个药能不能换成不过敏的？我记录的过敏史要不要写进病历？"),
    "duplicate": ("把重复的两条合成一种，按医生原来开的剂量吃，不要两种一起吃。",
                  "这两个是不是同一种药？一天总量到底是多少？"),
    "ddi": ("先不要自行调整，把两种药的名字记下来问医生或药师；留意出血、头晕、心慌等表现。",
            "这两种药能一起吃吗？需要减量或换药吗？要查什么指标？"),
    "pim": ("下次复诊时带着药单问医生，能不能减量或换成更安全的药；不要自行停。",
            "这个药在老人身上能不能减量或换掉？"),
    "renal": ("按医生根据肾功能调整后的剂量吃；如果没人调整过，先联系医生确认。",
              "现在这个肾功能，剂量要不要减？多久复查一次？"),
    "lab": ("近期复查相关化验；如果出现乏力、心慌、恶心等表现，及时就医。",
            "这个化验值和现在吃的药有关吗？需要复查哪几项？"),
    "goal": ("和医生确认适合这位老人的目标值，不要按年轻人的标准硬控。",
             "血压、血糖控制在多少算合适？"),
    "indication": ("把「为什么吃这个药」记下来，复诊时和医生核对是否还需要。",
                   "这个药是治什么的？还需要继续吃吗？"),
    "fall": ("起床、起夜慢一点，走道留灯；把安眠药、降压药和医生核对一下。",
             "这些药会不会让人头晕、容易跌倒？"),
    "acb": ("留意便秘、口干、记性变差；复诊时问医生能不能减少这类药。",
            "能不能把抗胆碱作用强的药换掉？"),
}


def _family_copy(f: dict) -> dict:
    now, ask = _FAMILY.get(str(f.get("type") or ""),
                           ("把这条记下来，复诊时带给医生看；不要自行停药或加量。",
                            "这个风险要紧吗？接下来该怎么处理？"))
    return {"why": str(f.get("detail") or f.get("title") or ""), "now": now, "ask": ask}


def run_all(meds: list[dict], patient: dict, panel: dict | None = None,
            allergies: list[str] | None = None, adr_history: list[dict] | None = None) -> list[dict]:
    patient = dict(patient)
    patient["_meds"] = meds
    findings: list[dict] = []
    findings += check_allergy(meds, allergies or [], adr_history or [])
    findings += check_duplicate(meds)
    findings += check_ddi(meds)
    findings += check_pim(meds, patient)
    findings += check_renal_dose(meds, patient)
    findings += check_labs(panel, meds)
    findings += goal_targets(patient, panel)
    findings += check_indication(meds, patient)
    findings += fall_risk(meds, patient)
    acb = acb_burden(meds)
    if acb["high"]:
        findings.append({
            "type": "acb", "key": "acb:high", "level": "high",
            "title": f"抗胆碱能负荷偏高（ACB = {acb['total']}）",
            "detail": "贡献药物：" + "、".join(f"{k}({v}分)" for k, v in acb["contributors"].items())
                      + "。ACB ≥ 3 分与认知下降、谵妄、便秘、尿潴留及跌倒相关。",
            "drugs": list(acb["contributors"]), "evidence_id": "EV-ACB-SCALE",
            "evidence_ref": "Anticholinergic Cognitive Burden Scale", "confidence": "high",
        })
    for f in findings:
        f["priority"] = _priority(f, patient)
        # 说明书级「禁用/避免」是最高确定性、最高可执行性的结论，优先级置顶
        if f["type"] == "renal" and ("禁用" in f["detail"] or "避免" in f["detail"]):
            f["priority"] = max(f["priority"], 96.0)
    findings = _dedupe(findings)
    for f in findings:
        f["family"] = _family_copy(f)
    findings.sort(key=lambda x: (-x["priority"], x["type"]))
    return findings


def _priority(f: dict, patient: dict) -> float:
    """可解释的优先级打分：风险等级 + 证据强度 + 症状相关性（权重可在前端调整）。"""
    base = LEVEL_WEIGHT.get(f["level"], 20)
    strength = {"high": 20, "medium": 12, "low": 6}.get(f["confidence"], 10)
    symptoms = " ".join(patient.get("symptoms", []))
    symptom_fit = 0
    if "跌倒" in symptoms and f["type"] in ("fall", "acb", "dup", "pim"):
        symptom_fit = 15
    if "低血糖" in symptoms and f["type"] in ("pim", "ddi"):
        symptom_fit = max(symptom_fit, 15)
    taper_bonus = 5 if f.get("taper_id") else 0
    # 过敏禁忌是硬约束，永远排在第一位
    allergy_bonus = 30 if f["type"] == "allergy" and "过敏" in f["title"] else 0
    return round(min(100, base + strength + symptom_fit + taper_bonus + allergy_bonus), 1)
