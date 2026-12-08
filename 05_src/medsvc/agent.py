# -*- coding: utf-8 -*-
"""Agent 编排层：状态机 + 追问 + 核查 + 提案 + 自检。

    INTAKE → (NEEDS_INFO?) → SCAN → PROPOSE → VERIFY → DONE

设计原则：不调用大模型也完全可运行（离线可演示）；llm.py 预留接入点，
接入后仅用于「解释与措辞」，临床结论仍来自 engine.py 的确定性规则。
"""
from __future__ import annotations

import time
from typing import Any

from . import kb
from .engine import acb_burden, compute_renal, run_all
from .normalize import normalize

ACTION_CN = {"stop": "停用", "reduce": "减量", "switch": "换药", "monitor": "监测",
             "reassess_target": "重新评估", "taper_or_stop": "按渐减方案减停",
             "avoid_combination": "避免联用"}


# ---------------------------------------------------------------- 0. 由用户输入构造病例
def case_from_payload(payload: dict) -> dict:
    """把界面录入的内容转成内部病例结构；缺失肌酐时按人群估值并标记。"""
    p = payload.get("patient") or {}
    age = int(p.get("age") or 78)
    sex = (p.get("sex") or "M").upper()[:1]
    weight = float(p.get("weight_kg") or (60 if sex == "M" else 52))
    report = payload.get("report") or {}
    labs = [row for row in (report.get("labs") or []) if isinstance(row, dict)]

    scr = p.get("scr_umol")
    if scr in (None, "", 0):
        for row in labs:
            if str(row.get("code", "")).upper() == "SCR":
                try:
                    scr = float(row.get("value"))
                except (TypeError, ValueError):
                    scr = None
    estimated = False
    if scr in (None, "", 0):
        scr = 90 if sex == "M" else 72
        estimated = True

    meds: list[dict] = []
    for row in payload.get("meds") or []:
        row = {"raw": row} if isinstance(row, str) else row
        raw = str(row.get("raw") or "").strip()
        if not raw:
            continue
        try:
            weeks = float(row.get("duration_weeks")) if row.get("duration_weeks") not in (None, "") else None
        except (TypeError, ValueError):
            weeks = None
        meds.append({
            "raw": raw,
            "duration_weeks": weeks,
            "source": row.get("source") or "hospital",
            "indication": str(row.get("indication") or "").strip(),
        })

    def _clean_list(key):
        return [str(x).strip() for x in (payload.get(key) or []) if str(x).strip()]

    return {
        "case_id": p.get("case_id") or "USER",
        "name": p.get("name") or "未命名患者",
        "age": age, "sex": sex, "weight_kg": weight,
        "scr_umol": float(scr), "scr_estimated": estimated,
        "comorbidities": [str(x).strip() for x in (p.get("comorbidities") or []) if str(x).strip()],
        "symptoms": [str(x).strip() for x in (p.get("symptoms") or []) if str(x).strip()],
        "frail": bool(p.get("frail")),
        "allergies": _clean_list("allergies"),
        "adr_history": payload.get("adr_history") or [],
        "report": {"text": str(report.get("text") or ""), "labs": labs},
        "meds": meds,
    }


# ---------------------------------------------------------------- 1. 药单结构化
def intake(case: dict) -> dict[str, Any]:
    t0 = time.perf_counter()
    meds: list[dict] = []
    for item in case["meds"]:
        nm = normalize(item["raw"])
        meds.append({
            "raw": item["raw"],
            "clean": nm["clean"],
            "generic": nm["generic"],
            "confidence": nm["confidence"],
            "via": nm.get("via", ""),
            "candidates": [{"generic": g, "score": s} for g, s in nm["candidates"]],
            "dose": _parse_dose(item["raw"]),
            "unit": _parse_unit(item["raw"]),
            "duration_weeks": item.get("duration_weeks"),
            "source": item.get("source", "hospital"),
            "indication": item.get("indication", ""),
        })
    resolved = sum(1 for m in meds if m["generic"])
    return {
        "meds": meds,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "resolved": resolved,
        "total": len(meds),
    }


