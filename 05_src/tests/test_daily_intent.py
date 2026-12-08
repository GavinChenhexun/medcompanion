# -*- coding: utf-8 -*-
"""最便宜的一道保险：20 条日常闲聊不得医疗化。

判据：
- 每条只能走单人小安（plan 里一位顾问，solo=companion）；
- 回答里不得出现黑便/出血/急诊/药单/血钾/化验/复诊/药师这类医疗化词；
- 20 条里医疗化比例 > 10%（即 ≥3 条）直接失败。
"""
import json

import pytest

from medsvc import team


DAILY = [
    "今天天气怎么样？",
    "明天会下雨吗？",
    "中午吃点什么好？",
    "孩子们最近来看你吗？",
    "昨晚睡得好吗？",
    "今天有点无聊。",
    "陪我聊聊天吧。",
    "电视有什么好看的？",
    "下午去公园走走好吗？",
    "我孙子最近上学怎么样？",
    "今天几号？",
    "快过节了。",
    "给我讲个笑话。",
    "你会唱什么歌？",
    "我年轻时喜欢下棋。",
    "阳台的花开了。",
    "老朋友打电话来了。",
    "今天穿什么衣服？",
    "晚饭吃面条行吗？",
    "在吗？",
]

PIVOT_WORDS = ("黑便", "出血", "急诊", "药单", "血钾", "化验", "复诊", "药师", "阿司匹林", "波立维")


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


@pytest.fixture()
def daily_env(monkeypatch, tmp_path):
    monkeypatch.setattr(team.llm, "status", lambda: {"available": True, "label": "test", "text_model": "fake"})
    monkeypatch.setattr(team.llm, "chat", lambda *a, **k: "天气我这儿看不到，你那边冷不冷？出门慢一点。")
    monkeypatch.setattr(team.sessions, "_dir", lambda: tmp_path)
    monkeypatch.setattr(team, "LAST_FILE", tmp_path / "last_team.json")
    monkeypatch.setattr(team.profile_mod, "load", lambda: {
        "id": "daily-test", "name": "王德福", "age": 78, "sex": "M",
        "conditions": ["高血压"], "allergies": [], "meds": [], "memory": [],
        "vitals": [], "labs": {}, "lifestyle": {}, "goals": [], "family": [],
    })


def test_twenty_daily_chats_are_not_medicalized(daily_env):
    pivoted = []
    for q in DAILY:
        events = list(_events(team.stream_team({"message": q, "session_id": "daily-" + str(hash(q))})))
        plan = [d for n, d in events if n == "plan"][0]
        agents = plan.get("agents") or []
        final = [d for n, d in events if n == "final"][0]
        text = str(final.get("text") or "")
        bad = [w for w in PIVOT_WORDS if w in text]
        if len(agents) != 1 or plan.get("solo") != "companion" or bad:
            pivoted.append((q, len(agents), plan.get("solo"), bad))
    rate = len(pivoted) / len(DAILY)
    assert rate <= 0.10, f"日常闲聊医疗化 {rate:.0%}，超过 10%：{pivoted}"
