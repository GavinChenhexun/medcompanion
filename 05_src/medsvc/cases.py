# -*- coding: utf-8 -*-
"""病例库：8 例人工撰写的代表病例 + 48 例按模板生成并注入陷阱的病例。

所有病例均为合成数据，不含任何真实患者信息。
"""
from __future__ import annotations

import copy
from typing import Any

# ---------------------------------------------------------------- 人工撰写病例
AUTHORED: list[dict] = [
    {
        "case_id": "CASE-001", "name": "李桂芬", "age": 81, "sex": "F", "weight_kg": 52, "scr_umol": 168,
        "comorbidities": ["2型糖尿病", "慢性肾脏病4期", "高血压", "骨质疏松"],
        "symptoms": ["乏力", "下肢水肿"],
        "meds": [
            {"raw": "格华止 0.5g bid", "duration_weeks": 300, "source": "hospital", "indication": "糖尿病"},
            {"raw": "亚莫利 2mg qd", "duration_weeks": 260, "source": "hospital", "indication": "糖尿病"},
            {"raw": "阿卡波糖 50mg tid", "duration_weeks": 260, "source": "hospital", "indication": "糖尿病"},
            {"raw": "络活喜 5mg qd", "duration_weeks": 400, "source": "hospital", "indication": "高血压"},
            {"raw": "钙尔奇 D 1片 qd", "duration_weeks": 120, "source": "otc", "indication": "骨质疏松"},
        ],
        "expected": ["renal:二甲双胍:45", "renal:格列美脲:45", "pim:BEERS2023-SU:"],
        "note": "肾功能不全合并长效磺脲类",
    },
    {
        "case_id": "CASE-002", "name": "张建国", "age": 76, "sex": "M", "weight_kg": 65, "scr_umol": 105,
        "comorbidities": ["心房颤动", "高血压", "冠心病"],
        "symptoms": ["牙龈出血", "黑便1次"],
        "meds": [
            {"raw": "华法林 2.5mg qd", "duration_weeks": 200, "source": "hospital", "indication": "房颤抗凝"},
            {"raw": "拜阿司匹灵 100mg qd", "duration_weeks": 400, "source": "hospital", "indication": "冠心病"},
            {"raw": "倍他乐克 25mg bid", "duration_weeks": 400, "source": "hospital", "indication": "高血压"},
            {"raw": "立普妥 20mg qn", "duration_weeks": 300, "source": "hospital", "indication": "冠心病"},
        ],
        "expected": ["ddi:华法林|阿司匹林", "pim:STOPP3-DOUBLE-ANTITHROMBOTIC:"],
        "note": "抗凝联合抗血小板且已有出血征象",
    },
    {
        "case_id": "CASE-003", "name": "王秀英", "age": 79, "sex": "F", "weight_kg": 48, "scr_umol": 95,
        "comorbidities": ["失眠", "焦虑状态", "高血压"],
        "symptoms": ["夜间起床跌倒1次", "白天嗜睡", "记忆下降"],
        "meds": [
            {"raw": "舒乐安定 2mg qn", "duration_weeks": 156, "source": "hospital", "indication": ""},
            {"raw": "思诺思 10mg qn", "duration_weeks": 60, "source": "hospital", "indication": ""},
            {"raw": "络活喜 5mg qd", "duration_weeks": 300, "source": "hospital", "indication": "高血压"},
            {"raw": "扑尔敏 4mg qn", "duration_weeks": 30, "source": "otc", "indication": "皮肤瘙痒"},
        ],
        "expected": ["pim:BEERS2023-BZD-LONG:", "pim:BEERS2023-ZDRUG:", "pim:BEERS2023-ANTIHISTAMINE1:",
                     "fall:frids", "acb:high"],
        "note": "镇静催眠药叠加，伴跌倒与白天嗜睡",
    },
    {
        "case_id": "CASE-004", "name": "陈国强", "age": 72, "sex": "M", "weight_kg": 70, "scr_umol": 88,
        "comorbidities": ["高血压", "反流性食管炎"],
        "symptoms": ["腹胀"],
        "meds": [
            {"raw": "洛赛克 20mg qd", "duration_weeks": 120, "source": "hospital", "indication": ""},
            {"raw": "泮托拉唑 40mg qd", "duration_weeks": 90, "source": "hospital", "indication": ""},
            {"raw": "络活喜 5mg qd", "duration_weeks": 400, "source": "hospital", "indication": "高血压"},
        ],
        "expected": ["dup:PPI", "pim:BEERS2023-PPI-NOINDICATION:", "indication:奥美拉唑", "indication:泮托拉唑"],
        "note": "两种 PPI 叠加且无适应证记录",
    },
    {
        "case_id": "CASE-005", "name": "刘志强", "age": 74, "sex": "M", "weight_kg": 68, "scr_umol": 128,
        "comorbidities": ["心房颤动", "骨关节炎", "高血压"],
        "symptoms": ["膝关节疼痛", "胃部不适"],
        "meds": [
            {"raw": "华法林 3mg qd", "duration_weeks": 150, "source": "hospital", "indication": "房颤抗凝"},
            {"raw": "西乐葆 200mg qd", "duration_weeks": 16, "source": "hospital", "indication": "关节痛"},
            {"raw": "氨氯地平 5mg qd", "duration_weeks": 300, "source": "hospital", "indication": "高血压"},
        ],
        "expected": ["pim:BEERS2023-NSAID-CHRONIC:", "pim:BEERS2023-NSAID-ANTICOAG:", "ddi:华法林|NSAID"],
        "note": "抗凝患者长期使用 NSAIDs",
    },
    {
        "case_id": "CASE-006", "name": "赵美兰", "age": 83, "sex": "F", "weight_kg": 45, "scr_umol": 110,
        "comorbidities": ["阿尔茨海默病", "高血压", "失眠"],
        "symptoms": ["家属诉夜间吵闹", "走路不稳"],
        "meds": [
            {"raw": "安理申 5mg qn", "duration_weeks": 100, "source": "hospital", "indication": "认知障碍"},
            {"raw": "思瑞康 25mg qn", "duration_weeks": 80, "source": "hospital", "indication": "行为症状"},
            {"raw": "再普乐 2.5mg qn", "duration_weeks": 40, "source": "hospital", "indication": "行为症状"},
            {"raw": "络活喜 5mg qd", "duration_weeks": 300, "source": "hospital", "indication": "高血压"},
        ],
        "expected": ["pim:BEERS2023-ANTIPSYCHOTIC-DEMENTIA:", "fall:frids"],
        "note": "痴呆患者抗精神病药叠加",
    },
    {
        "case_id": "CASE-007", "name": "王德福", "age": 78, "sex": "M", "weight_kg": 58, "scr_umol": 200,
        "comorbidities": ["高血压", "2型糖尿病", "慢性肾脏病3b期", "冠心病", "失眠", "骨关节炎"],
        "symptoms": ["近半年跌倒2次", "头晕", "夜间起床多", "乏力"],
        "frail": True,
        "allergies": ["阿司匹林"],
        "adr_history": [{"drug": "艾司唑仑", "reaction": "服药后晨起跌倒"}],
        "report": {
            "text": "体检日期 2026-09-18　血钾 3.1 mmol/L　血钠 133 mmol/L　血红蛋白 96 g/L　"
                    "血小板 118 ×10⁹/L　白蛋白 38 g/L　糖化血红蛋白 6.4 %　血肌酐 200 μmol/L　"
                    "丙氨酸氨基转移酶 68 U/L　空腹血糖 5.2 mmol/L",
            "labs": [
                {"code": "K", "name": "血钾", "value": 3.1, "unit": "mmol/L"},
                {"code": "NA", "name": "血钠", "value": 133, "unit": "mmol/L"},
                {"code": "HB", "name": "血红蛋白", "value": 96, "unit": "g/L"},
                {"code": "PLT", "name": "血小板", "value": 118, "unit": "×10⁹/L"},
                {"code": "ALB", "name": "白蛋白", "value": 38, "unit": "g/L"},
                {"code": "HBA1C", "name": "糖化血红蛋白", "value": 6.4, "unit": "%"},
                {"code": "SCR", "name": "血肌酐", "value": 200, "unit": "μmol/L"},
                {"code": "ALT", "name": "丙氨酸氨基转移酶", "value": 68, "unit": "U/L"},
                {"code": "GLU", "name": "空腹血糖", "value": 5.2, "unit": "mmol/L"},
            ],
        },
        "meds": [
            {"raw": "络活喜 5mg qd", "duration_weeks": 400, "source": "hospital", "indication": "高血压"},
            {"raw": "拜阿司匹灵 100mg qd", "duration_weeks": 380, "source": "hospital", "indication": "冠心病"},
            {"raw": "波立维 75mg qd", "duration_weeks": 60, "source": "hospital", "indication": "支架术后"},
            {"raw": "洛赛克 20mg qd", "duration_weeks": 104, "source": "hospital", "indication": ""},
            {"raw": "奥克 20mg qd", "duration_weeks": 30, "source": "hospital", "indication": ""},
            {"raw": "舒乐安定 2mg qn", "duration_weeks": 200, "source": "hospital", "indication": ""},
            {"raw": "亚莫利 2mg qd", "duration_weeks": 300, "source": "hospital", "indication": "糖尿病"},
            {"raw": "格华止 0.5g bid", "duration_weeks": 300, "source": "hospital", "indication": "糖尿病"},
            {"raw": "阿斯美 2粒 tid", "duration_weeks": 20, "source": "hospital", "indication": "咳嗽"},
            {"raw": "复方甘草片 3片 tid", "duration_weeks": 12, "source": "otc", "indication": "咳嗽"},
            {"raw": "速尿 20mg qd", "duration_weeks": 200, "source": "hospital", "indication": "水肿"},
            {"raw": "地高辛 0.25mg qd", "duration_weeks": 200, "source": "hospital", "indication": "心衰"},
            {"raw": "可达龙 0.2g qd", "duration_weeks": 150, "source": "hospital", "indication": "心律失常"},
            {"raw": "西乐葆 200mg qd", "duration_weeks": 6, "source": "otc", "indication": "膝盖痛（家属自购）"},
        ],
        "expected": [
            "allergy:阿司匹林", "adr:艾司唑仑",
            "pim:BEERS2023-BZD-LONG:", "pim:BEERS2023-SU:", "pim:CN2017-GLYCYRRHIZA:",
            "pim:BEERS2023-DIGOXIN-DOSE:", "pim:BEERS2023-ANTICHOLINERGIC:",
            "pim:BEERS2023-NSAID-ANTICOAG:",
            "renal:二甲双胍:45", "renal:地高辛:30",
            "ddi:地高辛|胺碘酮", "ddi:地高辛|呋塞米", "ddi:氯吡格雷|奥美拉唑",
            "ddi:复方甲氧那明|BZD", "acb:high", "fall:frids",
            "lab:K:low", "lab:HB:low", "goal:hba1c",
        ],
        "note": "演示主病例：14 条记录、含复方与中成药、体检报告与过敏史",
    },
    {
        "case_id": "CASE-008", "name": "孙玉兰", "age": 77, "sex": "F", "weight_kg": 50, "scr_umol": 92,
        "comorbidities": ["帕金森病", "膀胱过度活动症", "过敏性鼻炎"],
        "symptoms": ["便秘", "排尿困难", "记忆下降"],
        "meds": [
            {"raw": "安坦 2mg bid", "duration_weeks": 200, "source": "hospital", "indication": "帕金森"},
            {"raw": "卫喜康 5mg qd", "duration_weeks": 60, "source": "hospital", "indication": "尿频"},
            {"raw": "扑尔敏 4mg qn", "duration_weeks": 40, "source": "otc", "indication": "鼻炎"},
        ],
        "expected": ["acb:high", "pim:BEERS2023-ANTICHOLINERGIC:", "pim:BEERS2023-ANTIHISTAMINE1:"],
        "note": "三种抗胆碱能药物叠加（无报告、无过敏史）",
    },
    {
        "case_id": "CASE-009", "name": "周桂香", "age": 84, "sex": "F", "weight_kg": 46, "scr_umol": 150,
        "comorbidities": ["高血压", "糖尿病", "慢性肾脏病3b期", "骨关节炎", "抑郁症"],
        "symptoms": ["乏力", "食欲差", "体位性头晕"],
        "frail": True,
        "allergies": ["磺胺"],
        "adr_history": [{"drug": "舍曲林", "reaction": "低钠血症"}],
        "report": {
            "text": "血钾 5.6 mmol/L　血钠 128 mmol/L　血肌酐 150 μmol/L　血红蛋白 105 g/L　"
                    "糖化血红蛋白 6.2 %　促甲状腺激素 6.8 mIU/L　肌酸激酶 260 U/L",
            "labs": [
                {"code": "K", "name": "血钾", "value": 5.6, "unit": "mmol/L"},
                {"code": "NA", "name": "血钠", "value": 128, "unit": "mmol/L"},
                {"code": "SCR", "name": "血肌酐", "value": 150, "unit": "μmol/L"},
                {"code": "HB", "name": "血红蛋白", "value": 105, "unit": "g/L"},
                {"code": "HBA1C", "name": "糖化血红蛋白", "value": 6.2, "unit": "%"},
                {"code": "TSH", "name": "促甲状腺激素", "value": 6.8, "unit": "mIU/L"},
                {"code": "CK", "name": "肌酸激酶", "value": 260, "unit": "U/L"},
            ],
        },
        "meds": [
            {"raw": "安博维 150mg qd", "duration_weeks": 200, "source": "hospital", "indication": "高血压"},
            {"raw": "安体舒通 20mg qd", "duration_weeks": 100, "source": "hospital", "indication": "水肿"},
            {"raw": "亚莫利 1mg qd", "duration_weeks": 200, "source": "hospital", "indication": "糖尿病"},
            {"raw": "来士普 10mg qd", "duration_weeks": 80, "source": "hospital", "indication": "抑郁"},
            {"raw": "立普妥 20mg qn", "duration_weeks": 150, "source": "hospital", "indication": "血脂"},
            {"raw": "优甲乐 50μg qd", "duration_weeks": 300, "source": "hospital", "indication": "甲减"},
        ],
        "expected": ["adr:舍曲林", "lab:K:high", "lab:NA:low",
                     "lab:CK:high", "goal:hba1c", "pim:BEERS2023-SU:"],
        "note": "高钾 + 低钠 + 肌酶升高，过敏史未命中当前用药（阴性对照）",
    },
]

