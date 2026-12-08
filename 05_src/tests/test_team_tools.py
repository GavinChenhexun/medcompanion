# -*- coding: utf-8 -*-
"""顾问团的工具循环：每个角色拿本科室的工具，模型真调一次、工具真执行。

这里全程 mock，不联网。要验的四件事：
1. 药师这条路上 chat_raw 第一次返回 tool_call，工具真的被执行，结论里留下工具名；
2. 角色之间的工具清单是有边界的，不是所有人拿同一套；
3. 模型一直要工具时，循环最多 MAX_TOOL_STEPS 步就收口；
4. chat_raw 挂掉时回落原来那次 llm.chat，并且把降级写进结果。
"""
from __future__ import annotations

import json

from medsvc import personas, team

DEMO = {
    "name": "测试老人", "age": 78, "sex": "M", "weight_kg": 58,
    "conditions": ["高血压", "2 型糖尿病"],
    "allergies": ["阿司匹林"],
    "meds": [
        {"raw": "拜阿司匹灵 100mg", "freq": "每日一次"},
        {"raw": "波立维 75mg", "freq": "每日一次"},
        {"raw": "格华止 500mg", "freq": "每日两次"},
    ],
    "labs": {"K": 3.1, "SCR": 200, "HB": 96},
    "labs_at": "2026-09-18",
    "lifestyle": {"salt": "口重，爱吃咸菜", "sleep": "夜里起夜 3 次"},
    "onboarded": True,
    "memory": [],
}

OPINION = {
    "stance": "caution",
    "headline": "两种抗栓药同时在，出血风险要先问医生",
    "points": ["按医生开的量吃，别自己加"],
    "actions": ["把药盒带给医生看"],
    "confidence": 0.72,
}


def _status_ok() -> dict:
    """真后端会报出 kind；只有 kind=openai 才走原生工具（见 llm.chat_raw 的说明）。"""
    return {"available": True, "kind": "openai", "provider": "deepseek",
            "label": "stub", "text_model": "stub", "mode": "openai"}


def _tool_call(name: str, args: dict, call_id: str = "c1") -> dict:
    return {"role": "assistant", "content": "先查这个药的档案",
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": name,
                                         "arguments": json.dumps(args, ensure_ascii=False)}}]}


def _opinion_msg() -> dict:
    return {"role": "assistant", "content": json.dumps(OPINION, ensure_ascii=False),
            "tool_calls": None}


def test_pharmacist_loop_executes_tool_and_keeps_its_conclusion(monkeypatch):
    from medsvc import llm

    monkeypatch.setattr(team.llm, "status", _status_ok)
    scripted = [_tool_call("lookup_drug", {"name": "格华止"}), _opinion_msg()]
    seen: list[dict] = []

    def fake_raw(messages, tools=None, system=None, **kw):
        seen.append({"tools": [t["function"]["name"] for t in (tools or [])],
                     "roles": [m.get("role") for m in messages]})
        return scripted.pop(0)

    monkeypatch.setattr(llm, "chat_raw", fake_raw)

    def no_chat(*a, **k):
        raise AssertionError("工具循环走通时不该回落 llm.chat")

    monkeypatch.setattr(llm, "chat", no_chat)

    findings = team.findings_of(DEMO)
    op = team.ask_agent(personas.get("pharmacist"), "格华止这个药要注意什么", DEMO, findings)

    # 模型确实拿到了本科室的工具清单；工具结果回灌之后它自己收了手，不多打一次
    assert seen and "lookup_drug" in seen[0]["tools"]
    assert len(seen) == 2
    assert "tool" in seen[-1]["roles"]

    # 工具真的执行了：结论里带着工具名与它查出来的事实
    assert op["tools_used"] == ["lookup_drug"]
    assert op["source"] == "model"
    assert any("lookup_drug" in p for p in op["points"]), op["points"]
    assert "tools_degraded" not in op


