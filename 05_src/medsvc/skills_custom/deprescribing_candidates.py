# -*- coding: utf-8 -*-
"""特色技能：减药候选排序。

把「最值得先和医生谈的那几个药」按「有没有渐减方案」排出来。
只给候选与理由，不给停药指令。
"""
from medsvc import kb
from medsvc.engine import check_pim


def register(skill):
    @skill("deprescribing_candidates",
           "列出最值得优先讨论的减药候选药物（有渐减方案的排前面），并给出一句理由",
           {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"}},
            "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        patient = dict(args.get("patient") or {})
        patient["_meds"] = meds
        try:
            findings = check_pim(meds, patient)
        except Exception as e:
            return {"ok": False, "summary": f"候选分析失败：{e}"}

        rows, seen = [], set()
        for f in findings:
            for drug in f.get("drugs") or []:
                if drug in seen or drug not in kb.BY_GENERIC:
                    continue
                seen.add(drug)
                taper_id = f.get("taper_id") or ""
                taper = kb.TAPER.get(taper_id) if taper_id else None
                rows.append({
                    "drug": drug,
                    "title": f["title"],
                    "level": f["level"],
                    "has_taper": bool(taper),
                    "taper_class": (taper or {}).get("drug_class", ""),
                    "ref": f.get("evidence_ref", ""),
                })
        rows.sort(key=lambda r: (not r["has_taper"], {"high": 0, "medium": 1}.get(r["level"], 2), r["drug"]))
        with_taper = sum(1 for r in rows if r["has_taper"])
        return {"ok": bool(rows), "candidates": rows[:6], "with_taper": with_taper,
                "summary": (f"{len(rows)} 个可谈的减药候选，其中 {with_taper} 个有现成渐减方案"
                            if rows else "本次药单里没有可优先讨论的减药候选")}
    return ["deprescribing_candidates"]
