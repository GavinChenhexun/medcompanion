# -*- coding: utf-8 -*-
"""剂量核对：把药单上的剂量和常见成人/老年常用区间比一比。

只提示「偏高/偏低/需复核」，不给改量建议。
"""
from medsvc import kb

RANGES = {
    "华法林": (0.625, 10, "按 INR 个体化，通常 1.25-5mg/日"),
    "地高辛": (0.0625, 0.25, "老年通常 ≤0.125mg/日"),
    "胺碘酮": (100, 400, "维持量通常 200mg/日"),
    "二甲双胍": (500, 2000, "eGFR<30 禁用"),
    "格列美脲": (1, 6, "老年起始 1mg"),
    "格列齐特": (30, 240, ""),
    "氨氯地平": (2.5, 10, ""),
    "左旋氨氯地平": (1.25, 5, ""),
    "美托洛尔": (25, 200, "缓释片一日一次"),
    "比索洛尔": (1.25, 10, ""),
    "呋塞米": (20, 80, "注意电解质"),
    "螺内酯": (12.5, 50, "监测血钾"),
    "缬沙坦": (80, 320, ""),
    "氯沙坦": (50, 100, ""),
    "阿托伐他汀": (10, 80, ""),
    "瑞舒伐他汀": (5, 20, "亚洲人常用 5-10mg"),
    "艾司唑仑": (0.5, 2, "老年建议 ≤1mg"),
    "唑吡坦": (5, 10, "老年 5mg"),
    "奥氮平": (2.5, 20, "老年起始 2.5mg"),
    "喹硫平": (12.5, 400, ""),
    "多奈哌齐": (5, 10, ""),
    "左甲状腺素": (25, 200, "老年起始 12.5-25μg"),
}


def _num(text: str):
    import re
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)", str(text or ""))
    return float(m.group(1)) if m else None


def register(skill):
    @skill("dose_verify", "把药单剂量与常用剂量区间比对，标出偏高/偏低/需复核（不给改量建议）",
           {"type": "object", "properties": {"meds": {"type": "array"}}, "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        rows = []
        for m in meds:
            g = m.get("generic") if isinstance(m, dict) else m
            raw = (m.get("raw") if isinstance(m, dict) else "") or ""
            if g not in RANGES:
                continue
            dose = _num(m.get("dose") if isinstance(m, dict) else None) or _num(raw)
            if dose is None:
                continue
            low, high, note = RANGES[g]
            if dose > high:
                rows.append({"drug": g, "dose": dose, "verdict": "偏高", "range": f"{low}-{high}", "note": note})
            elif dose < low:
                rows.append({"drug": g, "dose": dose, "verdict": "偏低", "range": f"{low}-{high}", "note": note})
        return {"ok": True, "items": rows[:6],
                "summary": (f"{len(rows)} 个剂量超出常用区间，需医生复核" if rows else "各药剂量均在常用区间内")}
    return ["dose_verify"]