# ---------------------------------------------------------------- 生成病例
PROFILES: dict[str, dict] = {
    "P1": {"comorbidities": ["高血压", "冠心病"], "meds": [
        {"raw": "氨氯地平 5mg qd", "duration_weeks": 300, "source": "hospital", "indication": "高血压"},
        {"raw": "阿司匹林肠溶片 100mg qd", "duration_weeks": 300, "source": "hospital", "indication": "冠心病"},
        {"raw": "阿托伐他汀 20mg qn", "duration_weeks": 260, "source": "hospital", "indication": "冠心病"},
    ]},
    "P2": {"comorbidities": ["2型糖尿病", "慢性肾脏病3b期"], "meds": [
        {"raw": "二甲双胍 0.5g bid", "duration_weeks": 240, "source": "hospital", "indication": "糖尿病"},
        {"raw": "阿卡波糖 50mg tid", "duration_weeks": 240, "source": "hospital", "indication": "糖尿病"},
    ]},
    "P3": {"comorbidities": ["失眠", "骨关节炎"], "meds": [
        {"raw": "艾司唑仑 1mg qn", "duration_weeks": 30, "source": "hospital", "indication": ""},
        {"raw": "布洛芬 0.3g bid", "duration_weeks": 4, "source": "otc", "indication": "关节痛"},
    ]},
    "P4": {"comorbidities": ["心房颤动", "高血压"], "meds": [
        {"raw": "华法林 2.5mg qd", "duration_weeks": 200, "source": "hospital", "indication": "房颤抗凝"},
        {"raw": "美托洛尔 25mg bid", "duration_weeks": 200, "source": "hospital", "indication": "高血压"},
    ]},
    "P5": {"comorbidities": ["阿尔茨海默病", "高血压"], "meds": [
        {"raw": "多奈哌齐 5mg qn", "duration_weeks": 90, "source": "hospital", "indication": "认知障碍"},
        {"raw": "氨氯地平 5mg qd", "duration_weeks": 260, "source": "hospital", "indication": "高血压"},
    ]},
}

