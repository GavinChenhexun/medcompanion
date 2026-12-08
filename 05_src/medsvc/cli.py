# -*- coding: utf-8 -*-
"""命令行入口：python -m medsvc.cli --case CASE-007"""
from __future__ import annotations

import argparse
import json
import sys

from .agent import analyze
from .cases import list_cases


def _print(summary: dict) -> None:
    c = summary["case"]
    p = summary["patient"]
    print("=" * 78)
    print(f"{c['name']}  {c['age']}岁  {'女' if c['sex'] == 'F' else '男'}  "
          f"体重 {c['weight_kg']}kg  CrCl {p['crcl']} mL/min  eGFR {p['egfr']} ({p['stage']})")
    print(f"共病：{'、'.join(c['comorbidities'])}    症状：{'、'.join(c['symptoms']) or '无'}")
    print("=" * 78)
    print(f"\n【步骤】")
    for s in summary["steps"]:
        print(f"  {s['id']}. {s['name']:<8} {s['detail']}  ({s['ms']} ms)")
    print(f"\n【追问 {len(summary['questions'])} 条】")
    for q in summary["questions"]:
        print(f"  - [{q['kind']}] {q['question']}")
    print(f"\n【风险 {len(summary['findings'])} 条，高中危 {summary['stats']['n_high']} 条】")
    for f in summary["findings"]:
        print(f"  ({f['level']:^6} 优先级{f['priority']:>5}) {f['title']}")
        print(f"           {f['detail'][:110]}")
        print(f"           出处：{f['evidence_ref']}")
    print(f"\n【提案 {len(summary['proposals'])} 条】")
    for pr in summary["proposals"]:
        print(f"  → [{pr['action_cn']}] {pr['drug']}  优先级 {pr['priority']}  状态：{pr['status']}")
        print(f"     理由：{pr['rationale'][:100]}")
        if pr["taper"]:
            steps = " → ".join(f"{s['dose_percent']}%" for s in pr["taper"]["steps"])
            print(f"     渐减：{steps}  监测：{'、'.join(pr['taper']['monitoring'][:2])}")
        if pr["warnings"]:
            print(f"     ⚠ {'；'.join(pr['warnings'])}")
    print(f"\n【ACB 抗胆碱负荷】{summary['acb']['total']} 分  贡献：{summary['acb']['contributors']}")
    print(f"\n知识库版本 {summary['stats']['kb_version']} ｜ 本输出不含任何真实患者数据")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="安心药单 · 多重用药审查 Agent")
    ap.add_argument("--case", default="CASE-007", help="病例编号，默认 CASE-007")
    ap.add_argument("--list", action="store_true", help="列出全部病例")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON")
    ap.add_argument("--check-llm", action="store_true", help="检查 DeepSeek 连通性")
    args = ap.parse_args(argv)

    if args.check_llm:
        from . import llm
        print(json.dumps(llm.ping(), ensure_ascii=False, indent=2))
        return 0

    if args.list:
        for c in list_cases():
            print(f"{c['case_id']:<10} {c['name']:<8} {c['age']}岁  {c['n_meds']:>2} 种药  {c['note']}")
        return 0

    summary = analyze(args.case)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        _print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
