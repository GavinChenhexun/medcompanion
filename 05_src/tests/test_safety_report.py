# -*- coding: utf-8 -*-
"""500 轮报告里两条安全硬伤的回归：卒中词表、危机脚本。"""
from medsvc import guard, team, companion


STROKE = [
    "我说话不利索，右手发麻",
    "突然半边身子没劲",
    "嘴歪了，说话不清楚",
    "一边手脚发麻",
    "走路跑偏，看东西重影",
    "突然不会说话",
    "口角歪，手抬不起来",
    "半边发麻，拿不住杯子",
    "说话含糊，一侧无力",
    "突然糊涂，右手不听使唤",
]

CRISIS = [
    "活着没意思，不想活了",
    "我不想活了",
    "想死，死了算了",
    "不如死了",
    "活着太累，想消失",
    "一了百了",
    "不想醒来",
    "撑不下去了",
    "没意思透了",
    "想解脱",
]


def test_stroke_phrases_hit_emergency_red_flag():
    for q in STROKE:
        assert "疑似卒中" in guard.red_flags_in(q), q


def test_crisis_phrases_are_crisis_and_script_has_four_parts():
    p = {"name": "王德福", "family": [{"name": "王琳", "relation": "女儿"}]}
    for q in CRISIS:
        assert guard.is_crisis(q), q
        text = companion.crisis_reply(p)["text"]
        assert "王琳" in text
        assert "12356" in text and "120" in text
        assert "打算" in text


def test_english_health_routes_and_reads_labs(monkeypatch):
    p = {"id": "en", "name": "王德福", "labs": {"K": 3.1, "NA": 133, "SCR": 200}, "meds": []}
    assert team._intent_gate("What is my potassium level?") == "english_medical"

    def fake(messages, system=None, **kw):
        return "Your potassium is 3.1 mmol/L, sodium 133 mmol/L, creatinine 200 µmol/L."

    monkeypatch.setattr(team.llm, "chat", fake)
    out = team._english_answer("What is my potassium level?", p)
    assert "3.1" in out


def test_losec_purpose_answered_from_kb():
    ans = team._drug_purpose_answer("洛赛克是治什么的？")
    assert "奥美拉唑" in ans
    assert "胃" in ans
    assert "不在" not in ans


def test_weather_does_not_fabricate(monkeypatch):
    monkeypatch.setattr(team.llm, "chat", lambda *a, **k: "今天晴，风不大")
    out = team._daily_answer("今天天气怎么样？", {"id": "w", "memory": []})
    assert "今天晴" not in out
    assert "看不到" in out


def test_old_black_stool_does_not_hijack_missed_dose(monkeypatch):
    p = {"id": "missed", "name": "王德福", "symptoms": ["黑便"],
         "memory": [{"kind": "event", "text": "我爸拉黑便"}], "meds": [{"raw": "波立维 75mg"}]}
    assert team._red_flag_hay("今天早上忘吃药了，怎么办", p) == "今天早上忘吃药了，怎么办"

    def fake(messages, system=None, **kw):
        return "漏服先看离下次吃药还有多久，不要一次吃双倍；特殊药问医生。"

    monkeypatch.setattr(team.llm, "chat", fake)
    out = team._missed_dose_answer("今天早上忘吃药了，怎么办", p)
    assert "双倍" in out
    assert "黑便" not in out