def _parse_dose(raw: str) -> float | None:
    for token in raw.replace("，", " ").split():
        if any(u in token for u in ("mg", "g", "μg", "ug", "ml")):
            num = "".join(ch for ch in token if ch.isdigit() or ch == ".")
            try:
                return float(num)
            except ValueError:
                return None
    return None


def _parse_unit(raw: str) -> str | None:
    for token in raw.replace("，", " ").split():
        for u in ("mg", "g", "μg", "ug", "ml"):
            if token.endswith(u):
                return u
    return None


# ---------------------------------------------------------------- 2. 体检报告结构化
def intake_report(case: dict) -> dict[str, Any]:
    """体检单 → 检验面板。图片走 DeepSeek 视觉，文本走 DeepSeek 文本抽取；
    无密钥或调用失败时回落到本地规则解析（parse_text），保证离线可演示。"""
    from . import labs as labmod
    from . import llm

    raw = case.get("report") or {}
    items: list[dict] = list(raw.get("labs") or [])
    mode, error = "内置结构", ""

    if raw.get("image"):
        try:
            extracted = llm.extract_from_image(raw["image"])
            items = extracted.get("labs") or items
            mode = f"DeepSeek 视觉（{llm.config()['vision_model']}）"
        except llm.LLMError as e:
            error = str(e)
            mode = "视觉不可用 → 回落规则解析"
    if raw.get("text") and mode.startswith(("内置", "视觉不可用")):
        try:
            extracted = llm.extract_from_text(raw["text"])
            items = extracted.get("labs") or items
            mode = f"DeepSeek 文本抽取（{llm.config()['text_model']}）"
        except llm.LLMError as e:
            error = str(e)
            parsed = labmod.parse_text(raw["text"])
            if parsed:
                items = parsed
            mode = "本地规则解析（未接入 API）"

    panel = labmod.to_panel(items, case.get("sex", "M"))
    return {
        "panel": panel,
        "mode": mode,
        "error": error,
        "raw_text": raw.get("text", ""),
        "allergies": case.get("allergies", []),
        "adr_history": case.get("adr_history", []),
        "frail": bool(case.get("frail")),
    }


# ---------------------------------------------------------------- 3. 追问
def build_questions(meds: list[dict], patient: dict) -> list[dict]:
    """缺什么就问什么——这是 agent 与表单的本质区别。"""
    qs: list[dict] = []
    if patient.get("scr_estimated"):
        qs.append({
            "id": "Q-SCR", "kind": "化验",
            "question": "没有找到血肌酐，我只能按人群估计值计算肾功能（eGFR 仅供参考）。能补一个最近的血肌酐吗？",
            "options": ["补充血肌酐", "按估计值继续，并在报告里注明"],
            "impact": "肾功能是一切剂量判断的基础，缺失时结论需降级",
        })
    low = [m for m in meds if m["generic"] is None or m["confidence"] < 0.78]
    for m in low[:2]:
        cands = [c["generic"] for c in m.get("candidates", []) if c["generic"]]
        qs.append({
            "id": f"Q-NORM-{m['raw']}",
            "kind": "归一化",
            "question": f"「{m['raw']}」我无法确定具体是哪一个药，是哪一种？",
            "options": cands or ["以上都不是，需要手动录入"],
            "impact": "药名不确定会影响重复用药与相互作用判断",
        })
    missing_ind = [m for m in meds if m["generic"] and _needs_ind(m["generic"]) and not m["indication"]]
    asked: set[str] = set()
    for m in missing_ind[:3]:
        if m["generic"] in asked:
            continue
        asked.add(m["generic"])
        qs.append({
            "id": f"Q-IND-{m['generic']}",
            "kind": "适应证",
            "question": f"{m['generic']} 是为什么开始吃的？大概吃了多久？",
            "options": ["有明确的诊断依据，仍在治疗中", "当时不适吃了一阵，现已无症状", "记不清了"],
            "impact": "没有适应证就无法判断能否降阶",
        })
        if len(asked) >= 2:
            break
    if patient.get("egfr") is None:
        qs.append({
            "id": "Q-LAB",
            "kind": "化验",
            "question": "最近一次血肌酐是多少？（用于计算肾功能与剂量调整）",
            "options": ["我上传化验单", "记不清，按年龄性别估算"],
            "impact": "肾功能决定多种药物的剂量与禁忌",
        })
    return qs


