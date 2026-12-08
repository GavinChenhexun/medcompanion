# -*- coding: utf-8 -*-
"""评审问题回归测试：四处高危 bug、排班频次、药库覆盖。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ["ANXIN_LLM"] = "off"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from medsvc import kb, selfcheck, skills  # noqa: E402
from medsvc.agent_loop import _merge_findings  # noqa: E402
from medsvc.engine import check_ddi, check_pim  # noqa: E402
from medsvc.normalize import normalize  # noqa: E402
from medsvc.schedule import parse_med  # noqa: E402


def _med(raw, **kw):
    base = {"raw": raw, "generic": normalize(raw)["generic"], "dose": 100, "unit": "mg",
            "duration_weeks": 100, "source": "hospital", "indication": ""}
    base.update(kw)
    return base


class TestSelfDoseFalsePositive(unittest.TestCase):
    def test_single_aspirin_is_not_dual_antiplatelet(self):
        med = _med("拜阿司匹灵 100mg qd")
        self.assertEqual(med["generic"], "阿司匹林")
        patient = {"age": 70, "sex": "M", "egfr": 80,
                   "comorbidities": ["冠心病"], "_meds": [med]}
        titles = [f["title"] for f in check_pim([med], patient)]
        self.assertFalse(any("双重抗栓" in t or "双重抗血小板" in t for t in titles), titles)


class TestAspirinAllergyLabel(unittest.TestCase):
    def test_clopidogrel_is_not_called_nsaid(self):
        skills.reload_custom()
        out = skills.call("allergy_fuzzy", {
            "allergies": ["阿司匹林"],
            "meds": [{"raw": "波立维 75mg qd"}, {"raw": "替格瑞洛 90mg bid"}],
        })
        for hit in out.get("hits") or []:
            self.assertNotIn("NSAID", str(hit.get("message") or ""), hit)

    def test_ibuprofen_still_flagged_as_nsaid(self):
        skills.reload_custom()
        out = skills.call("allergy_fuzzy", {
            "allergies": ["阿司匹林"],
            "meds": [{"raw": "布洛芬 0.3g tid"}],
        })
        msgs = " ".join(str(h.get("message") or "") for h in (out.get("hits") or []))
        self.assertIn("NSAID", msgs)


class TestSelfcheckFabrication(unittest.TestCase):
    def test_rejects_wrong_age_and_absolute_claim(self):
        result = {"findings": [{"title": "过敏风险：四环素", "level": "high",
                                "evidence_ref": "过敏模糊匹配（Agent 工具）"}]}
        text = ("【最重要的风险】\n"
                "1. 45 岁患者必然肾衰（依据：规则引擎）\n"
                "【可以怎么处理】\n请医生确认\n【还需要确认】\n无")
        out = selfcheck.check(result, text, tools=["scan_risks"], patient={"age": 78})
        self.assertFalse(out["ok"])
        joined = " ".join(out["issues"])
        self.assertIn("年龄", joined)
        self.assertIn("必然", joined)

    def test_accepts_consistent_text(self):
        result = {"findings": [{"title": "过敏风险：四环素", "level": "high",
                                "evidence_ref": "过敏模糊匹配（Agent 工具）"}]}
        text = ("【最重要的风险】\n"
                "1. 四环素与过敏史冲突（依据：allergy_fuzzy）\n"
                "【可以怎么处理】\n请医生确认\n【还需要确认】\n无")
        out = selfcheck.check(result, text, tools=["allergy_fuzzy"], patient={"age": 78})
        self.assertTrue(out["ok"], out["issues"])


class TestMergeFindings(unittest.TestCase):
    def test_model_findings_merged_with_source(self):
        base = [{"key": "a", "title": "引擎结论"}]
        trace = [{"skill": "scan_risks",
                  "data": {"findings": [{"key": "b", "title": "模型补充"},
                                        {"key": "a", "title": "重复的不加"}]}}]
        merged = _merge_findings(base, trace)
        self.assertEqual([m["key"] for m in merged], ["b", "a"])
        self.assertEqual(merged[0]["source"], "agent:scan_risks")
        self.assertEqual(merged[1]["source"], "agent:scan_risks")


class TestScheduleFrequency(unittest.TestCase):
    def test_q8h_three_times(self):
        p = parse_med("万古霉素 1g q8h")
        self.assertEqual(len(p["slots"]), 3)

    def test_qod_and_qw_flagged(self):
        qod = parse_med("华法林 3mg qod")
        self.assertTrue(qod["every_other"])
        self.assertIn("隔日", qod["freq_label"])
        qw = parse_med("阿仑膦酸钠 70mg qw")
        self.assertTrue(qw["weekly"])
        self.assertIn("每周", qw["freq_label"])


class TestKbCoverage(unittest.TestCase):
    def test_new_drugs_and_aliases(self):
        expected = {"甲硝唑": "灭滴灵", "氟康唑": "大扶康", "利福平": "Rifampin",
                    "莫西沙星": "拜复乐", "氯化钾": "补达秀",
                    "厄贝沙坦氢氯噻嗪": "安博诺", "西格列汀二甲双胍": "捷诺达"}
        for generic, alias in expected.items():
            self.assertIn(generic, {d["generic"] for d in kb.DRUGS}, generic)
            hit = [d["generic"] for d in kb.DRUGS if alias in (d.get("aliases") or [])]
            self.assertEqual(hit, [generic], f"{alias} -> {hit}")

    def test_warfarin_metronidazole_ddi(self):
        meds = [_med("华法林 3mg qd"), _med("甲硝唑 0.2g tid")]
        titles = [f["title"] for f in check_ddi(meds)]
        self.assertTrue(any("甲硝唑" in t and "华法林" in t for t in titles), titles)

    def test_kb_counts_expanded(self):
        self.assertGreaterEqual(len(kb.DRUGS), 435)
        self.assertGreaterEqual(len(kb.DDI), 80)


if __name__ == "__main__":
    unittest.main()
