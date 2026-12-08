# -*- coding: utf-8 -*-
"""特色技能：家属照护清单。

把药单翻译成家属明天就能照着做的一张纸：几点吃什么、哪些要饭前、要带什么去复诊。
"""
from medsvc import kb
from medsvc.schedule import build_schedule


def register(skill):
    @skill("caregiver_checklist",
           "把药单整理成家属可执行的照护清单：分时段吃药、饭前饭后、复诊要带的东西",
           {"type": "object", "properties": {"meds": {"type": "array"}, "patient": {"type": "object"}},
            "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        patient = args.get("patient") or {}
        sch = build_schedule(meds)

        items = []
        for slot in sch["slots"]:
            if not slot["items"]:
                continue
            names = "、".join(
                f"{it['name']}{(' ' + it['dose']) if it.get('dose') else ''}" for it in slot["items"][:6]
            )
            items.append({"when": f"{slot['label']}（约 {slot['time']}）", "do": names})
        for it in sch["as_needed"]:
            items.append({"when": "需要时", "do": f"{it['name']}（按医生交代的用法）"})
        if sch["unparsed"]:
            names = "、".join(it["name"] for it in sch["unparsed"][:4])
            items.append({"when": "需确认", "do": f"{names} —— 频次不清楚，就诊时问一下医生"})

        antithrombotic = any(
            kb.BY_GENERIC.get(m.get("generic") if isinstance(m, dict) else m, {}).get("group")
            in {"anticoagulant", "DOAC", "antiplatelet"} for m in meds)
        carry = ["当前所有药盒（含中成药、保健品）", "最近一次化验单", "这份用药清单"]
        if antithrombotic:
            carry.append("抗凝/抗血小板药的用药记录（有无漏服、出血）")

        notes = []
        if antithrombotic:
            notes.append("留意牙龈出血、黑便、皮下瘀斑，出现任一项当天就医")
        if any(kb.BY_GENERIC.get(m.get("generic") if isinstance(m, dict) else m, {}).get("hypo") for m in meds):
            notes.append("随身带糖果或含糖饮料，出现心慌出汗先补糖")
        if patient.get("frail"):
            notes.append("起身慢一点：先坐 30 秒再站，夜间开小灯")

        return {"ok": bool(items), "checklist": items, "carry": carry, "notes": notes,
                "summary": f"生成 {len(items)} 个时段的照护清单，复诊需带 {len(carry)} 样东西"}
    return ["caregiver_checklist"]
