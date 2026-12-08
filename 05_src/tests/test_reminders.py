# -*- coding: utf-8 -*-
"""提醒模块测试：配置、消息、webhook 调用、API。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from medsvc import reminders  # noqa: E402


@pytest.fixture()
def tmp_cfg(tmp_path, monkeypatch):
    p = tmp_path / "reminders.json"
    monkeypatch.setattr(reminders, "CONFIG_FILE", p)
    reminders._state["pending"].clear()
    reminders._state["last"] = ""
    return p


def test_build_message_contains_meds_and_patient():
    text = reminders.build_message(
        {"time": "08:00", "label": "早餐后", "meds": ["络活喜 5mg", "拜阿司匹灵 100mg"]},
        patient="王德福")
    assert "王德福" in text and "08:00" in text
    assert "络活喜 5mg" in text and "拜阿司匹灵 100mg" in text
    assert "药相安" in text


def test_save_and_load(tmp_cfg):
    cfg = reminders.save_config({
        "enabled": True, "webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x",
        "open_wechat": True, "patient": "王德福",
        "reminders": [{"time": "08:00", "label": "早餐后", "meds": ["A"], "enabled": True}],
    })
    assert cfg["enabled"] and cfg["reminders"][0]["time"] == "08:00"
    loaded = reminders.load_config()
    assert loaded["patient"] == "王德福"
    assert loaded["reminders"][0]["meds"] == ["A"]
    st = reminders.status()
    assert st["enabled"] and st["webhook_set"] and st["n_reminders"] == 1


def test_save_drops_invalid_times(tmp_cfg):
    cfg = reminders.save_config({"enabled": True, "reminders": [
        {"time": "8:00", "label": "坏", "meds": []},
        {"time": "20:30", "label": "好", "meds": []},
    ]})
    assert [r["time"] for r in cfg["reminders"]] == ["20:30"]


def test_send_webhook_payload(monkeypatch, tmp_cfg):
    captured = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"errcode":0,"errmsg":"ok"}'

    def fake_urlopen(req, timeout=0):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return Resp()

    monkeypatch.setattr(reminders.urllib.request, "urlopen", fake_urlopen)
    ok, detail = reminders.send_webhook(
        "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc", "测试消息")
    assert ok and "已发送" in detail
    assert captured["body"]["msgtype"] == "text"
    assert captured["body"]["text"]["content"] == "测试消息"


def test_send_webhook_rejects_bad_url(tmp_cfg):
    ok, detail = reminders.send_webhook("https://example.com/hook", "x")
    assert not ok and "格式" in detail


def test_send_now_adds_pending_event(tmp_cfg, monkeypatch):
    monkeypatch.setattr(reminders, "send_webhook", lambda *a, **k: (False, "未配置"))
    ok, detail = reminders.send_now({"time": "08:00", "label": "早餐后", "meds": ["A"]})
    assert not ok
    evs = reminders.pending()
    assert evs and evs[-1]["label"] == "早餐后"
    assert reminders.ack([evs[-1]["id"]]) == 1
    assert not reminders.pending()
