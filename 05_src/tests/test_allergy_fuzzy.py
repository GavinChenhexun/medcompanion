# -*- coding: utf-8 -*-
"""模糊识别技能单元测试（离线可跑，不联网）：

    python -m pytest tests/test_allergy_fuzzy.py -q
    python -m unittest tests.test_allergy_fuzzy -v

覆盖：
  · allergy_fuzzy：繁体错字「四環四」→ 四环素；青霉素类过敏 → 阿莫西林命中 high；
    类别过敏同类药命中；复方药主成分命中；模型的 JSON 解析与 llm_calls 计数；
  · dialect_fuzzy：繁體「胰島素針」→ 胰岛素类候选；粤语叫法（阿士匹靈/撲熱息痛/盤尼西林）；
  · 无 Key（模型不可用）时两个技能都不抛异常、llm_calls=0，且绝不尝试联网。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ["ANXIN_LLM"] = "off"  # 单元测试不得联网
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from medsvc import llm, skills  # noqa: E402

skills.reload_custom()

_OFFLINE_STATUS = {
    "available": False, "provider": "deepseek", "label": "DeepSeek", "kind": "openai",
    "base_url": "https://api.deepseek.com", "vision_model": "deepseek-flash",
    "text_model": "deepseek-chat", "mode": "offline-fallback",
}
_ONLINE_STATUS = {**_OFFLINE_STATUS, "available": True, "mode": "deepseek"}

# 本地药库与内置类别表都识别不出的罕见过敏源（用于强制走模型分支）。
# KB 扩容把它们收进去以后，_rare_allergen() 会自动往后选，测试不会因扩容而失效。
_RARE_ALLERGENS = (
    "替考拉宁", "夫西地酸", "利奈唑胺", "多黏菌素B", "羟氯喹", "未知过敏原xyz",
)


def _call(name: str, args: dict) -> dict:
    out = skills.call(name, args)
    assert isinstance(out, dict), out
    return out


class _OfflineCase(unittest.TestCase):
    """默认把模型置为不可用；一旦真的尝试 llm.chat 就直接失败。"""

    def setUp(self) -> None:
        self._orig_status = llm.status
        self._orig_chat = llm.chat
        llm.status = lambda: dict(_OFFLINE_STATUS)

        def _forbidden(*args, **kwargs):
            raise AssertionError("离线模式下不应调用 llm.chat")

        llm.chat = _forbidden

    def tearDown(self) -> None:
        llm.status = self._orig_status
        llm.chat = self._orig_chat

    def _fake_llm(self, reply: str, captured: list | None = None) -> None:
        llm.status = lambda: dict(_ONLINE_STATUS)

        def _chat(messages, system=None, model=None, timeout=90, max_tokens=900):
            if captured is not None:
                captured.append({"messages": messages, "system": system})
            return reply

        llm.chat = _chat

    def _rare_allergen(self) -> str:
        """挑一个本地置信度 <0.75 的过敏源，保证这次真的会触发模型分支。

        本地够准就不该烧 API（这是设计约定），所以这里用技能自己的触发条件做前置判断；
        KB 一旦把候选名收进药库，会自动换下一个。
        """
        for name in _RARE_ALLERGENS:
            probe = _call("allergy_fuzzy", {"allergies": [name]})
            top = probe["suggestions"][0]["confidence"] if probe["suggestions"] else 0.0
            if top < 0.75:
                return name
        raise AssertionError(
            "本地已能识别全部候选罕见过敏源（KB 又扩容了），请更新 _RARE_ALLERGENS")


# ---------------------------------------------------------------- 过敏源模糊识别
class TestAllergyFuzzy(_OfflineCase):
    def test_traditional_typo_becomes_tetracycline(self):
        out = _call("allergy_fuzzy", {"allergies": ["四環四"]})
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm_calls"], 0)
        self.assertTrue(out["suggestions"])
        top = out["suggestions"][0]
        self.assertEqual(top["typed"], "四環四")
        self.assertEqual(top["standard"], "四环素")
        # 「四環四」可归一成药名「四环素」或类别「四环素类」，两者都算正确识别
        self.assertIn(top["kind"], ("class", "drug"))
        self.assertGreaterEqual(top["confidence"], 0.75)
        # reason 可能来自俗名表（"俗名（拼音一致）"），不强制包含标准名
        self.assertTrue(top["reason"])

    def test_penicillin_allergy_hits_amoxicillin(self):
        out = _call("allergy_fuzzy", {
            "allergies": ["青黴素类"],
            "meds": [{"raw": "阿莫西林 0.5g tid"}],
        })
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm_calls"], 0)
        self.assertTrue(out["hits"])
        hit = out["hits"][0]
        self.assertEqual(hit["allergy"], "青霉素")
        self.assertEqual(hit["drug"], "阿莫西林")
        self.assertEqual(hit["level"], "high")
        self.assertIn("青霉素", hit["message"])
        self.assertIn("高危", out["summary"])

    def test_class_allergy_hits_whole_class_and_flags_cross(self):
        out = _call("allergy_fuzzy", {
            "allergies": ["青霉素"],
            "meds": [{"generic": "阿莫西林"}, {"generic": "头孢呋辛"}],
        })
        by_drug = {h["drug"]: h for h in out["hits"]}
        self.assertEqual(by_drug["阿莫西林"]["level"], "high")
        # 青霉素 × 头孢只提示交叉过敏，记为 medium
        self.assertEqual(by_drug["头孢呋辛"]["level"], "medium")

    def test_compound_ingredient_hit(self):
        out = _call("allergy_fuzzy", {
            "allergies": ["对乙酰氨基酚"],
            "meds": [{"generic": "氨酚伪麻美芬片"}],
        })
        self.assertTrue(out["hits"])
        hit = out["hits"][0]
        self.assertEqual(hit["drug"], "氨酚伪麻美芬片")
        self.assertEqual(hit["ingredient"], "对乙酰氨基酚")
        self.assertEqual(hit["level"], "high")

    def test_aspirin_allergy_hits_other_nsaid(self):
        out = _call("allergy_fuzzy", {
            "allergies": ["阿士匹林过敏"],
            "meds": [{"generic": "布洛芬"}],
        })
        self.assertEqual(out["suggestions"][0]["standard"], "阿司匹林")
        self.assertTrue(any(h["drug"] == "布洛芬" and h["level"] == "high" for h in out["hits"]))

    def test_unknown_drug_not_in_kb_still_hits_by_class_suffix(self):
        out = _call("allergy_fuzzy", {
            "allergies": ["四环素类"],
            "meds": [{"raw": "米诺环素 100mg bid"}],
        })
        self.assertTrue(any(h["drug"] == "米诺环素" and h["level"] == "high" for h in out["hits"]))

    def test_model_json_is_parsed_and_counted(self):
        # 万古霉素这类药 KB 扩容后本地已能高置信命中，不再触发模型；
        # 这里换成本地识别不出的罕见过敏源，验证「真调模型 + JSON 解析 + llm_calls=1」。
        name = self._rare_allergen()
        calls: list = []
        self._fake_llm(
            '```json\n{"items":[{"typed":"%s","standard":"%s","kind":"drug",'
            '"group":"glycopeptide","members":["去甲万古霉素","替考拉宁"],'
            '"confidence":0.9,"reason":"罕见过敏源由模型标准化"}]}\n```' % (name, name),
            captured=calls,
        )
        out = _call("allergy_fuzzy", {"allergies": [name]})
        self.assertEqual(out["llm_calls"], 1)  # 真实计入 AI 调用次数
        self.assertEqual(len(calls), 1)
        self.assertIn(name, str(calls[0]["messages"]))
        top = out["suggestions"][0]
        self.assertEqual(top["standard"], name)
        self.assertEqual(top["kind"], "drug")
        self.assertGreaterEqual(top["confidence"], 0.85)
        self.assertIn("AI 调用 1 次", out["summary"])

    def test_bad_model_reply_falls_back_without_raising(self):
        name = self._rare_allergen()
        self._fake_llm("抱歉，我无法判断这些药名。")
        out = _call("allergy_fuzzy", {"allergies": [name]})
        self.assertIsInstance(out, dict)
        self.assertEqual(out["llm_calls"], 1)  # chat 成功过，但 JSON 解析失败 → 回退本地
        self.assertIsInstance(out["suggestions"], list)
        self.assertEqual(out["hits"], [])
        self.assertIn("AI 调用 1 次", out["summary"])

    def test_no_key_never_raises_and_no_calls(self):
        out = _call("allergy_fuzzy", {
            "allergies": ["四環四", "青霉素类", "某个听不清的药名xyz"],
            "meds": [{"generic": "阿莫西林"}],
        })
        self.assertIsInstance(out, dict)
        self.assertEqual(out["llm_calls"], 0)
        self.assertEqual(out["suggestions"][0]["standard"], "四环素")
        self.assertTrue(out["hits"])
        self.assertIn("模型不可用", out["summary"])

    def test_missing_or_empty_input_is_safe(self):
        for args in ({}, {"allergies": []}, {"allergies": None}, {"allergies": ""}):
            out = _call("allergy_fuzzy", args)
            self.assertIsInstance(out, dict)
            self.assertEqual(out["llm_calls"], 0)
            self.assertEqual(out["hits"], [])
            self.assertIn("summary", out)


# ---------------------------------------------------------------- 方言/繁体药名
class TestDialectFuzzy(_OfflineCase):
    def test_traditional_insulin_pen(self):
        out = _call("dialect_fuzzy", {"names": ["胰島素針"]})
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm_calls"], 0)
        item = out["items"][0]
        self.assertEqual(item["simplified"], "胰岛素针")
        self.assertTrue(item["candidates"])
        self.assertTrue(any("胰岛素" in c["generic"] for c in item["candidates"]))
        self.assertIsNotNone(item["standard"])

    def test_cantonese_names(self):
        out = _call("dialect_fuzzy", {"names": ["阿士匹靈", "撲熱息痛", "盤尼西林"]})
        items = {it["input"]: it for it in out["items"]}
        self.assertEqual(items["阿士匹靈"]["standard"], "阿司匹林")
        self.assertEqual(items["撲熱息痛"]["standard"], "对乙酰氨基酚")
        # 青霉素不在本地药库：只给候选、要求人工确认，不擅自定名
        penc = items["盤尼西林"]
        self.assertIsNone(penc["standard"])
        self.assertTrue(penc["needs_confirm"])
        self.assertIn("青霉素", [c["generic"] for c in penc["candidates"]])
        self.assertEqual(out["llm_calls"], 0)

    def test_model_supplements_candidates_and_counted(self):
        self._fake_llm(
            '{"items":[{"input":"胃爾康","simplified":"胃爾康",'
            '"candidates":[{"generic":"复方氢氧化铝","score":0.8},{"generic":"铝碳酸镁","score":0.7}],'
            '"reason":"港式胃药"}]}'
        )
        out = _call("dialect_fuzzy", {"names": ["胃爾康"]})
        self.assertEqual(out["llm_calls"], 1)
        cands = [c["generic"] for c in out["items"][0]["candidates"]]
        self.assertIn("铝碳酸镁", cands)
        self.assertTrue(out["items"][0]["needs_confirm"])

    def test_unknown_name_stays_none(self):
        out = _call("dialect_fuzzy", {"names": ["听不清的药水"]})
        item = out["items"][0]
        self.assertIsNone(item["standard"])
        self.assertTrue(item["needs_confirm"])
        self.assertEqual(out["llm_calls"], 0)

    def test_no_key_never_raises_and_no_calls(self):
        out = _call("dialect_fuzzy", {"names": ["胰島素針", "胃仙U", "咳速停"]})
        self.assertIsInstance(out, dict)
        self.assertEqual(out["llm_calls"], 0)
        self.assertIsInstance(out["items"], list)
        self.assertIn("模型不可用", out["summary"])

    def test_empty_input_is_safe(self):
        for args in ({}, {"names": []}, {"names": None}):
            out = _call("dialect_fuzzy", args)
            self.assertIsInstance(out, dict)
            self.assertEqual(out["items"], [])
            self.assertEqual(out["llm_calls"], 0)


class TestRegistration(unittest.TestCase):
    def test_both_skills_registered_with_schema(self):
        names = [n for n in skills.REGISTRY if "fuzzy" in n]
        self.assertIn("allergy_fuzzy", names)
        self.assertIn("dialect_fuzzy", names)
        # 合并后 allergy_fuzzy 是伞技能：text（过敏口述）与 allergies（已结构化）都可选
        params = skills.REGISTRY["allergy_fuzzy"]["parameters"]
        props = params.get("properties") or {}
        self.assertIn("allergies", props)
        self.assertIn("text", props)
        self.assertEqual(skills.REGISTRY["dialect_fuzzy"]["parameters"]["required"], ["names"])
        for name in ("allergy_fuzzy", "dialect_fuzzy"):
            self.assertTrue(skills.REGISTRY[name]["description"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