def test_loop_stops_at_max_tool_steps(monkeypatch):
    from medsvc import llm

    monkeypatch.setattr(team.llm, "status", _status_ok)
    # 模型一直要工具：两步用完就必须收口，不能无限调下去
    scripted = [_tool_call("lookup_drug", {"name": "格华止"}, "c1"),
                _tool_call("lookup_drug", {"name": "波立维"}, "c2"),
                _opinion_msg()]
    seen: list[dict] = []

    def fake_raw(messages, tools=None, system=None, **kw):
        seen.append({"tools": [t["function"]["name"] for t in (tools or [])]})
        return scripted.pop(0)

    monkeypatch.setattr(llm, "chat_raw", fake_raw)

    op = team.ask_agent(personas.get("pharmacist"), "这两种药能不能一起吃", DEMO,
                        team.findings_of(DEMO))
    assert len(seen) == team.MAX_TOOL_STEPS + 1
    assert seen[0]["tools"] and seen[-1]["tools"] == []
    assert op["tools_used"] == ["lookup_drug"]


def test_unknown_tool_does_not_break_the_loop(monkeypatch):
    from medsvc import llm

    monkeypatch.setattr(team.llm, "status", _status_ok)
    scripted = [_tool_call("no_such_tool", {}), _opinion_msg()]
    monkeypatch.setattr(llm, "chat_raw", lambda *a, **k: scripted.pop(0))

    op = team.ask_agent(personas.get("advisor"), "今天该注意什么", DEMO, team.findings_of(DEMO))
    assert op["tools_used"] == ["no_such_tool"]
    assert op["source"] == "model"
    # 工具失败只留一条失败观察，不该变成一条结论
    assert all("没有这个工具" not in p for p in op["points"])


def test_chat_raw_failure_falls_back_to_plain_chat(monkeypatch):
    from medsvc import llm

    monkeypatch.setattr(team.llm, "status", _status_ok)

    def boom(*a, **k):
        raise RuntimeError("transport down")

    monkeypatch.setattr(llm, "chat_raw", boom)
    monkeypatch.setattr(llm, "chat",
                        lambda *a, **k: json.dumps(OPINION, ensure_ascii=False))

    op = team.ask_agent(personas.get("pharmacist"), "这些药有冲突吗", DEMO, team.findings_of(DEMO))
    assert op["source"] == "model"
    assert op["tools_used"] == []
    assert "transport down" in op["tools_degraded"]
    assert op["headline"]


def test_role_without_tools_never_enters_the_loop(monkeypatch):
    from medsvc import llm

    monkeypatch.setattr(team.llm, "status", _status_ok)
    called: dict[str, int] = {}

    def fake_raw(*a, **k):
        raise AssertionError("陪伴员没有工具，不该进工具循环")

    def fake_chat(*a, **k):
        called["n"] = called.get("n", 0) + 1
        return json.dumps({**OPINION, "headline": "今天有人问一句就够了"}, ensure_ascii=False)

    monkeypatch.setattr(llm, "chat_raw", fake_raw)
    monkeypatch.setattr(llm, "chat", fake_chat)

    op = team.ask_agent(personas.get("companion"), "今天有点闷", DEMO, team.findings_of(DEMO))
    assert called.get("n") == 1
    assert op["tools_used"] == []
    assert op["source"] == "model"


def test_tool_sets_are_split_by_role():
    """药师有查药的，营养师没有肾功能的，陪伴员一个都不给。"""
    def names(aid: str) -> list[str]:
        return [t["function"]["name"] for t in team.tools_for(aid)]

    assert "lookup_drug" in names("pharmacist")
    assert "calc_renal" in names("chronic")
    assert "calc_renal" not in names("nutrition")
    assert "calc_scores" not in names("rehab")
    assert names("companion") == []
    # 专科顾问按药师那一套查
    assert names("spec_antithrombotic") == names("pharmacist")


def test_declared_tool_names_resolve_to_registered_ones():
    """声明里的名字要么本身注册着，要么有别名落地；落不了地的就不给，不拿去骗模型。"""
    catalog = team._tool_catalog()
    for aid, declared in team.PERSONA_TOOLS.items():
        got = [t["function"]["name"] for t in team.tools_for(aid)]
        assert all(n in catalog for n in got), (aid, got)
        assert len(got) == len(set(got)), (aid, got)
        if not declared:
            assert got == []
            continue
        resolvable = [n for n in declared
                      if n in catalog
                      or any(a in catalog for a in team._TOOL_ALIASES.get(n, ()))]
        assert bool(got) == bool(resolvable), (aid, got, resolvable)
