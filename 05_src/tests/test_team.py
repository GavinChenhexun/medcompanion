# -*- coding: utf-8 -*-
"""顾问团的回归测试：选人、投票、兜底、记忆。

这些测试刻意不联网：模型是否可用都不影响断言，测的是「不靠模型也成立」的部分。
"""
from __future__ import annotations

import json

import pytest

from medsvc import personas, profile, team

DEMO = {
    "name": "测试老人", "age": 78, "sex": "M", "weight_kg": 58,
    "conditions": ["高血压", "2 型糖尿病"],
    "allergies": ["阿司匹林"],
    "meds": [
        {"raw": "拜阿司匹灵 100mg", "freq": "每日一次"},
        {"raw": "波立维 75mg", "freq": "每日一次"},
        {"raw": "格华止 500mg", "freq": "每日两次"},
        {"raw": "艾司唑仑 1mg", "freq": "睡前"},
    ],
    "labs": {"K": 3.1, "SCR": 200, "HB": 96},
    "labs_at": "2026-09-18",
    "lifestyle": {"salt": "口重，爱吃咸菜", "sleep": "夜里起夜 3 次", "exercise": "几乎不出门"},
    "family": [{"name": "王琳", "relation": "女儿"}],
    "onboarded": True,
    "memory": [],
}


@pytest.fixture()
def prof(tmp_path, monkeypatch):
    """把档案写到临时目录，别碰本机真实数据。"""
    f = tmp_path / "profile.json"
    monkeypatch.setattr(profile, "PROFILE_FILE", f)
    profile.reset()
    row = profile.save(dict(DEMO))
    return row


def test_profile_memory_roundtrip(prof):
    profile.add_memory("夜里起夜三次", kind="event")
    profile.add_memory("爱吃咸菜", kind="event")
    assert len(profile.list_memory()) == 2
    hits = profile.recall("起夜")
    assert hits and "起夜" in hits[0]["text"]
    assert profile.forget(hits[0]["id"]) is True
    assert len(profile.list_memory()) == 1


def test_memory_dedupes_same_text(prof):
    a = profile.add_memory("同一句话", kind="event")
    b = profile.add_memory("同一句话", kind="event")
    assert a["id"] == b["id"]
    assert len(profile.list_memory()) == 1


def test_plan_team_puts_pharmacist_in_when_high_risk(prof):
    agents = team.plan_team("这些药能不能一起吃", prof)
    ids = [a["id"] for a in agents]
    # 专业问题只请对应的人，主持不一定要出场
    assert "pharmacist" in ids
    assert len(agents) <= team.MAX_AGENTS
    assert all(a.get("why") for a in agents)


def test_route_sends_drug_question_to_pharmacist_alone(prof):
    assert team.route("这些药能不能一起吃", prof)["solo"] == "pharmacist"
    assert team.route("吃什么能补钾", prof)["solo"] == "nutrition"


def test_route_keeps_team_for_mixed_question(prof):
    assert team.route("最近头晕，晚上起夜三四次", prof)["solo"] is None


def test_general_question_still_has_advisor(prof):
    agents = team.plan_team("我今天该注意点什么", prof)
    assert "advisor" in [a["id"] for a in agents]


def test_plan_team_builds_specialists_from_scan_only(prof):
    scan = {"meds": [{"raw": "拜阿司匹灵 100mg 每日一次"},
                     {"raw": "艾司唑仑 1mg 睡前"}]}
    agents = team.plan_team("这是我刚拍的处方", prof, scan=scan)
    ids = [a["id"] for a in agents]
    assert any(i.startswith("spec_") for i in ids), ids
    titles = " ".join(a["title"] for a in agents)
    assert "抗栓" in titles or "助眠" in titles


def test_vote_marks_high_risk_when_all_alert():
    ops = [{"stance": "alert", "confidence": 0.8, "name": "a"},
           {"stance": "alert", "confidence": 0.7, "name": "b"}]
    v = team.vote(ops)
    assert v["risk"] == "high"
    assert v["consensus"] == "一致"
    assert v["total"] == 2


def test_vote_keeps_dissent_visible():
    ops = [{"stance": "alert", "confidence": 0.8, "name": "a", "short": "药师"},
           {"stance": "agree", "confidence": 0.8, "name": "b", "short": "营养"}]
    v = team.vote(ops)
    assert v["consensus"] == "有分歧"
    assert v["dissent"]


def test_fallback_opinion_when_model_unavailable(prof, monkeypatch):
    monkeypatch.setattr(team.llm, "status", lambda: {"available": False})
    agent = personas.get("pharmacist")
    op = team.ask_agent(agent, "这些药有冲突吗", prof, team.findings_of(prof))
    assert op["source"] == "rules"
    assert op["headline"]
    assert op["stance"] in ("agree", "caution", "alert")


def test_today_lists_doses_with_freq(prof):
    t = team.today(prof)
    assert t["n_meds"] == 4
    assert t["n_doses"] >= 2
    filled = [s for s in t["slots"] if s["n"]]
    assert filled, t["slots"]


def test_sanitize_removes_absent_agent():
    ops = [{"short": "药师", "title": "药师 · 用药安全", "stance": "alert"}]
    out = team._sanitize("药师和营养师看法不完全一样，今天要当紧。", ops)
    assert "营养师" not in out
    assert "要当紧" not in out


def test_personas_roster_is_complete():
    ids = [a["id"] for a in personas.roster()]
    for need in ("advisor", "pharmacist", "nutrition", "rehab", "chronic", "companion"):
        assert need in ids
    # 每个成员必须有边界说明与输出契约，否则会互相抢话
    for a in personas.AGENTS:
        assert "stance" in a["prompt"] and "只" in a["prompt"]
