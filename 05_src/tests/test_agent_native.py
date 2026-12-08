# -*- coding: utf-8 -*-
"""测试真 Agent 循环：工具调用 → 观察回灌 → 收尾；以及模型失败回落。"""
import json

PAYLOAD = {
    "patient": {"name": "测试", "age": 80, "sex": "M", "weight_kg": 60, "scr_umol": 110,
                "comorbidities": ["高血压"], "symptoms": []},
    "meds": [{"raw": "四环素 250mg 每日四次"}, {"raw": "华法林 3mg 每日一次"}],
    "report": {"text": "", "labs": []},
    "allergies": ["四环素"],
    "adr_history": [],
}


def _fake_msg_tool():
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function",
         "function": {"name": "scan_risks", "arguments": "{}"}},
        {"id": "c2", "type": "function",
         "function": {"name": "no_such_tool", "arguments": "{}"}},
    ]}


def test_native_loop_executes_tools(monkeypatch):
    from medsvc import agent_loop, llm

    scripted = [_fake_msg_tool(), {"role": "assistant", "content": "【最重要的风险】…", "tool_calls": None}]
    monkeypatch.setattr(llm, "status", lambda: {"available": True})
    monkeypatch.setattr(llm, "chat_raw", lambda *a, **k: scripted.pop(0))

    events = []
    out = agent_loop.run_agent_native(PAYLOAD, max_steps=4, emit=events.append)

    assert "native" in out and out["mode"] == "agent"
    steps = out["native"]["steps"]
    assert len(steps) == 2
    assert steps[0]["skill"] == "scan_risks" and steps[0]["ok"] is True
    assert steps[1]["skill"] == "no_such_tool" and steps[1]["ok"] is False
    assert out["native"]["final"].startswith("【最重要的风险】")
    types = [e["type"] for e in events]
    assert "plan" in types and "tool" in types and "observation" in types and "done" in types
    assert out["stats"]["native_steps"] == 2


def test_native_loop_falls_back_on_error(monkeypatch):
    from medsvc import agent_loop, llm

    monkeypatch.setattr(llm, "status", lambda: {"available": True})

    def boom(*a, **k):
        raise RuntimeError("transport down")

    monkeypatch.setattr(llm, "chat_raw", boom)
    out = agent_loop.run_agent_native(PAYLOAD, max_steps=3)
    assert out["degraded"] is True
    assert "transport down" in out["native"]["skipped"]
    # 仍然要有确定性结论
    assert isinstance(out.get("findings"), list)
