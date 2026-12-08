# -*- coding: utf-8 -*-
"""体检报告结构化：参考区间判定、异常分级、派生指标。

报告文本可以来自：① DeepSeek 视觉抽取（llm.extract_from_image）
② 粘贴文本的规则解析（本模块 parse_text，无网络也能跑）
③ 直接传入结构化列表
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_REF_PATH = Path(__file__).parent / "kb" / "labs_ref.json"
REFS: list[dict] = json.loads(_REF_PATH.read_text(encoding="utf-8"))
REF_BY_CODE: dict[str, dict] = {r["code"]: r for r in REFS}

# 中文名 → code（用于规则解析与模型输出兜底）
NAME_TO_CODE: dict[str, str] = {r["name"]: r["code"] for r in REFS}
NAME_TO_CODE.update({
    "钾": "K", "钾离子": "K", "钠": "NA", "钠离子": "NA", "钙": "CA",
    "肌酐": "SCR", "血肌酐": "SCR", "Cr": "SCR", "Scr": "SCR",
    "尿素": "BUN", "尿素氮": "BUN", "尿酸": "UA",
    "血红蛋白": "HB", "Hb": "HB", "HGB": "HB",
    "白细胞": "WBC", "白细胞计数": "WBC",
    "血小板": "PLT", "血小板计数": "PLT",
    "白蛋白": "ALB", "总蛋白": "ALB",
    "谷丙转氨酶": "ALT", "丙氨酸氨基转移酶": "ALT", "ALT": "ALT",
    "谷草转氨酶": "AST", "天冬氨酸氨基转移酶": "AST",
    "总胆红素": "TBIL", "空腹血糖": "GLU", "血糖": "GLU", "葡萄糖": "GLU",
    "糖化血红蛋白": "HBA1C", "HbA1c": "HBA1C", "HbA1c%": "HBA1C",
    "低密度脂蛋白": "LDL", "低密度脂蛋白胆固醇": "LDL", "LDL-C": "LDL",
    "甘油三酯": "TG", "TG": "TG", "INR": "INR", "凝血酶原时间国际标准化比值": "INR",
    "肌酸激酶": "CK", "CK": "CK", "促甲状腺激素": "TSH", "TSH": "TSH",
})


def normalize_code(code_or_name: str) -> str | None:
    s = (code_or_name or "").strip()
    if s.upper() in REF_BY_CODE:
        return s.upper()
    if s in NAME_TO_CODE:
        return NAME_TO_CODE[s]
    for name, code in NAME_TO_CODE.items():
        if name and name in s:
            return code
    return None


def flag_of(code: str, value: float, sex: str = "M") -> dict[str, Any]:
    ref = REF_BY_CODE.get(code)
    if not ref or value is None:
        return {"status": "unknown", "level": "unknown", "text": "无参考区间"}
    low = ref.get("low", float("-inf"))
    high = ref.get("high", float("inf"))
    female = sex.upper().startswith("F")
    if female and isinstance(ref.get("sex_low"), dict):
        low = ref["sex_low"].get("F", low)
    if female and isinstance(ref.get("sex_high"), dict):
        high = ref["sex_high"].get("F", high)
    crit_low, crit_high = ref.get("critical_low"), ref.get("critical_high")
    if value < low:
        critical = crit_low is not None and value < crit_low
        return {"status": "low", "level": "critical" if critical else "abnormal",
                "text": f"偏低（参考 {low:g}-{high:g}）"}
    if value > high:
        # INR 用抗凝治疗窗单独判断
        if code == "INR" and value <= ref.get("high_therapeutic", 3.0):
            return {"status": "therapeutic", "level": "normal", "text": "在抗凝治疗窗内"}
        critical = crit_high is not None and value > crit_high
        return {"status": "high", "level": "critical" if critical else "abnormal",
                "text": f"偏高（参考 {low:g}-{high:g}）"}
    return {"status": "normal", "level": "normal", "text": "正常"}


def to_panel(raw_labs: list[dict], sex: str = "M") -> dict[str, Any]:
    """统一成带判定结果的检验面板。"""
    items: list[dict] = []
    for row in raw_labs or []:
        code = normalize_code(row.get("code") or row.get("name") or "")
        if not code:
            continue
        try:
            value = float(row.get("value"))
        except (TypeError, ValueError):
            continue
        ref = REF_BY_CODE[code]
        f = flag_of(code, value, sex)
        items.append({"code": code, "name": ref["name"], "value": value,
                      "unit": row.get("unit") or ref["unit"],
                      "ref_text": f"{ref.get('low', ''):g}-{ref.get('high', ''):g}"
                                  if ref.get("low") is not None else "—",
                      "judge": {"low": "↓ 偏低", "high": "↑ 偏高", "normal": "正常",
                                "therapeutic": "治疗窗内"}.get(f["status"], "—"),
                      **f})
    abnormal = [i for i in items if i["status"] in ("low", "high")]
    critical = [i for i in items if i["level"] == "critical"]
    return {"items": items, "abnormal": abnormal, "critical": critical,
            "n_items": len(items), "n_abnormal": len(abnormal), "n_critical": len(critical)}


_PATTERN = re.compile(r"([\u4e00-\u9fa5A-Za-z\-]{2,12})\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(mmol/L|μmol/L|umol/L|g/L|U/L|%|×10⁹/L|mIU/L)?")


def parse_text(text: str) -> list[dict]:
    """无网络时的规则解析：「血钾 3.1 mmol/L」这类写法的兜底。"""
    out: list[dict] = []
    for name, val, unit in _PATTERN.findall(text or ""):
        code = normalize_code(name)
        if not code:
            continue
        out.append({"code": code, "name": name, "value": float(val), "unit": unit or None})
    # 去重：同一项目保留最后一次
    dedup: dict[str, dict] = {}
    for row in out:
        dedup[row["code"]] = row
    return list(dedup.values())
