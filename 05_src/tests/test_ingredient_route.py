# -*- coding: utf-8 -*-
"""ingredient_agent / route_profile 两个自定义技能的验收测试。

    python -m pytest tests/test_ingredient_route.py -q

覆盖：
  1) 两个含对乙酰氨基酚的药 → 成分重复命中（level=high）
  2) 「胰島素」/「甘精胰島素」→ route=注射、has_injection=True（含 kb route 字段与繁体输入）
  3) 四环素过敏 + 多西环素 → allergy_hits 命中
  4) 无 Key / 模型调用失败 → 降级不抛异常，llm_calls=0
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from medsvc import llm, skills  # noqa: E402

skills.reload_custom()  # 扫描 medsvc/skills_custom/*.py，注册两个新技能


def call(name: str, args: dict) -> dict:
    """走注册表的完整链路（和规划器调用路径一致，含药名归一化预处理）。"""
    return skills.call(name, args)


def direct(name: str, args: dict) -> dict:
    """绕过 skills.call 的兜底 except，确认技能本身也不抛异常。"""
    return skills.REGISTRY[name]["fn"](args)


def test_skills_registered():
    for name in ("ingredient_agent", "route_profile"):
        assert name in skills.REGISTRY, f"{name} 未注册"
        assert skills.REGISTRY[name]["parameters"]["required"] == ["meds"]


# ---------------------------------------------------------------- 1 成分重复
def test_duplicate_acetaminophen():
    r = call("ingredient_agent", {"meds": ["泰诺林 500mg tid", "扑热息痛 500mg tid"]})
    assert r["ok"] is True and not r.get("error")
    comps = [d["component"] for d in r["duplicates"]]
    assert "对乙酰氨基酚" in comps, r["duplicates"]

    hit = next(d for d in r["duplicates"] if d["component"] == "对乙酰氨基酚")
    assert hit["level"] == "high"
    assert len(hit["drugs"]) >= 2
    assert hit["message"]

    # 两个药都归一到了同一主成分，item 结构符合契约
    items = r["items"]
    assert len(items) == 2
    assert all(it["generic"] == "对乙酰氨基酚" for it in items)
    assert all(it["ingredients"][0]["name"] == "对乙酰氨基酚" for it in items)
    assert all(it["source"] == "kb" for it in items)
    assert isinstance(r["llm_calls"], int) and "summary" in r and r["summary"]

    # 500mg × tid × 2 个药 ≈ 3 g/日，超过 2 g/日上限 → 应有一条高危总量警告
    total_warn = [w for w in r["warnings"]
                  if w["component"] == "对乙酰氨基酚" and w["level"] == "high"]
    assert total_warn, r["warnings"]
    assert "2 g" in total_warn[0]["message"] or "总量" in total_warn[0]["message"]


def test_duplicate_comes_from_compound_ingredients():
    """复方甲氧那明与氨茶碱在 kb 里各自有 ingredients，应拆到茶碱这一层再判重复。"""
    r = call("ingredient_agent", {"meds": ["复方甲氧那明 2粒 tid", "氨茶碱 0.1g tid"]})
    assert r["ok"] is True
    comps = [d["component"] for d in r["duplicates"]]
    # kb 里 氨茶碱 可能与茶碱/氨茶碱注射 并存，这里只要求归一到茶碱这一层
    assert {"茶碱", "氨茶碱"} & set(comps), r["duplicates"]


# ---------------------------------------------------------------- 2 给药途径
def test_route_insulin_is_injection():
    r = call("route_profile", {"meds": ["胰島素 10u 每晚", "甘精胰岛素"]})
    assert r["ok"] is True and not r.get("error")
    assert r["has_injection"] is True
    assert len(r["items"]) == 2
    for it in r["items"]:
        assert it["route"] == "注射", it
        assert "皮下" in it["route_note"] or "注射" in it["route_note"]


def test_route_from_kb_field_and_other_injections():
    """来得时靠 kb 增量库的 route 字段认出注射；肝素/唑来膦酸靠关键词规则。"""
    r = call("route_profile", {"meds": ["来得时 10u 每晚", "低分子肝素 4000iu 皮下注射",
                                        "唑来膦酸 4mg 静滴"]})
    assert r["ok"] is True
    assert r["has_injection"] is True
    routes = {it["raw"]: it["route"] for it in r["items"]}
    assert routes["来得时 10u 每晚"] == "注射"
    assert routes["低分子肝素 4000iu 皮下注射"] == "注射"
    assert routes["唑来膦酸 4mg 静滴"] == "注射"
    by_raw = {it["raw"]: it for it in r["items"]}
    assert by_raw["来得时 10u 每晚"]["via"] == "kb"
    assert "皮下" in by_raw["来得时 10u 每晚"]["route_note"]   # 文案来自 kb 增量库


def test_route_oral_and_non_injection():
    r = call("route_profile", {"meds": ["硝苯地平控释片 30mg qd", "沙丁胺醇气雾剂",
                                        "硝酸甘油片 舌下含服"]})
    assert r["ok"] is True
    routes = [it["route"] for it in r["items"]]
    assert routes == ["口服", "吸入", "舌下"], routes
    assert r["has_injection"] is False


# ---------------------------------------------------------------- 3 过敏命中
def test_tetracycline_allergy_hits_doxycycline():
    r = call("ingredient_agent",
             {"meds": ["多西环素 100mg bid"], "allergies": ["四环素"]})
    assert r["ok"] is True and not r.get("error")
    assert r["allergy_hits"], r
    hit = r["allergy_hits"][0]
    assert hit["allergy"] == "四环素"
    assert hit["level"] == "high"
    assert "环素" in hit["component"] or "环素" in hit["drug"]
    assert hit["message"]


def test_allergy_class_does_not_false_positive():
    """四环素过敏不应牵连对乙酰氨基酚。"""
    r = call("ingredient_agent",
             {"meds": ["泰诺林 500mg tid"], "allergies": ["四环素"]})
    assert r["ok"] is True
    assert r["allergy_hits"] == []


# ---------------------------------------------------------------- 4 降级
def test_no_key_degrades_without_raising(monkeypatch):
    monkeypatch.setattr(llm, "status", lambda: {"available": False, "mode": "offline-fallback"})

    def _boom(*a, **k):
        raise llm.LLMUnavailable("未配置密钥")

    monkeypatch.setattr(llm, "chat", _boom)

    r1 = direct("ingredient_agent", {"meds": [{"raw": "感冒灵胶囊 2粒 tid"},
                                              {"raw": "泰诺林 500mg tid"}],
                                     "allergies": ["四环素"]})
    assert r1["ok"] is True
    assert r1["llm_calls"] == 0
    for key in ("items", "duplicates", "allergy_hits", "warnings", "summary"):
        assert key in r1, key
    assert len(r1["items"]) == 2

    r2 = direct("route_profile", {"meds": [{"raw": "某某新药 1次/日"}, {"raw": "胰岛素 10u"}]})
    assert r2["ok"] is True
    assert r2["llm_calls"] == 0
    assert r2["items"][0]["route"] in ("口服", "注射", "吸入", "外用", "舌下", "滴眼", "其他")
    assert r2["has_injection"] is True  # 规则仍能认出胰岛素


def test_llm_failure_falls_back(monkeypatch):
    """模型可用但调用报错：必须回退静态库，llm_calls 不计数，不抛异常。"""
    monkeypatch.setattr(llm, "status", lambda: {"available": True, "mode": "test"})

    def _boom(*a, **k):
        raise llm.LLMError("模拟超时")

    monkeypatch.setattr(llm, "chat", _boom)

    r1 = direct("ingredient_agent", {"meds": [{"raw": "感冒灵胶囊 2粒 tid"}]})
    assert r1["ok"] is True and r1["llm_calls"] == 0
    assert len(r1["items"]) == 1

    r2 = direct("route_profile", {"meds": [{"raw": "某某不明药 每日 2 次"}]})
    assert r2["ok"] is True and r2["llm_calls"] == 0
    assert r2["items"][0]["route"] == "口服"


def test_empty_input_is_safe():
    for name, keys in (("ingredient_agent", ("items", "duplicates", "allergy_hits", "warnings")),
                       ("route_profile", ("items", "has_injection"))):
        r = direct(name, {"meds": []})
        assert r["ok"] is True
        assert r["llm_calls"] == 0
        for key in keys:
            assert key in r


# ---------------------------------------------------------------- 5 真实模型调用（有 Key 时才跑）
def test_llm_decomposition_source_when_available():
    """键里没收录的复方感冒药，应走模型拆解并标记 source=llm（模型不可达则跳过断言）。"""
    if not llm.status().get("available"):
        pytest.skip("未配置模型密钥，跳过真实调用用例")
    r = call("ingredient_agent", {"meds": [{"raw": "感冒灵胶囊 2粒 tid"}], "allergies": []})
    assert r["ok"] is True and not r.get("error")
    assert isinstance(r["llm_calls"], int)
    if r["llm_calls"] > 0:
        assert any(it["source"] == "llm" for it in r["items"])
        assert any(it["source"] == "llm" for it in r["items"]
                   if it["ingredients"] and it["ingredients"][0].get("effect") is not None)
