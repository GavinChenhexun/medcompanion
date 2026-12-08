# -*- coding: utf-8 -*-
"""自检与会话单元测试。"""
import json

from medsvc import selfcheck, sessions


def test_selfcheck_flags_missing_evidence():
    result = {"findings": [{"title": "过敏风险：四环素", "level": "high", "evidence_ref": ""}]}
    text = "【最重要的风险】\n1. 这个药很危险\n【可以怎么处理】\n请医生确认\n【还需要确认】\n无"
    out = selfcheck.check(result, text)
    assert out["ok"] is False
    assert any("没有给出依据" in x for x in out["issues"])


def test_selfcheck_passes_good_text():
    result = {"findings": [{"title": "过敏风险：四环素", "level": "high",
                            "evidence_ref": "过敏模糊匹配（Agent 工具）"}]}
    text = ("【最重要的风险】\n"
            "1. 四环素与过敏史冲突（依据：allergy_fuzzy 工具）\n"
            "2. 华法林出血风险（依据：规则引擎 Beers）\n"
            "【可以怎么处理】\n请医生确认\ntool 依据已在括号中\n"
            "【还需要确认】\n近期 INR")
    out = selfcheck.check(result, text, tools=["allergy_fuzzy"])
    assert out["ok"] is True, out["issues"]


def test_sessions_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "_dir", lambda: tmp_path)
    sessions.append_turn("abc123", case_brief="80岁 高血压", final="结论：注意跌倒",
                         findings=[{"title": "跌倒风险", "level": "medium"}],
                         tools_used=["scan_risks"], verification={"ok": True})
    row = sessions.get("abc123")
    assert row["sid"] == "abc123" and len(row["turns"]) == 1
    brief = sessions.history_brief("abc123")
    assert "上次会话" in brief and "跌倒风险" in brief
    assert sessions.list_sessions()[0]["sid"] == "abc123"
    assert sessions.delete("abc123") is True
    assert sessions.get("abc123") == {}
