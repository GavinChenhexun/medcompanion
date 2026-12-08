# -*- coding: utf-8 -*-
"""知识库加载层：全部规则以数据文件形式存在，便于版本管理与审计。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

KB_DIR = Path(__file__).parent / "kb"
_MTIMES: dict[str, float] = {}


def _load(name: str) -> Any:
    with open(KB_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def _load_custom_rules() -> list[dict]:
    """人工新增的规则：kb/custom_rules.json（与 rules_pim.json 同 schema）。"""
    f = KB_DIR / "custom_rules.json"
    if not f.exists():
        return []
    try:
        rows = json.loads(f.read_text(encoding="utf-8-sig"))
        out = []
        for r in rows:
            r.setdefault("source", "自定义（人工补充）")
            r.setdefault("risk_level", "medium")
            r.setdefault("action_type", "reassess_target")
            r.setdefault("evidence_ref", "自定义规则（请在 evidence_ref 填写出处）")
            out.append(r)
        return out
    except Exception:
        return []


def _load_extra_drugs() -> list[dict]:
    """kb/extra_drugs.json：增量药库（含注射剂型 / 主成分 / 给药途径）。

    与基础库同 schema，额外字段 ingredients / route。按 generic 去重：
    基础库里已有的药，只用增量条目的新字段补齐，不覆盖原有判断字段。
    """
    f = KB_DIR / "extra_drugs.json"
    if not f.exists():
        return []
    try:
        rows = json.loads(f.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    if not isinstance(rows, list):
        return []
    base = {d["generic"]: d for d in DRUGS}
    merged: list[dict] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("generic"):
            continue
        g = str(row["generic"]).strip()
        if not g:
            continue
        cur = base.get(g)
        if cur is None:
            DRUGS.append(row)
        else:
            for k, v in row.items():
                if k in ("ingredients", "route", "route_note", "aliases") and v:
                    if k == "aliases":
                        exist = list(cur.get("aliases") or [])
                        for a in v:
                            if a and a not in exist:
                                exist.append(a)
                        cur["aliases"] = exist
                    else:
                        cur.setdefault(k, v)
        merged.append(row)
    return merged


def _build() -> None:
    global DRUGS, RULES, DDI, TAPER, RENAL, ALLERGY, BY_GENERIC, ALIAS
    DRUGS = _load("drugs.json")
    _load_extra_drugs()
    RULES = _load("rules_pim.json") + _load_custom_rules()
    DDI = _load("ddi.json")
    TAPER = _load("taper.json")
    RENAL = {row["generic"]: row["rules"] for row in _load("renal_dose.json")}
    ALLERGY = _load("allergy.json")
    BY_GENERIC = {d["generic"]: d for d in DRUGS}
    ALIAS = {}
    # 先登记所有通用名，再用 setdefault 填别名：基础库（先加载）优先，
    # 增量库里的注射剂不会抢走口服药的品牌别名（如「洛赛克」仍属口服奥美拉唑）。
    for d in DRUGS:
        ALIAS.setdefault(d["generic"], d["generic"])
    for d in DRUGS:
        g = d["generic"]
        for a in d.get("aliases", []):
            if a and a not in ALIAS:
                ALIAS[a] = g
    for f in KB_DIR.glob("*.json"):
        try:
            _MTIMES[f.name] = f.stat().st_mtime
        except OSError:
            pass


def reload() -> dict:
    """重新读盘（配合 Excel 导入 / 人工改 JSON），无需重启服务。"""
    _build()
    try:
        from . import normalize
        normalize.rebuild_index()
    except Exception:
        pass
    return {"ok": True, "rules": len(RULES), "ddi": len(DDI), "drugs": len(DRUGS),
            "taper": len(TAPER), "allergy": len(ALLERGY)}


def maybe_reload() -> bool:
    """文件变了就自动重载（每请求调用一次，开销极小）。"""
    changed = False
    for f in KB_DIR.glob("*.json"):
        try:
            if _MTIMES.get(f.name) != f.stat().st_mtime:
                changed = True
                break
        except OSError:
            continue
    if changed:
        reload()
    return changed


DRUGS: list[dict] = []
RULES: list[dict] = []
DDI: list[dict] = []
TAPER: dict = {}
RENAL: dict = {}
ALLERGY: list[dict] = []
BY_GENERIC: dict = {}
ALIAS: dict = {}
_build()


# 复方/中成药的成分也能被识别（用于成分级重复用药与抗胆碱负荷）
INGREDIENT_TO_GENERIC: dict[str, str] = {
    "氯苯那敏": "氯苯那敏",
    "双氯芬酸": "双氯芬酸",
    "氨茶碱": "茶碱",
    "阿片粉": "可待因",
}

# 视为「同类、不可叠加」的药理组
# 注意：抗血小板药不列入——双联抗血小板在支架术后是合理治疗，
# 由 STOPP3-DOUBLE-ANTITHROMBOTIC 规则按「指征与疗程」判断，而非直接判为重复用药。
DUP_GROUPS: list[str] = [
    "PPI", "NSAID", "BZD", "Z-drug", "statin", "ACEI", "ARB", "SU",
    "antipsychotic", "SSRI", "antihistamine1", "anticholinergic_urinary",
]

# 需要明确适应证的药物组（缺适应证即进入追问）
NEED_INDICATION: list[str] = ["PPI", "BZD", "Z-drug", "antipsychotic", "NSAID"]

# 抗胆碱能组（合并计算负荷）
ANTICHOLINERGIC_GROUPS = {"anticholinergic", "anticholinergic_urinary", "antihistamine1"}

# 跌倒风险相关（FRIDs）
FALL_RISK_GROUPS = {
    "BZD", "Z-drug", "TCA", "SSRI", "NaSSA", "antipsychotic", "opioid",
    "antihistamine1", "anticholinergic", "anticholinergic_urinary",
    "CCB-DHP", "BB", "ACEI", "ARB", "diuretic_loop", "diuretic_thiazide",
    "alpha1", "central_alpha", "nitrate", "SU", "insulin",
}

KB_VERSION = "kb-2026.10"
