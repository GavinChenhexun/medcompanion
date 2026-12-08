# -*- coding: utf-8 -*-
"""特色技能：饮食-药物相互作用提示。

只做「提醒与核对」，不给停换药结论。数据是常见饮食场景，出处写在 skill 里。
"""
from medsvc import kb

FOOD_RULES = [
    {"groups": ["anticoagulant"], "food": "绿叶蔬菜（菠菜、油菜）、动物肝脏、纳豆",
     "why": "维生素 K 含量高，会削弱华法林抗凝效果；关键是「量稳定」而不是完全不吃",
     "ref": "华法林说明书"},
    {"groups": ["statin"], "food": "西柚（葡萄柚）及其果汁",
     "why": "抑制 CYP3A4，可升高他汀血药浓度、增加肌病风险",
     "ref": "他汀说明书"},
    {"groups": ["CCB-DHP", "CCB-NDHP"], "food": "西柚汁",
     "why": "抑制 CYP3A4，部分钙通道阻滞剂血压下降过猛",
     "ref": "药品说明书"},
    {"groups": ["ACEI", "ARB", "MRA"], "food": "低钠盐、代盐、大量香蕉橙子",
     "why": "低钠盐多含氯化钾，与保钾类药物叠加有高钾风险",
     "ref": "药品说明书; 老年人多重用药安全管理专家共识"},
    {"groups": ["thyroid"], "food": "豆浆、牛奶、钙铁剂、浓咖啡",
     "why": "影响左甲状腺素吸收，需间隔至少 4 小时",
     "ref": "左甲状腺素说明书"},
    {"groups": ["fluoroquinolone", "tetracycline"], "food": "牛奶、钙片、铁剂、铝镁抗酸剂",
     "why": "金属离子螯合抗菌药，吸收明显下降",
     "ref": "药品说明书"},
    {"groups": ["SU", "insulin", "meglitinide"], "food": "空腹饮酒、漏餐",
     "why": "酒精与漏餐都会放大低血糖风险，老年人尤其危险",
     "ref": "中国老年糖尿病诊疗指南"},
    {"groups": ["digoxin"], "food": "高纤维饮食、甘草制品",
     "why": "膳食纤维影响吸收；甘草致低钾会增加地高辛毒性",
     "ref": "地高辛说明书"},
    {"groups": ["opioid"], "food": "饮酒、大量干硬食物",
     "why": "酒精加重中枢抑制；阿片本身致便秘，需保证饮水与膳食纤维",
     "ref": "药品说明书"},
]


def register(skill):
    @skill("food_drug_interaction",
           "检查当前用药与常见饮食的相互影响（华法林与绿叶菜、他汀与西柚、低钠盐与保钾药等）",
           {"type": "object", "properties": {"meds": {"type": "array"}}, "required": ["meds"]})
    def _run(args: dict) -> dict:
        meds = args.get("meds") or []
        hits = []
        for m in meds:
            g = m.get("generic") if isinstance(m, dict) else m
            drug = kb.BY_GENERIC.get(g or "")
            if not drug:
                continue
            for rule in FOOD_RULES:
                if drug.get("group") in rule["groups"]:
                    hits.append({"drug": g, "food": rule["food"], "why": rule["why"], "ref": rule["ref"]})
        # 去重（同一条提示只留一次）
        seen, unique = set(), []
        for h in hits:
            key = (h["food"], h["why"])
            if key in seen:
                continue
            seen.add(key)
            unique.append(h)
        return {"ok": bool(unique), "items": unique[:6],
                "summary": (f"发现 {len(unique)} 组饮食注意点" if unique else "未发现常见饮食冲突")}
    return ["food_drug_interaction"]
