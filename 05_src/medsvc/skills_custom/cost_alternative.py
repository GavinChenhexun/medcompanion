# -*- coding: utf-8 -*-
"""同类替代：在同一药理类别里找其它可选药（供与医生讨论，不自行更换）。"""
from medsvc import kb


def register(skill):
    @skill("cost_alternative", "在同一药理类别内列出可选替代药，方便与医生讨论更经济或有集采品种的方案",
           {"type": "object", "properties": {"meds": {"type": "array"}}, "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        used = {m.get("generic") for m in meds if isinstance(m, dict)}
        out = []
        for m in meds:
            g = m.get("generic") if isinstance(m, dict) else m
            drug = kb.BY_GENERIC.get(g or "")
            if not drug:
                continue
            grp = drug.get("group")
            if not grp:
                continue
            peers = [d["generic"] for d in kb.DRUGS if d.get("group") == grp and d["generic"] not in used]
            if peers:
                out.append({"drug": g, "group": grp, "options": peers[:5]})
        return {"ok": bool(out), "items": out[:5],
                "summary": (f"{len(out)} 个药存在同类替代，可与医生讨论" if out else "未找到同类替代")}
    return ["cost_alternative"]
