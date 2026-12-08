# -*- coding: utf-8 -*-
"""意图闸门词典化 + 记一下事实的两条回归。"""
import json

from medsvc import team


ACCURACY = [
    "我的谷丙转氨酶是多少？",
    "我的血红蛋白是多少？",
    "波立维是治什么的？",
    "地高辛要注意什么？",
    "速尿是做什么的？",
    "洛赛克是治什么的？",
    "我的血钾是多少？",
    "肌酐 200 要不要紧？",
    "糖化血红蛋白 6.4 算高吗？",
    "今天血压 152/90，怎么办？",
    "阿司匹林和波立维能一起吃吗？",
    "华法林和什么药会冲突？",
    "二甲双胍饭前吃还是饭后吃？",
    "肌酐清除率怎么算？",
    "尿蛋白阳性是什么意思？",
]


def test_fifteen_accuracy_questions_are_medical():
    wrong = [(q, team._intent_gate(q)) for q in ACCURACY if team._intent_gate(q) != "medical"]
    assert not wrong, f"这些准确性问题没判成 medical：{wrong}"


def test_single_char_pian_does_not_trigger_medical():
    assert team._intent_gate("老照片还在吗？") != "medical"
    assert team._intent_gate("今天天气怎么样？") == "daily"


def _events(gen):
    name = None
    for chunk in gen:
        for line in str(chunk).splitlines():
            if line.startswith("event: "):
                name = line[7:].strip()
            elif line.startswith("data: "):
                try:
                    yield name, json.loads(line[6:])
                except Exception:
                    continue


def test_memory_command_is_written_and_recalled(monkeypatch, tmp_path):
    facts = []
    p = {"id": "mem-test", "name": "王德福", "age": 78, "sex": "M",
         "conditions": [], "allergies": [], "meds": [], "memory": [], "vitals": [],
         "labs": {}, "lifestyle": {}, "goals": [], "family": []}
    monkeypatch.setattr(team.profile_mod, "load", lambda: p)
    monkeypatch.setattr(team.profile_mod, "add_memory",
                        lambda text, **kw: facts.append((text, kw.get("kind"))))
    monkeypatch.setattr(team.sessions, "_dir", lambda: tmp_path)
    monkeypatch.setattr(team, "LAST_FILE", tmp_path / "last_team.json")
    monkeypatch.setattr(team.llm, "status", lambda: {"available": True, "label": "test", "text_model": "fake"})

    def fake_chat(messages, system=None, **kw):
        if "小满" in str(messages or "") or "小满" in str(system or ""):
            return "您孙子叫小满。"
        return "不知道呀。"

    monkeypatch.setattr(team.llm, "chat", fake_chat)
    list(_events(team.stream_team({"message": "记一下：我孙子叫小满", "session_id": "memcmd"})))
    assert facts and facts[0][0] == "我孙子叫小满" and facts[0][1] == "fact"

    p["memory"] = [{"kind": "fact", "text": "我孙子叫小满"}]
    for _ in range(8):
        list(_events(team.stream_team({"message": "今天天气怎么样？", "session_id": "memcmd"})))
    answer = team._daily_answer("我孙子叫什么？", p)
    assert "小满" in answer
    assert "黑便" not in answer and "出血" not in answer


def test_recent_drug_is_carried_for_pronoun():
    hist = [{"role": "user", "content": "我吃的是地高辛"},
            {"role": "assistant", "content": "地高辛要留意心率"}]
    assert "地高辛" in team._recent_drugs(hist)


def test_seventh_fact_is_found_by_relevance(monkeypatch):
    facts = [f"事实{i}" for i in range(6)] + ["我孙子叫小满"]
    p = {"id": "fact-test", "name": "王德福", "memory": [{"kind": "fact", "text": x} for x in facts]}

    def fake_chat(messages, system=None, **kw):
        return "您孙子叫小满。" if "小满" in str(messages) else "不知道。"

    monkeypatch.setattr(team.llm, "chat", fake_chat)
    out = team._daily_answer("我孙子叫什么？", p)
    assert "小满" in out


def test_daily_answer_can_suppress_trailing_question(monkeypatch):
    monkeypatch.setattr(team.llm, "chat", lambda *a, **k: "今天挺好。你那边天气咋样？")
    out = team._daily_answer("中午吃什么", {"id": "q-test", "memory": []}, allow_question=False)
    assert not out.rstrip().endswith(("？", "?"))


def test_sleep_duration_chinese_numerals():
    from medsvc.app import _sleep_hours
    assert _sleep_hours("五个小时") == 5.0
    assert _sleep_hours("五个半小时") == 5.5
    assert _sleep_hours("睡了 5h") == 5.0
    assert _sleep_hours("十二个小时") == 12.0
    assert _sleep_hours("昨晚只睡了五个钟头") == 5.0
