# -*- coding: utf-8 -*-
"""情感陪伴与心情记录的回归测试（不联网）。"""
from __future__ import annotations

import pytest

from medsvc import companion, profile


@pytest.fixture()
def prof(tmp_path, monkeypatch):
    f = tmp_path / "profile.json"
    monkeypatch.setattr(profile, "PROFILE_FILE", f)
    profile.reset()
    return profile.save({"name": "测试老人", "age": 78, "onboarded": True,
                         "conditions": ["高血压"],
                         "family": [{"name": "小琳", "relation": "女儿"}]})


def test_greeting_has_question_and_tips(prof):
    g = companion.greeting(prof)
    assert g["hello"]
    assert "？" in g["question"]
    assert len(g["tips"]) >= 3


def test_crisis_words_short_circuit_model(prof, monkeypatch):
    called = {"n": 0}
    monkeypatch.setattr(companion.llm, "status", lambda: {"available": True})
    monkeypatch.setattr(companion.llm, "chat", lambda *a, **k: called.__setitem__("n", 1) or "好的")
    out = companion.reply("我这病拖累孩子，活着没意思", prof)
    assert out["alert"] is True
    assert "担心" in out["text"]
    assert called["n"] == 0, "危机句不该再交给模型自由发挥"


def test_reply_falls_back_when_model_missing(prof, monkeypatch):
    monkeypatch.setattr(companion.llm, "status", lambda: {"available": False})
    out = companion.reply("一个人在家，有点闷", prof)
    assert out["source"] == "rules"
    assert out["text"]


def test_mood_roundtrip_and_summary(prof):
    profile.add_mood(2, "白天没人说话")
    profile.add_mood(4, "女儿打电话来")
    s = companion.summary(profile.load())
    assert s["n"] == 2
    assert s["avg"] == 3.0
    assert [r["score"] for r in s["rows"]] == [2, 4]


def test_mood_rejects_out_of_range(prof):
    assert profile.add_mood(9) == {}
    assert profile.add_mood(0) == {}


def test_same_mood_same_day_not_duplicated(prof):
    a = profile.add_mood(4, "")
    b = profile.add_mood(4, "")
    assert a["at"] == b["at"]
    assert len(profile.mood_rows(profile.load())) == 1


def test_deskpet_defaults_and_crisis_words():
    from medsvc import deskpet
    assert deskpet.TIPS and isinstance(deskpet.TIPS, list)
    assert companion.is_crisis("活着没意思") is True
    assert companion.is_crisis("今天吃了面条") is False