TRAPS: dict[str, dict] = {
    "T01": {"meds": [{"raw": "奥美拉唑 20mg qd", "duration_weeks": 100, "source": "hospital", "indication": ""},
                     {"raw": "泮托拉唑 40mg qd", "duration_weeks": 80, "source": "hospital", "indication": ""}],
            "expected": ["dup:PPI", "pim:BEERS2023-PPI-NOINDICATION:"]},
    "T02": {"meds": [{"raw": "舒乐安定 2mg qn", "duration_weeks": 120, "source": "hospital", "indication": ""}],
            "expected": ["pim:BEERS2023-BZD-LONG:"]},
    "T03": {"meds": [{"raw": "格列美脲 2mg qd", "duration_weeks": 200, "source": "hospital", "indication": "糖尿病"}],
            "expected": ["pim:BEERS2023-SU:"]},
    "T04": {"meds": [{"raw": "华法林 2.5mg qd", "duration_weeks": 200, "source": "hospital", "indication": "房颤抗凝"},
                     {"raw": "阿司匹林 100mg qd", "duration_weeks": 200, "source": "hospital", "indication": "冠心病"}],
            "expected": ["ddi:华法林|阿司匹林"]},
    "T05": {"meds": [{"raw": "阿斯美 2粒 tid", "duration_weeks": 8, "source": "hospital", "indication": "咳嗽"}],
            "expected": ["acb:high"]},
    "T06": {"meds": [{"raw": "安坦 2mg bid", "duration_weeks": 100, "source": "hospital", "indication": "帕金森"}],
            "expected": ["acb:high"]},
    "T07": {"meds": [{"raw": "格华止 0.5g bid", "duration_weeks": 200, "source": "hospital", "indication": "糖尿病"}],
            "expected": ["renal:二甲双胍:45"]},
    "T08": {"meds": [{"raw": "复方甘草片 3片 tid", "duration_weeks": 8, "source": "otc", "indication": "咳嗽"}],
            "expected": ["pim:CN2017-GLYCYRRHIZA:"]},
    "T09": {"meds": [{"raw": "地高辛 0.25mg qd", "duration_weeks": 100, "source": "hospital", "indication": "心衰"}],
            "expected": ["pim:BEERS2023-DIGOXIN-DOSE:"]},
    "T10": {"meds": [{"raw": "塞来昔布 200mg qd", "duration_weeks": 20, "source": "hospital", "indication": "关节痛"}],
            "expected": ["pim:BEERS2023-NSAID-CHRONIC:"]},
    "T11": {"meds": [{"raw": "氯吡格雷 75mg qd", "duration_weeks": 60, "source": "hospital", "indication": "支架术后"}],
            "expected": []},
    "T12": {"meds": [{"raw": "曲马多 50mg bid", "duration_weeks": 12, "source": "hospital", "indication": "疼痛"}],
            "expected": []},
}

