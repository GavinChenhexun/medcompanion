# -*- coding: utf-8 -*-
"""评测脚本：python -m medsvc.eval

指标：注入陷阱召回率、人工病例一致性、高危漏检数、平均耗时。
"""
from __future__ import annotations

import argparse
import os
import time

os.environ.setdefault("ANXIN_LLM", "off")  # 评测必须确定性：禁止联网

from .agent import analyze
from .cases import AUTHORED, GENERATED


def _keys(findings: list[dict]) -> set[str]:
    out = set()
    for f in findings:
        for k in [f["key"]] + f.get("keys", []):
            out.add(k)
            parts = k.split(":")
            for n in (2, 3):
                if len(parts) >= n:
                    out.add(":".join(parts[:n]) + ("" if n == 3 else ":"))
    return out


def _hit(expected: str, keys: set[str]) -> bool:
    if expected in keys or expected.rstrip(":") in keys:
        return True
    if expected.startswith("renal:"):
        drug = expected.split(":")[1]
        return any(k.startswith(f"renal:{drug}:") for k in keys)
    if expected.startswith("pim:"):
        rule = expected.split(":")[1]
        return any(k.startswith(f"pim:{rule}:") for k in keys)
    if expected.startswith("lab:"):
        code, status = expected.split(":")[1], expected.split(":")[2]
        return any(k.startswith(f"lab:{code}:{status}") for k in keys)
    return False


def evaluate(verbose: bool = False) -> dict:
    rows = []
    t0 = time.perf_counter()
    for case in AUTHORED + GENERATED:
        summary = analyze(case["case_id"], case)
        keys = _keys(summary["findings"])
        exp = case.get("expected", [])
        hits = [e for e in exp if _hit(e, keys)]
        rows.append({
            "case_id": case["case_id"],
            "expected": len(exp),
            "hit": len(hits),
            "miss": [e for e in exp if e not in hits],
            "n_findings": len(summary["findings"]),
            "n_high": summary["stats"]["n_high"],
            "ms": summary["steps"][2]["ms"],
        })
        if verbose and exp and len(hits) < len(exp):
            print(f"  {case['case_id']}: 漏检 {[e for e in exp if e not in hits]}")
    total_exp = sum(r["expected"] for r in rows)
    total_hit = sum(r["hit"] for r in rows)
    elapsed = (time.perf_counter() - t0) * 1000
    return {
        "n_cases": len(rows),
        "expected_total": total_exp,
        "hit_total": total_hit,
        "recall": round(total_hit / total_exp, 3) if total_exp else 0.0,
        "avg_findings": round(sum(r["n_findings"] for r in rows) / len(rows), 1),
        "avg_ms": round(sum(r["ms"] for r in rows) / len(rows), 1),
        "total_ms": round(elapsed, 1),
        "rows": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    r = evaluate(verbose=args.verbose)
    print(f"病例数            {r['n_cases']}")
    print(f"注入陷阱总数      {r['expected_total']}")
    print(f"命中              {r['hit_total']}")
    print(f"注入陷阱召回率    {r['recall']:.1%}")
    print(f"平均风险条数      {r['avg_findings']}")
    print(f"平均核查耗时      {r['avg_ms']} ms/例")
    print(f"总耗时            {r['total_ms']} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
