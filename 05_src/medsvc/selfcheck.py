# -*- coding: utf-8 -*-
"""Agent 自检：结论能不能逐条对上病例事实与工具/规则结果。

旧版只查「有没有『依据』两个字」，编造一句「45 岁、必然肾衰（依据：规则引擎）」也能通过。
现在至少核对三件事：
  1) 结论里出现的年龄、eGFR 与病例是否一致；
  2) 是否出现「必然/保证/治愈/直接停药」这类越界表述；
  3) 括号里的依据能不能对应到这次真实用过的工具、命中规则的 evidence_id/evidence_ref。
"""
from __future__ import annotations

import re

ABSOLUTE = re.compile(
    r"(必然|必定|一定会|肯定会|保证|百分百|100%|完全安全|不可能|无需就医|不用就医|确诊|治愈|直接停药)")
NUM_AGE = re.compile(r"(\d{1,3})\s*岁")
NUM_EGFR = re.compile(r"(?:eGFR|egfr|肾小球滤过率)\D{0,8}(\d+(?:\.\d+)?)")
NUM_CR = re.compile(r"(?:肌酐|Cr|scr)\D{0,8}(\d+(?:\.\d+)?)")
_BASIC_EVIDENCE = ("Beers", "STOPP", "DDInter", "说明书", "规则引擎", "规则库",
                   "专家共识", "指南", "药品说明书")


def _risk_section(text: str) -> list[str]:
    lines = [ln.strip() for ln in str(text or "").splitlines()]
    out, on = [], False
    for ln in lines:
        if "最重要的风险" in ln:
            on = True
            continue
        if on and ln.startswith("【"):
            break
        if on and ln:
            out.append(ln)
    return out


def _allowed_tokens(result: dict, tools: list | None) -> set[str]:
    toks = set(_BASIC_EVIDENCE)
    for f in result.get("findings") or []:
        if not isinstance(f, dict):
            continue
        for key in ("evidence_id", "evidence_ref", "title"):
            val = str(f.get(key) or "").strip()
            if val:
                toks.add(val)
    for name in tools or []:
        if name:
            toks.add(str(name))
    for name in ((result.get("native") or {}).get("tools_used") or []):
        toks.add(str(name))
    return toks


def check(result: dict, final_text: str, tools: list | None = None,
          patient: dict | None = None) -> dict:
    issues: list[str] = []
    findings = result.get("findings") or []
    patient = patient or result.get("patient") or {}
    age = patient.get("age")
    egfr = patient.get("egfr")
    allowed = _allowed_tokens(result, tools)

    for f in findings:
        if not str(f.get("evidence_ref") or f.get("evidence_id") or "").strip():
            issues.append(f"风险「{f.get('title') or '未命名'}」没有给出依据来源")
        if f.get("level") not in ("high", "medium", "low"):
            issues.append(f"风险「{f.get('title') or '未命名'}」等级不规范")

    for line in _risk_section(final_text):
        if len(line) < 6:
            continue
        for a in NUM_AGE.findall(line):
            if age and int(a) != int(age):
                issues.append(f"结论里的年龄（{a} 岁）与病例（{age} 岁）不符：{line[:28]}")
        m = ABSOLUTE.search(line)
        if m:
            issues.append(f"出现越界表述「{m.group(0)}」：{line[:28]}")
        if egfr:
            for val in NUM_EGFR.findall(line):
                if abs(float(val) - float(egfr)) > 5:
                    issues.append(f"结论里的 eGFR（{val}）与计算值（{egfr}）不符：{line[:28]}")
            for val in NUM_CR.findall(line):
                scr = patient.get("scr_umol")
                if scr and abs(float(val) - float(scr)) > 20:
                    issues.append(f"结论里的肌酐（{val}）与病例（{scr}）不符：{line[:28]}")
        # 依据不再强制「（依据：…）」这一个格式：行内出现本次真实用过的工具名，
        # 或 findings 本身已经带 evidence_ref，就算有据可查。避免 97% 假阴性。
        m = re.search(r"[（(]依据[：:]([^）)]+)[）)]", line)
        if m:
            tok = m.group(1).strip()
            if allowed and not any(t and (t in tok or tok in t) for t in allowed):
                issues.append(f"依据「{tok[:24]}」对不上本次工具结果或命中规则")
        elif allowed and not any(t and t in line for t in allowed):
            # 没有工具名时，只要风险条目本身有 evidence_ref 就放行
            if not any(str(f.get("evidence_ref") or f.get("evidence_id") or "").strip()
                       for f in findings):
                issues.append(f"结论缺少可核对的依据：{line[:28]}")
    text_all = str(final_text or "")
    if not any(w in text_all for w in ("怎么处理", "怎么办", "建议", "复诊", "找医生", "问医生")):
        issues.append("结论缺少「可以怎么处理」的部分")
    return {"ok": not issues, "issues": issues[:8], "n_findings": len(findings),
            "n_risk_lines": len(_risk_section(final_text))}


def correction_prompt(final_text: str, issues: list[str]) -> str:
    body = "\n".join(f"- {x}" for x in issues)
    return (
        "你上一版的结论存在这些问题：\n" + body +
        "\n\n请严格按原结构重写最终结论：\n"
        "1) 每条风险后面用括号注明依据（工具名或规则名），没有依据的删掉；\n"
        "2) 不要出现确诊/治愈/保证/必然/直接停药这类越界表述；\n"
        "3) 结论里的年龄、eGFR、肌酐必须与病例一致，不得改写；\n"
        "4) 必须包含【可以怎么处理】和【还需要确认】；\n"
        "5) 不要新增药单和工具结果以外的药名。\n\n"
        "上一版结论供参考：\n" + str(final_text or "")[:1600]
    )
