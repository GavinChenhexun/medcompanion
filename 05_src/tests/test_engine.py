# -*- coding: utf-8 -*-
"""单元测试：python -m unittest discover -s tests -v"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ["ANXIN_LLM"] = "off"  # 单元测试不得联网
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from medsvc import kb  # noqa: E402
from medsvc.agent import analyze, build_questions, intake, verify  # noqa: E402
from medsvc.cases import get_case  # noqa: E402
from medsvc.engine import (acb_burden, check_ddi, check_duplicate, compute_renal,  # noqa: E402
                           check_renal_dose)
from medsvc.normalize import components, normalize  # noqa: E402


def _med(raw, **kw):
    base = {"raw": raw, "generic": normalize(raw)["generic"], "dose": None, "unit": None,
            "duration_weeks": 100, "source": "hospital", "indication": ""}
    base.update(kw)
    return base


class TestRenal(unittest.TestCase):
    def test_cockcroft_gault_and_ckd_epi(self):
        r = compute_renal(78, "M", 58, 200)
        self.assertAlmostEqual(r["crcl"], 22.1, delta=0.3)
        self.assertAlmostEqual(r["egfr"], 28.9, delta=0.5)
        self.assertEqual(r["stage"], "G4")

    def test_female_factor(self):
        m = compute_renal(70, "M", 60, 100)
        f = compute_renal(70, "F", 60, 100)
        self.assertAlmostEqual(f["crcl"], m["crcl"] * 0.85, delta=0.2)

    def test_renal_dose_contraindication(self):
        meds = [_med("格华止 0.5g bid")]
        out = check_renal_dose(meds, {"egfr": 25})
        self.assertTrue(out)
        self.assertIn("禁用", out[0]["detail"])


class TestNormalize(unittest.TestCase):
    def test_alias_brand_name(self):
        self.assertEqual(normalize("络活喜 5mg qd")["generic"], "氨氯地平")
        self.assertEqual(normalize("洛赛克")["generic"], "奥美拉唑")

    def test_unresolved_returns_none(self):
        r = normalize("某不明药片 1粒")
        self.assertIsNone(r["generic"])
        self.assertLess(r["confidence"], 0.8)

    def test_compound_components(self):
        comps = components("复方甲氧那明")
        self.assertIn("氯苯那敏", comps)
        self.assertIn("茶碱", comps)


class TestDuplicateAndDdi(unittest.TestCase):
    def test_duplicate_ppi(self):
        meds = [_med("奥美拉唑 20mg qd"), _med("泮托拉唑 40mg qd")]
        keys = [f["key"] for f in check_duplicate(meds)]
        self.assertIn("dup:PPI", keys)

    def test_same_drug_two_sources(self):
        meds = [_med("洛赛克 20mg qd"), _med("奥克 20mg qd")]
        keys = [f["key"] for f in check_duplicate(meds)]
        self.assertTrue(any(k.startswith("dup:same:") for k in keys))

    def test_warfarin_aspirin_ddi(self):
        meds = [_med("华法林 2.5mg qd"), _med("拜阿司匹灵 100mg qd")]
        out = check_ddi(meds)
        self.assertTrue(any("华法林" in f["title"] and "阿司匹林" in f["title"] for f in out))

    def test_ddi_reaches_compound_ingredient(self):
        # 复方甲氧那明含氯苯那敏，应能命中与苯二氮䓬的中枢抑制相互作用
        meds = [_med("阿斯美 2粒 tid"), _med("舒乐安定 2mg qn")]
        out = check_ddi(meds)
        self.assertTrue(out)


class TestAcb(unittest.TestCase):
    def test_no_double_count_for_compound(self):
        # 复方甲氧那明本身 3 分、成分氯苯那敏同为 3 分，不应相加为 6
        meds = [_med("阿斯美 2粒 tid")]
        self.assertEqual(acb_burden(meds)["total"], 3)

    def test_high_threshold(self):
        meds = [_med("阿斯美 2粒 tid"), _med("速尿 20mg qd")]
        out = acb_burden(meds)
        self.assertEqual(out["total"], 4)
        self.assertTrue(out["high"])


class TestAgentFlow(unittest.TestCase):
    def test_intake_resolves_all_in_demo_case(self):
        case = get_case("CASE-007")
        out = intake(case)
        self.assertEqual(out["resolved"], out["total"])
        self.assertEqual(out["total"], len(case["meds"]))

    def test_questions_deduplicated(self):
        case = get_case("CASE-007")
        out = intake(case)
        qs = build_questions(out["meds"], {"age": case["age"], "egfr": 28.9})
        ids = [q["question"] for q in qs]
        self.assertEqual(len(ids), len(set(ids)))

    def test_verify_downgrades_missing_evidence(self):
        props = [{"drug": "X", "action": "stop", "evidence_ref": "", "confidence": "high"}]
        out = verify(props)
        self.assertEqual(out[0]["confidence"], "low")
        self.assertEqual(out[0]["status"], "需药师人工核查")

    def test_demo_case_has_high_risk_findings(self):
        s = analyze("CASE-007")
        self.assertGreaterEqual(s["stats"]["n_high"], 10)
        self.assertEqual(s["acb"]["total"], 6)
        # 过敏禁忌必须排在所有风险的第一位
        self.assertEqual(s["findings"][0]["type"], "allergy")
        self.assertAlmostEqual(s["findings"][0]["priority"], 100.0)
        # 二甲双胍在 eGFR < 30 时必须进入提案
        self.assertIn("二甲双胍", [p["drug"] for p in s["proposals"]])
        # 每条提案都必须有出处
        for p in s["proposals"]:
            self.assertTrue(p["evidence_ref"])

    def test_naive_patient_has_few_findings(self):
        s = analyze("CASE-008")
        self.assertLess(s["stats"]["n_meds"], 5)

    def test_all_rules_have_evidence(self):
        for rule in kb.RULES:
            self.assertTrue(rule.get("evidence_ref"), rule["rule_id"])


class TestUserPayload(unittest.TestCase):
    """界面录入 → 病例 → 分析 的端到端路径。"""

    def _payload(self, **kw):
        base = {
            "patient": {"name": "测试", "age": 80, "sex": "F", "weight_kg": 52,
                        "comorbidities": ["高血压"], "symptoms": ["跌倒"], "frail": True},
            "meds": [{"raw": "舒乐安定 2mg qn", "duration_weeks": 100, "indication": "", "source": "hospital"},
                     {"raw": "阿斯美 2粒 tid", "duration_weeks": 6, "indication": "咳嗽", "source": "hospital"}],
            "report": {"text": "血钾 3.2 mmol/L　糖化血红蛋白 6.3 %", "labs": []},
            "allergies": ["阿司匹林"], "adr_history": [],
        }
        base.update(kw)
        return base

    def test_case_from_payload(self):
        from medsvc.agent import case_from_payload
        case = case_from_payload(self._payload())
        self.assertEqual(len(case["meds"]), 2)
        self.assertTrue(case["scr_estimated"])
        self.assertAlmostEqual(case["scr_umol"], 72)

    def test_case_from_payload_reads_scr_from_report(self):
        from medsvc.agent import case_from_payload
        p = self._payload()
        p["report"] = {"text": "", "labs": [{"code": "SCR", "name": "血肌酐", "value": 180, "unit": "μmol/L"}]}
        case = case_from_payload(p)
        self.assertFalse(case["scr_estimated"])
        self.assertAlmostEqual(case["scr_umol"], 180)

    def test_payload_analysis_finds_risks(self):
        from medsvc.agent import analyze, case_from_payload
        case = case_from_payload(self._payload())
        s = analyze("USER", case)
        self.assertGreaterEqual(len(s["findings"]), 4)
        self.assertTrue(all(p["evidence_ref"] for p in s["proposals"]))
        self.assertTrue(any(q["id"] == "Q-SCR" for q in s["questions"]))

    def test_empty_meds_rejected(self):
        from medsvc.agent import case_from_payload
        case = case_from_payload({"meds": []})
        self.assertEqual(case["meds"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
