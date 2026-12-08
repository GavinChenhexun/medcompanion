# -*- coding: utf-8 -*-
"""技能注册表（Skill Registry）。

每个 skill 都有：名称、给规划器看的描述、JSON Schema 参数、执行函数。
规划器（planner.py）在循环里挑选 skill、读观察结果、决定下一步。

设计原则不变：**skill 的输出是事实，不是判断**；判断仍由 engine 的规则给出。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any, Callable

from . import kb
from .engine import acb_burden, compute_renal, run_all
from .normalize import components, groups_of_generic, normalize

REGISTRY: dict[str, dict] = {}
CUSTOM_DIR = Path(__file__).parent / "skills_custom"
_DISABLED_FILE = Path.home() / ".anxin" / "skills_disabled.json"
_TOUCHED_FILE = Path.home() / ".anxin" / "skills_touched.json"
_DEFAULT_OFF_FILE = CUSTOM_DIR / "_default_off.json"


def load_disabled() -> set[str]:
    try:
        return set(json.loads(_DISABLED_FILE.read_text(encoding="utf-8-sig")))
    except Exception:
        return set()


def save_disabled(names: set[str]) -> None:
    _DISABLED_FILE.parent.mkdir(parents=True, exist_ok=True)
    _DISABLED_FILE.write_text(json.dumps(sorted(names), ensure_ascii=False, indent=1), encoding="utf-8")


DISABLED: set[str] = load_disabled()


def _read_json_list(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return [str(x) for x in data] if isinstance(data, list) else []
    except Exception:
        return []


def apply_default_off() -> None:
    """新技能可以预设为关闭：用户没手动动过的，保持关闭。"""
    for name in _read_json_list(_DEFAULT_OFF_FILE):
        if name in REGISTRY and name not in _read_json_list(_TOUCHED_FILE):
            DISABLED.add(name)
    save_disabled(DISABLED)


def _mark_touched(name: str) -> None:
    touched = _read_json_list(_TOUCHED_FILE)
    if name not in touched:
        touched.append(name)
        try:
            _TOUCHED_FILE.parent.mkdir(parents=True, exist_ok=True)
            _TOUCHED_FILE.write_text(json.dumps(touched, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass


def set_enabled(name: str, enabled: bool) -> dict:
    if enabled:
        DISABLED.discard(name)
    else:
        DISABLED.add(name)
    _mark_touched(name)
    save_disabled(DISABLED)
    return {"ok": True, "name": name, "enabled": enabled, "active": len(REGISTRY) - len(DISABLED & set(REGISTRY))}


def skill(name: str, desc: str, params: dict):
    def deco(fn: Callable[[dict], dict]):
        REGISTRY[name] = {"name": name, "description": desc, "parameters": params, "fn": fn}
        return fn
    return deco


def catalog() -> list[dict]:
    """给 LLM 规划器看的精简目录。"""
    return [{"name": s["name"], "description": s["description"], "parameters": s["parameters"]}
            for s in REGISTRY.values() if s["name"] not in DISABLED]


def describe() -> list[dict]:
    """给界面看的技能清单（含来源、参数与是否可被规划器调用）。"""
    return [{"name": s["name"], "description": s["description"],
             "parameters": s.get("parameters") or {},
             "source": "custom" if s["name"] in CUSTOM_LOADED else "builtin",
             "enabled": s["name"] not in DISABLED}
            for s in REGISTRY.values()]


def load_custom_skills() -> list[str]:
    """自动加载 medsvc/skills_custom/*.py 里注册的技能（文件名以 _ 开头的跳过）。"""
    loaded: list[str] = []
    if not CUSTOM_DIR.exists():
        return loaded
    for f in sorted(CUSTOM_DIR.glob("*.py")):
        if f.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"medsvc_custom_{f.stem}", f)
            mod = importlib.util.module_from_spec(spec)
            assert spec and spec.loader
            spec.loader.exec_module(mod)
            if hasattr(mod, "register"):
                names = mod.register(skill) or []
                loaded.extend(names if isinstance(names, list) else [])
        except Exception as e:
            print(f"[skills] 加载 {f.name} 失败：{e}")
    return loaded


CUSTOM_LOADED: list[str] = []
BUILTIN_NAMES: set[str] = set()


def reload_custom() -> list[str]:
    """重新扫描 skills_custom/：先卸载旧的自定义技能，再加载新的。"""
    global CUSTOM_LOADED
    for name in list(CUSTOM_LOADED):
        REGISTRY.pop(name, None)
    CUSTOM_LOADED = load_custom_skills()
    apply_default_off()
    return CUSTOM_LOADED


def _normalize_args(args: dict) -> dict:
    """技能作者不用关心药名写法：这里统一把 generic 解析成通用名，并补上 raw。"""
    from .normalize import normalize
    meds = args.get("meds")
    if not isinstance(meds, list):
        return args
    fixed = []
    for m in meds:
        if isinstance(m, dict):
            raw = str(m.get("raw") or m.get("generic") or "")
            g = m.get("generic")
            if not (g and g in kb.BY_GENERIC):
                g = normalize(raw)["generic"]
            fixed.append({**m, "raw": raw, "generic": g or m.get("generic")})
        else:
            raw = str(m)
            fixed.append({"raw": raw, "generic": normalize(raw)["generic"]})
    args = {**args, "meds": fixed}
    return args


def call(name: str, args: dict) -> dict:
    if name not in REGISTRY:
        return {"ok": False, "error": f"未知技能：{name}"}
    try:
        return REGISTRY[name]["fn"](_normalize_args(args or {}))
    except Exception as e:  # 技能失败不能拖垮整个循环
        return {"ok": False, "error": f"{name} 执行失败：{e}"}


# ---------------------------------------------------------------- 1 归一化
@skill("normalize_meds", "把原始药名（含商品名/剂量频次）归一化为通用名，并拆解复方成分",
       {"type": "object", "properties": {"meds": {"type": "array", "items": {"type": "string"}}},
        "required": ["meds"]})
def s_normalize(args: dict) -> dict:
    out, unresolved = [], []
    for raw in args.get("meds") or []:
        n = normalize(str(raw))
        item = {"raw": raw, "generic": n["generic"], "confidence": n["confidence"],
                "components": components(n["generic"]) if n["generic"] else []}
        out.append(item)
        if not n["generic"] or n["confidence"] < 0.78:
            unresolved.append(raw)
    return {"ok": True, "meds": out, "unresolved": unresolved,
            "summary": f"{len(out)} 条记录，{len(out)-len(unresolved)} 条已归一化"}


# ---------------------------------------------------------------- 2 肾功能
@skill("calc_renal", "用 Cockcroft-Gault 与 CKD-EPI 双公式计算肌酐清除率与 eGFR",
       {"type": "object", "properties": {"age": {"type": "integer"}, "sex": {"type": "string"},
                                         "weight_kg": {"type": "number"}, "scr_umol": {"type": "number"}},
        "required": ["age", "sex", "weight_kg", "scr_umol"]})
def s_renal(args: dict) -> dict:
    r = compute_renal(int(args["age"]), str(args["sex"]), float(args["weight_kg"]), float(args["scr_umol"]))
    return {"ok": True, **r, "summary": f"eGFR {r['egfr']}（{r['stage']}），CrCl {r['crcl']}"}


# ---------------------------------------------------------------- 3 风险扫描
@skill("scan_risks", "对整张药单跑规则核查：重复用药、相互作用、不适当用药、肾功能剂量、过敏、检验交叉、抗胆碱负荷",
       {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"},
                                         "panel": {"type": "object"}, "allergies": {"type": "array"}},
        "required": ["meds"]})
def s_scan(args: dict) -> dict:
    findings = run_all(args["meds"], args.get("patient") or {},
                       panel=args.get("panel"), allergies=args.get("allergies"),
                       adr_history=args.get("adr_history"))
    high = [f for f in findings if f["level"] == "high"]
    return {"ok": True, "findings": findings,
            "summary": f"命中 {len(findings)} 条风险，其中高危 {len(high)} 条"}


# ---------------------------------------------------------------- 4 单药档案
@skill("lookup_drug", "查一种药的档案：ATC、药理类别、抗胆碱负荷、是否肾排、CYP 途径、命中的规则与相互作用",
       {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]})
def s_lookup(args: dict) -> dict:
    g = normalize(str(args.get("name", "")))["generic"]
    drug = kb.BY_GENERIC.get(g or "")
    if not drug:
        return {"ok": False, "summary": f"字典中没有「{args.get('name')}」"}
    rules = [r["title"] for r in kb.RULES if r.get("match", {}).get("group")
             and set(r["match"]["group"]) & groups_of_generic(g)]
    ddi = [f"{r['a']} × {r['b']}（{r['severity']}）" for r in kb.DDI
           if g in (r["a"], r["b"])]
    return {"ok": True, "generic": g, "atc": drug.get("atc"), "group": drug.get("group"),
            "acb": drug.get("acb"), "renal": drug.get("renal"), "cyp": drug.get("cyp"),
            "rules": rules, "interactions": ddi[:8],
            "summary": f"{g}：{drug.get('group')}，ACB {drug.get('acb')} 分，相关规则 {len(rules)} 条"}


# ---------------------------------------------------------------- 5 替代方案
ALTERNATIVES: dict[str, list[dict]] = {
    "NSAID": [
        {"to": "对乙酰氨基酚", "why": "不抑制 COX-1，胃肠道与肾脏风险低；注意日剂量不超过 3 g", "ref": "AGS Beers Criteria 2023"},
        {"to": "外用双氯芬酸凝胶", "why": "局部给药全身暴露低，适合膝/手骨关节炎", "ref": "骨关节炎诊疗指南"},
    ],
    "BZD": [
        {"to": "失眠认知行为治疗（CBT-I）", "why": "一线非药物干预，效果不逊于药物且无跌倒风险", "ref": "deprescribing.org BZRA 指引"},
    ],
    "Z-drug": [
        {"to": "睡眠限制 + 刺激控制", "why": "对慢性失眠有循证支持，避免跌倒与认知损害", "ref": "deprescribing.org"},
    ],
    "PPI": [
        {"to": "按需服用 / 降阶至 H2RA（法莫替丁）", "why": "无明确指征时不必长期维持，注意反跳性酸分泌", "ref": "Deprescribing PPI guideline (Farrell 2017)"},
    ],
    "SU": [
        {"to": "二甲双胍（肾功能允许时）或 DPP-4 抑制剂", "why": "低血糖风险显著更低，适合老年人", "ref": "中国老年糖尿病诊疗指南"},
    ],
    "anticholinergic_urinary": [
        {"to": "膀胱训练 + 米拉贝隆", "why": "避免抗胆碱能负荷，对认知更安全", "ref": "中国老年人潜在不适当用药判断标准(2017年版)"},
    ],
    "antipsychotic": [
        {"to": "非药物行为干预（环境调整、照护者培训）", "why": "痴呆行为症状首选非药物方案，抗精神病药增加卒中与死亡风险", "ref": "AGS Beers Criteria 2023"},
    ],
    "antihistamine1": [
        {"to": "第二代抗组胺药（如氯雷他定）或鼻用激素", "why": "几乎无抗胆碱作用，不增加跌倒风险", "ref": "AGS Beers Criteria 2023"},
    ],
}


@skill("find_alternative", "为一个风险药物找可考虑的替代方案（供与医生讨论，不是处方）",
       {"type": "object", "properties": {"drug": {"type": "string"}}, "required": ["drug"]})
def s_alt(args: dict) -> dict:
    g = normalize(str(args.get("drug", "")))["generic"]
    drug = kb.BY_GENERIC.get(g or "")
    if not drug:
        return {"ok": False, "summary": f"无法识别「{args.get('drug')}」"}
    grp = drug.get("group")
    alts = ALTERNATIVES.get(grp, [])
    if not alts and grp == "antiplatelet":
        alts = [{"to": "与医师评估是否可降为单药", "why": "双联抗血小板需明确指征与疗程", "ref": "STOPP/START v3"}]
    return {"ok": bool(alts), "generic": g, "group": grp, "alternatives": alts,
            "summary": (f"{g}（{grp}）有 {len(alts)} 个替代方向" if alts else f"{g} 暂无内置替代方案，建议人工评估")}


# ---------------------------------------------------------------- 6 分数
@skill("calc_scores", "计算沟通用的量化指标：抗胆碱负荷、AED（跌倒风险药物）数量、多重用药计数、房颤卒中/出血评分估算",
       {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"}},
        "required": ["meds"]})
def s_scores(args: dict) -> dict:
    meds, patient = args.get("meds") or [], args.get("patient") or {}
    acb = acb_burden(meds)
    frag = " ".join(patient.get("comorbidities", []))
    n = len({m.get("generic") for m in meds if m.get("generic")})
    fall_drugs = [m.get("generic") for m in meds if m.get("generic")
                  and groups_of_generic(m["generic"]) & kb.FALL_RISK_GROUPS]
    cha2 = None
    if "房颤" in frag or "心房颤动" in frag:
        score = 1 if patient.get("sex", "M").startswith("F") else 0
        for kw, pt in (("高血压", 1), ("糖尿病", 1), ("心衰", 2), ("卒中", 2), ("血管", 1)):
            if kw in frag:
                score += pt
        cha2 = {"value": score, "note": "仅据本次录入的共病估算，需人工核对"}
    return {"ok": True, "acb": acb["total"], "polypharmacy": n, "fall_risk_drugs": sorted(set(fall_drugs)),
            "cha2ds2_vasc": cha2,
            "summary": f"ACB {acb['total']} 分，{n} 种在用药物，{len(set(fall_drugs))} 种跌倒相关药物"}


# ---------------------------------------------------------------- 7 指南检索（本地知识包）
@skill("search_knowledge", "在本地知识库中检索与关键词相关的规则、相互作用与渐减方案，返回出处",
       {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]})
def s_search(args: dict) -> dict:
    q = str(args.get("query", "")).strip()
    if not q:
        return {"ok": False, "summary": "查询为空"}
    hits: list[dict] = []
    for r in kb.RULES:
        blob = f"{r['title']}{r.get('recommendation','')}{r.get('match',{})}"
        if q in blob:
            hits.append({"kind": "规则", "title": r["title"], "ref": r.get("evidence_ref")})
    for r in kb.DDI:
        if q in f"{r['a']}{r['b']}{r['mechanism']}":
            hits.append({"kind": "相互作用", "title": f"{r['a']} × {r['b']}", "ref": r.get("evidence_ref")})
    for k, v in kb.TAPER.items():
        if isinstance(v, dict) and q in json_dumps(v):
            hits.append({"kind": "渐减", "title": v.get("drug_class", k), "ref": v.get("evidence_ref")})
    return {"ok": bool(hits), "hits": hits[:8], "summary": f"本地知识包命中 {len(hits)} 条"}


def json_dumps(o: Any) -> str:
    import json
    return json.dumps(o, ensure_ascii=False)


# ---------------------------------------------------------------- 8 患者版措辞
@skill("explain_to_patient", "把结论改写成患者/家属能看懂的话（模型可用时走模型，否则走模板）",
       {"type": "object", "properties": {"findings": {"type": "array"}}, "required": ["findings"]})
def s_explain(args: dict) -> dict:
    from . import llm
    items = args.get("findings") or []
    base = "；".join(f"{f['title']}" for f in items[:4]) or "未见明显风险"
    if not llm.status()["available"]:
        return {"ok": True, "text": base, "mode": "template",
                "summary": "模板措辞（未接入模型）"}
    try:
        text = llm.narrate(
            "你是老年用药沟通助手。把下面的风险清单改写成给家属看的话："
            "不用医学术语、每条不超过 30 字、不加安慰性套话、不给出停药指令。",
            base)
        return {"ok": True, "text": text, "mode": "deepseek", "summary": "已用模型改写患者版措辞"}
    except llm.LLMError as e:
        return {"ok": True, "text": base, "mode": "template", "summary": f"模型不可用（{e}），已回落模板"}


# ---------------------------------------------------------------- 9 记忆比对
@skill("memory_compare", "与该患者上一次审查结果比对：哪些风险消失了、哪些是新增的、上次建议是否执行",
       {"type": "object", "properties": {"patient_name": {"type": "string"},
                                         "keys": {"type": "array", "items": {"type": "string"}}},
        "required": ["patient_name", "keys"]})
def s_memory(args: dict) -> dict:
    from . import memory
    last = memory.load(str(args.get("patient_name") or ""))
    if not last:
        return {"ok": False, "summary": "该患者没有历史记录，本次将作为基线保存"}
    prev = set(last.get("keys") or [])
    cur = set(args.get("keys") or [])
    return {"ok": True, "last_at": last.get("at"),
            "resolved": sorted(prev - cur), "new": sorted(cur - prev),
            "unchanged": len(prev & cur),
            "summary": f"上次 {len(prev)} 条风险 → 本次 {len(cur)} 条：消除 {len(prev-cur)}，新增 {len(cur-prev)}"}

BUILTIN_NAMES = {n for n in REGISTRY if n not in CUSTOM_LOADED}


@skill("dynamic_medical_lookup",
       "按用户问题实时检索 PubMed 最新文献与指南，返回带 PMID 链接的摘要；用于回答“最新研究/指南怎么说/有没有证据”",
       {"type": "object", "properties": {
           "question": {"type": "string", "description": "用户原问题或检索主题"},
           "limit": {"type": "integer", "description": "返回篇数，1-5", "default": 3}},
        "required": ["question"]})
def dynamic_medical_lookup(args: dict) -> dict:
    from . import dynamic_kb
    q = str(args.get("question") or "").strip()
    if not q:
        return {"ok": False, "error": "缺少 question"}
    rows = dynamic_kb.search(q, limit=max(1, min(5, int(args.get("limit") or 3))))
    return {"ok": True, "brief": dynamic_kb.brief(q, limit=len(rows) or 3),
            "sources": rows, "note": "公开文献摘要，不是处方依据"}