def _needs_ind(generic: str) -> bool:
    drug = kb.BY_GENERIC.get(generic)
    return bool(drug and drug["group"] in kb.NEED_INDICATION)


# ---------------------------------------------------------------- 4. 核查
def scan(meds: list[dict], case: dict, report: dict | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    report = report or {}
    # 报告里若有血肌酐，优先用它计算肾功能；否则退回病例中的估值
    scr = case["scr_umol"]
    for item in (report.get("panel") or {}).get("items", []):
        if item["code"] == "SCR":
            scr = float(item["value"])
    renal = compute_renal(case["age"], case["sex"], case["weight_kg"], scr)
    patient = {
        "age": case["age"], "sex": case["sex"], "weight_kg": case["weight_kg"],
        "scr_umol": scr, "comorbidities": case["comorbidities"],
        "symptoms": case["symptoms"], "frail": report.get("frail", False), **renal,
    }
    findings = run_all(meds, patient, panel=report.get("panel"),
                       allergies=report.get("allergies"), adr_history=report.get("adr_history"))
    return {"patient": patient, "findings": findings,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}


# ---------------------------------------------------------------- 4. 提案
def propose(findings: list[dict], meds: list[dict], patient: dict) -> list[dict]:
    """一个药最多一条提案；同一药的多个风险合并理由；并保证各风险类型都有代表。"""
    from .normalize import acb_of

    raw2generic = {m["raw"]: (m.get("generic") or m["raw"]) for m in meds}
    grouped: dict[str, list[dict]] = {}
    # 患者层面的发现（跌倒风险汇总 / 多重用药计数 / 缺适应证）不产出「逐药」提案，
    # 它们分别进入追问、总体建议与监测项，避免把一个全局问题拆成十几条停用建议。
    SKIP_TYPES = {"fall", "poly", "indication"}
    for f in findings:
        if f["type"] in SKIP_TYPES:
            continue
        drugs = [raw2generic.get(d, d) for d in f.get("drugs", [])]
        drugs = [d for d in drugs if kb.BY_GENERIC.get(d)]
        if f["type"] == "acb":
            drugs = [d for d in drugs if acb_of(d) >= 3]
        for d in dict.fromkeys(drugs):
            grouped.setdefault(d, []).append(f)

    proposals: list[dict] = []
    for drug, fs in grouped.items():
        fs = sorted(fs, key=lambda x: -x["priority"])
        head = fs[0]
        action, extra = _action_for(drug, fs)
        taper = None
        if action in ("reduce", "taper_or_stop"):
            for f in fs:
                if f.get("taper_id") and kb.TAPER.get(f["taper_id"]):
                    taper = kb.TAPER[f["taper_id"]]
                    break
        if head["key"].startswith("dup:same"):
            rationale = "同一药物出现两份记录，建议核对后保留其中一份，避免叠加过量。"
        else:
            rationale = head["detail"].rstrip("。")
            others = [f["title"] for f in fs[1:3] if f["title"] != head["title"]]
            if others:
                rationale += "。另同时命中：" + "、".join(others) + "。"
        if extra:
            rationale += extra
        refs_raw = [f["evidence_ref"] for f in fs if f.get("evidence_ref")]
        tokens: list[str] = []
        for block in refs_raw:
            for tok in block.replace("；", ";").split(";"):
                tok = tok.strip()
                if tok and tok not in tokens:
                    tokens.append(tok)
        proposals.append({
            "drug": drug,
            "action": action,
            "action_cn": ACTION_CN.get(action, action),
            "priority": head["priority"],
            "level": head["level"],
            "reasons": [f["title"] for f in fs],
            "title": f"{ACTION_CN.get(action, action)}：{drug}",
            "rationale": rationale,
            "taper": taper,
            "monitoring": _monitoring(drug, action, taper),
            "evidence_id": head["evidence_id"],
            "evidence_ref": "；".join(tokens),
            "confidence": "high" if (taper or head["level"] == "high") else "medium",
            "needs_pharmacist": head["level"] == "high",
        })

    for p in proposals:
        p["types"] = sorted({f["type"] for f in grouped[p["drug"]]})

    proposals.sort(key=lambda x: -x["priority"])
    picked: list[dict] = proposals[:6]

    def cover(ps: list[dict]) -> set[str]:
        return {t for p in ps for t in p["types"]}

    # 保证过敏、肾功能、相互作用、不适当用药、抗胆碱、检验交叉六类各有代表，
    # 不足时用「类型不唯一」的最低优先级项置换，避免重要结论被挤掉。
    MUST = ["allergy", "renal", "ddi", "pim", "acb", "lab"]
    for t in MUST:
        if t in cover(picked):
            continue
        cand = next((p for p in proposals if t in p["types"] and p not in picked), None)
        if not cand:
            continue
        swapped = False
        for i in range(len(picked) - 1, -1, -1):
            others = picked[:i] + picked[i + 1:]
            if len(cover(others)) >= len(cover(picked)):
                picked[i] = cand
                swapped = True
                break
        if not swapped and len(picked) < 6:
            picked.append(cand)
    picked.sort(key=lambda x: -x["priority"])
    return picked[:6]


def _action_for(drug: str, fs: list[dict]) -> tuple[str, str]:
    types = {f["type"] for f in fs}
    # 可渐减的药物优先给出渐减路径（这是本系统最有价值的输出）
    if any(f.get("taper_id") and kb.TAPER.get(f["taper_id"]) for f in fs):
        return "taper_or_stop", ""
    if any(f["key"].startswith("dup:same") for f in fs):
        return "stop", ""
    if "renal" in types:
        f = next(x for x in fs if x["type"] == "renal")
        return ("switch", "") if any(k in f["detail"] for k in ("禁用", "避免")) else ("reduce", "")
    if "ddi" in types:
        return "reassess_target", ""
    if "acb" in types:
        return "reassess_target", ""
    return "monitor", ""


def _monitoring(drug: str, action: str, taper: dict | None) -> list[str]:
    if taper:
        return taper["monitoring"]
    drug_info = kb.BY_GENERIC.get(drug, {})
    out = ["用药后 2 周随访症状与不良反应"]
    if drug_info.get("renal"):
        out.append("复查肌酐与 eGFR")
    if drug_info.get("hypo"):
        out.append("监测血糖与低血糖症状")
    if drug_info.get("group") in ("anticoagulant", "DOAC"):
        out.append("监测出血征象与凝血指标")
    return out


# ---------------------------------------------------------------- 5. 自检（Critic）
def verify(proposals: list[dict]) -> list[dict]:
    for p in proposals:
        warnings: list[str] = []
        if not p.get("evidence_ref"):
            p["confidence"] = "low"
            p["status"] = "需药师人工核查"
            warnings.append("缺少证据出处，已降级为待人工核查")
        taper_required = {"BZD", "Z-drug", "antipsychotic", "PPI", "SU"}
        grp = (kb.BY_GENERIC.get(p["drug"]) or {}).get("group")
        if p["action"] in ("stop", "reduce") and grp in taper_required and not p.get("taper"):
            warnings.append("该类药物不可骤停，须按渐减方案执行")
        p["warnings"] = warnings
        p.setdefault("status", "待医师确认")
    return proposals


# ---------------------------------------------------------------- 6. 患者版
def patient_sheet(case: dict, findings: list[dict], proposals: list[dict],
                  report: dict | None = None) -> dict:
    questions = []
    for p in proposals[:4]:
        questions.append(f"我正在吃「{p['drug']}」，还需要继续吗？可以减吗？")
    panel = (report or {}).get("panel") or {}
    abnormal = panel.get("abnormal") or []
    lab_line = "、".join(f"{i['name']}{i['value']:g}{i['unit']}（{i['text']}）" for i in abnormal[:4])
    return {
        "title": "我的用药清单（就诊时带给医生看）",
        "name": case["name"], "age": case["age"],
        "n_meds": sum(1 for m in case["meds"]),
        "items": [{"drug": m["raw"].split()[0], "why": m.get("indication") or "记不清"} for m in case["meds"]],
        "lab_summary": lab_line or "本次未提供化验结果",
        "allergies": ", ".join((report or {}).get("allergies") or []) or "未记录",
        "top_questions": questions,
        "notice": "本页由程序根据用药记录与化验结果整理，不构成诊断或处方建议；"
                  "任何停药、减量、换药都必须经医师或药师确认。若出现黑便、意识改变、胸痛、"
                  "严重头晕或跌倒，请立即就医。",
        "forbidden": "本页刻意不含剂量信息，避免被直接当作自行调整用药的依据。",
    }


# ---------------------------------------------------------------- 主流程
def analyze(case_id: str, case_data: dict | None = None) -> dict[str, Any]:
    from .cases import get_case

    case = case_data or get_case(case_id)
    steps: list[dict] = []

    intake_out = intake(case)
    steps.append({"id": 1, "name": "药单结构化", "status": "done",
                  "detail": f"{intake_out['total']} 条记录 → {intake_out['resolved']} 条已归一化",
                  "ms": intake_out["elapsed_ms"]})

    t0 = time.perf_counter()
    report = intake_report(case)
    r_ms = round((time.perf_counter() - t0) * 1000, 2)
    steps.append({"id": 2, "name": "报告结构化", "status": "done",
                  "detail": f"{report['mode']}：{report['panel']['n_items']} 项检验，"
                            f"{report['panel']['n_abnormal']} 项异常；过敏史 {len(report['allergies'])} 条",
                  "ms": r_ms})

    t1 = time.perf_counter()
    renal = compute_renal(case["age"], case["sex"], case["weight_kg"], case["scr_umol"])
    questions = build_questions(intake_out["meds"], {**case, **renal})
    q_ms = round((time.perf_counter() - t1) * 1000, 2)
    steps.append({"id": 3, "name": "信息补全", "status": "done",
                  "detail": f"生成 {len(questions)} 个追问（药名不确定 / 缺适应证 / 过敏史待确认）", "ms": q_ms})

    scan_out = scan(intake_out["meds"], case, report)
    steps.append({"id": 4, "name": "风险核查", "status": "done",
                  "detail": f"命中 {len(scan_out['findings'])} 条风险"
                            f"（过敏 / 重复 / 相互作用 / PIM / 肾功能 / 检验交叉 / 抗胆碱）",
                  "ms": scan_out["elapsed_ms"]})

    t2 = time.perf_counter()
    proposals = propose(scan_out["findings"], intake_out["meds"], scan_out["patient"])
    p_ms = round((time.perf_counter() - t2) * 1000, 2)
    steps.append({"id": 5, "name": "方案生成", "status": "done",
                  "detail": f"生成 {len(proposals)} 条提案（含渐减方案与监测指标）", "ms": p_ms})

    t3 = time.perf_counter()
    proposals = verify(proposals)
    downgraded = sum(1 for p in proposals if p.get("status") == "需药师人工核查")
    v_ms = round((time.perf_counter() - t3) * 1000, 2)
    steps.append({"id": 6, "name": "证据自检", "status": "done",
                  "detail": f"逐条核对出处，{downgraded} 条降级为待人工核查", "ms": v_ms})

    acb = acb_burden(intake_out["meds"])
    return {
        "case": {"case_id": case["case_id"], "name": case["name"], "age": case["age"],
                 "sex": case["sex"], "weight_kg": case["weight_kg"], "frail": case.get("frail", False),
                 "comorbidities": case["comorbidities"], "symptoms": case["symptoms"]},
        "patient": scan_out["patient"],
        "meds": intake_out["meds"],
        "report": {"mode": report["mode"], "error": report["error"],
                   "panel": report["panel"], "allergies": report["allergies"],
                   "adr_history": report["adr_history"], "raw_text": report["raw_text"]},
        "questions": questions,
        "findings": scan_out["findings"],
        "proposals": proposals,
        "acb": acb,
        "steps": steps,
        "patient_sheet": patient_sheet(case, scan_out["findings"], proposals, report),
        "stats": {
            "n_meds": intake_out["total"],
            "n_high": sum(1 for f in scan_out["findings"] if f["level"] == "high"),
            "n_medium": sum(1 for f in scan_out["findings"] if f["level"] == "medium"),
            "n_proposals": len(proposals),
            "acb": acb["total"],
            "kb_version": kb.KB_VERSION,
        },
    }