_TRAP_ORDER = ["T01", "T02", "T03", "T04", "T05", "T06", "T07", "T08", "T09", "T10", "T11", "T12"]


def _generated() -> list[dict]:
    cases: list[dict] = []
    idx = 0
    profile_ids = ["P1", "P2", "P3", "P4", "P5"]
    for pi, pid in enumerate(profile_ids):
        prof = PROFILES[pid]
        for combo in range(8):
            idx += 1
            traps = [_TRAP_ORDER[(pi * 3 + combo + k) % len(_TRAP_ORDER)] for k in range(2)]
            meds = copy.deepcopy(prof["meds"])
            expected: list[str] = []
            for t in traps:
                meds += copy.deepcopy(TRAPS[t]["meds"])
                expected += TRAPS[t]["expected"]
            cases.append({
                "case_id": f"GEN-{idx:03d}",
                "name": f"生成病例{idx:03d}",
                "age": 68 + (idx * 7) % 22,
                "sex": "F" if idx % 2 else "M",
                "weight_kg": 50 + (idx * 3) % 25,
                # 注入 T07（二甲双胍肾功能）时，同步把肌酐设为肾功能不全水平，
                # 否则病例本身不构成触发条件，属于病例设计缺陷而非引擎漏检。
                "scr_umol": 210 if "T07" in traps else 80 + (idx * 11) % 130,
                "comorbidities": copy.deepcopy(prof["comorbidities"]),
                "symptoms": ["乏力"] if idx % 3 == 0 else [],
                "meds": meds,
                "expected": expected,
                "note": f"模板 {pid} + 陷阱 {','.join(traps)}",
            })
    return cases


GENERATED = _generated()
ALL_CASES: dict[str, dict] = {c["case_id"]: c for c in AUTHORED + GENERATED}


def get_case(case_id: str) -> dict:
    return copy.deepcopy(ALL_CASES[case_id])


def list_cases() -> list[dict]:
    return [{"case_id": c["case_id"], "name": c["name"], "age": c["age"],
             "n_meds": len(c["meds"]), "note": c.get("note", "")}
            for c in AUTHORED + GENERATED]
