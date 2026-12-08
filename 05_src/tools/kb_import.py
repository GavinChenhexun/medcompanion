# -*- coding: utf-8 -*-
"""把《知识库编辑模板.xlsx》导入成 kb/*.json（带校验、备份与热重载）。

用法：
    python tools/kb_import.py                     # 读 tools/知识库编辑模板.xlsx
    python tools/kb_import.py --dry-run           # 只校验不写盘
    python tools/kb_import.py path/to/xxx.xlsx    # 指定文件

规则：
  - 「药品」按通用名合并（同名更新，不存在则新增）
  - 「规则」写入 kb/custom_rules.json（不覆盖内置 29 条标准规则），同名则跳过
  - 「相互作用」按 (A,B) 去重后追加
  - 「过敏」按过敏名合并（同名更新）
  - 写盘前自动备份到 kb/_backup/<时间戳>/
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "medsvc" / "kb"
DEFAULT_XLSX = Path(__file__).parent / "知识库编辑模板.xlsx"


def split_multi(value) -> list[str]:
    if value is None:
        return []
    text = str(value).replace("，", "、").replace(",", "、")
    return [x.strip() for x in text.split("、") if x.strip()]


def as_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def as_bool(value) -> bool:
    return bool(as_int(value, 0))


def backup() -> None:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = KB / "_backup" / stamp
    target.mkdir(parents=True, exist_ok=True)
    for f in KB.glob("*.json"):
        shutil.copy2(f, target / f.name)
    print("已备份到 kb/_backup/" + stamp + "/")


def import_drugs(ws):
    current = json.loads((KB / "drugs.json").read_text(encoding="utf-8-sig"))
    index = {d["generic"]: d for d in current}
    added, errors = [], []
    for row_no, run in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        name = (run[0] or "").strip() if run and run[0] else ""
        if not name or name.startswith("示例"):
            continue
        group = (run[3] or "").strip()
        if not group:
            errors.append("药品第 %d 行「%s」缺少药理类别" % (row_no, name))
            continue
        item = {
            "generic": name,
            "aliases": split_multi(run[1]),
            "atc": (run[2] or "").strip(),
            "group": group,
            "acb": as_int(run[4], 0),
            "sedative": as_bool(run[5]),
            "hypo": as_bool(run[6]),
            "renal": as_bool(run[7]),
            "cyp": (run[8] or "").strip(),
        }
        ingredients = split_multi(run[9])
        if ingredients:
            item["ingredients"] = ingredients
        index[name] = {**index.get(name, {}), **item}
        added.append(name)
    return [index[k] for k in index], added, errors


def import_rules(ws):
    rows, errors = [], []
    builtin = {r["rule_id"] for r in json.loads((KB / "rules_pim.json").read_text(encoding="utf-8-sig"))}
    for row_no, run in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        rule_id = (run[0] or "").strip() if run and run[0] else ""
        if not rule_id or rule_id.startswith("CUSTOM-EXAMPLE"):
            continue
        title = (run[1] or "").strip()
        text = (run[11] or "").strip()
        ref = (run[12] or "").strip()
        if not title or not text or not ref:
            errors.append("规则第 %d 行「%s」缺标题/建议/出处" % (row_no, rule_id))
            continue
        if rule_id in builtin:
            print("  ! 规则 " + rule_id + " 与内置规则同名，已跳过")
            continue
        match = {}
        if split_multi(run[2]):
            match["group"] = split_multi(run[2])
        if split_multi(run[3]):
            match["drug"] = split_multi(run[3])
        if split_multi(run[4]):
            match["ingredient"] = split_multi(run[4])
        if not match:
            errors.append("规则第 %d 行「%s」没有任何匹配条件" % (row_no, rule_id))
            continue
        cond = {}
        if as_int(run[5]):
            cond["min_age"] = as_int(run[5])
        if as_int(run[6]):
            cond["min_duration_weeks"] = as_int(run[6])
        if as_int(run[7]):
            cond["egfr_lt"] = as_int(run[7])
        if split_multi(run[8]):
            cond["with_group"] = split_multi(run[8])
        if split_multi(run[9]):
            cond["comorbidity_any"] = split_multi(run[9])
        rows.append({
            "rule_id": rule_id,
            "source": "自定义（Excel 导入）",
            "title": title,
            "match": match,
            "condition": cond,
            "risk_level": (run[10] or "medium").strip(),
            "recommendation": text,
            "action_type": "reassess_target",
            "evidence_ref": ref,
        })
    return rows, errors


def import_ddi(ws):
    rows, errors = [], []
    for row_no, run in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        a = (run[0] or "").strip() if run and run[0] else ""
        b = (run[1] or "").strip() if run and len(run) > 1 and run[1] else ""
        if not a or not b:
            continue
        if a == "依帕司他" and b == "华法林":
            continue  # 模板里的示例行
        severity = (run[2] or "moderate").strip()
        if severity not in ("contraindicated", "major", "moderate", "minor"):
            errors.append("相互作用第 %d 行严重度「%s」不合法" % (row_no, severity))
            continue
        rows.append({
            "a": a, "b": b, "severity": severity,
            "mechanism": (run[3] or "").strip(),
            "handling": (run[4] or "").strip(),
            "evidence_ref": (run[5] or "").strip(),
        })
    return rows, errors


def import_allergy(ws):
    rows, errors = [], []
    for run in ws.iter_rows(min_row=2, values_only=True):
        name = (run[0] or "").strip() if run and run[0] else ""
        if not name:
            continue
        rows.append({
            "allergy": name,
            "label": (run[1] or name).strip(),
            "match_groups": split_multi(run[2]),
            "match_drugs": split_multi(run[3]),
            "cross_note": (run[4] or "").strip(),
            "severity": (run[5] or "major").strip(),
            "evidence_ref": (run[6] or "").strip(),
        })
    return rows, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("xlsx", nargs="?", default=str(DEFAULT_XLSX))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    path = Path(args.xlsx)
    if not path.exists():
        print("找不到文件：" + str(path))
        print("先运行 python tools/make_kb_template.py 生成模板")
        return 1

    book = load_workbook(path, data_only=True)
    print("读取：" + path.name + " | sheets: " + ", ".join(book.sheetnames))

    errors = []
    drugs, added, err = import_drugs(book["药品"]) if "药品" in book.sheetnames else ([], [], [])
    errors += err
    rules, err = import_rules(book["规则"]) if "规则" in book.sheetnames else ([], [])
    errors += err
    ddi, err = import_ddi(book["相互作用"]) if "相互作用" in book.sheetnames else ([], [])
    errors += err
    allergy, err = import_allergy(book["过敏"]) if "过敏" in book.sheetnames else ([], [])
    errors += err

    if errors:
        print("校验未通过：")
        for item in errors:
            print("  x " + item)
        return 2

    print("校验通过：药品 %d 条（本次涉及 %d 个）/ 自定义规则 %d 条 / 相互作用 %d 对 / 过敏 %d 条"
          % (len(drugs), len(added), len(rules), len(ddi), len(allergy)))
    if args.dry_run:
        print("dry-run：未写盘")
        return 0

    backup()
    if drugs:
        (KB / "drugs.json").write_text(json.dumps(drugs, ensure_ascii=False, indent=1), encoding="utf-8")
    if rules:
        target = KB / "custom_rules.json"
        old = json.loads(target.read_text(encoding="utf-8-sig")) if target.exists() else []
        merged = {r["rule_id"]: r for r in old}
        for r in rules:
            merged[r["rule_id"]] = r
        target.write_text(json.dumps(list(merged.values()), ensure_ascii=False, indent=1), encoding="utf-8")
    if ddi:
        target = KB / "ddi.json"
        old = json.loads(target.read_text(encoding="utf-8-sig"))
        seen = {(r["a"], r["b"]) for r in old}
        for r in ddi:
            if (r["a"], r["b"]) not in seen:
                old.append(r)
        target.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
    if allergy:
        target = KB / "allergy.json"
        old = json.loads(target.read_text(encoding="utf-8-sig")) if target.exists() else []
        merged = {r["allergy"]: r for r in old}
        for r in allergy:
            merged[r["allergy"]] = {**merged.get(r["allergy"], {}), **r}
        target.write_text(json.dumps(list(merged.values()), ensure_ascii=False, indent=1), encoding="utf-8")

    sys.path.insert(0, str(ROOT))
    from medsvc import kb as kbmod
    print("热重载：" + json.dumps(kbmod.reload(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
