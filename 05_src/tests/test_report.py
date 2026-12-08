# -*- coding: utf-8 -*-
"""报告生成 + 企业微信发送的离线测试。

三条原则：
1. 不碰真实档案（seed_demo 会写盘，先把 PROFILE_FILE 指到 tmp_path）；
2. 不发真网络（urlopen 一律 monkeypatch，没被替换的话直接 AssertionError）；
3. 报告目录也指到 tmp_path，测试不往 ~/.anxin 里堆垃圾。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from medsvc import profile, report, wecom  # noqa: E402

WH = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=test-key"
DAY = "2026-11-28"


class _Resp:
    """最小的 urlopen 上下文管理器，够 read() 用。"""

    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


@pytest.fixture()
def demo(tmp_path, monkeypatch):
    monkeypatch.setattr(profile, "PROFILE_FILE", tmp_path / "profile.json")
    return profile.seed_demo()


def _no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("这个用例不该真的发网络请求")
    monkeypatch.setattr(wecom.urllib.request, "urlopen", boom)


# ---------------------------------------------------------------- build_html
def test_build_html_covers_every_section(demo):
    html = report.build_html(demo, {"date": DAY})
    assert "王德福" in html and "78 岁" in html
    for title in ("今天要吃的药", "顾问团今天说了什么", "需要留意的指标",
                  "今天可以做的三件事", "给家人的一句话"):
        assert title in html, title
    assert "不构成诊断或处方" in html
    assert DAY in html
    assert "@page" in html and "A4" in html          # A4 打印样式在位
    assert "<meta charset=\"utf-8\">" in html


def test_med_table_splits_into_four_columns(demo):
    html = report.build_html(demo, {"date": DAY})
    assert "格华止 500mg" in html                     # 频次和药名分字段存，也要拼得回来
    for col in ("早", "中", "晚", "睡前"):
        assert f'<th class="c">{col}</th>' in html
    assert html.count("✓") >= 6                       # seed 里 6 种药，勾应落在对应时段


def test_custom_extras_take_precedence(demo):
    html = report.build_html(demo, {
        "date": DAY,
        "consensus": ["少喝浓茶", "别一个人爬楼"],
        "actions": ["量两次血压"],
        "note": "下午要去做血常规",
    })
    for word in ("少喝浓茶", "别一个人爬楼", "量两次血压", "下午要去做血常规"):
        assert word in html


def test_unfilled_slots_use_dash_not_dot(demo):
    html = report.build_html(demo, {"date": DAY})
    assert '<td class="tick off">–</td>' in html      # 圆点会被误读成「已服」
    assert ">·<" not in html


def test_insights_are_not_rendered_beside_consensus(demo):
    """consensus 和 insights 都是顾问团的输出，同时渲染就是同一段话说两遍。"""
    html = report.build_html(demo, {
        "date": DAY,
        "consensus": ["少喝浓茶"],
        "insights": [{"title": "只在洞察里出现的标题", "text": "只在洞察里出现的正文"}],
    })
    assert "少喝浓茶" in html
    assert "只在洞察里出现的标题" not in html


def test_insights_become_bullets_without_consensus(demo):
    html = report.build_html(demo, {
        "date": DAY,
        "insights": [{"title": "洞察标题甲", "text": "补一句"}],
    })
    assert "<li>洞察标题甲 补一句</li>" in html


def test_advice_and_actions_are_generated_from_profile(demo):
    html = report.build_html(demo, {"date": DAY})
    assert "过敏" in html                              # 过敏史自动进基础建议
    assert "半勺盐" in html                            # 口重 → 少放盐
    assert "mg" in html                                # 药名里的剂量照抄，没有另编


def test_consensus_lines_are_clipped_to_40(demo):
    html = report.build_html(demo, {"consensus": ["很长的一句话" * 12], "date": DAY})
    assert "…" in html


def test_no_labs_prints_reassurance_for_family():
    html = report.build_html({"name": "张三", "age": 70, "labs": {}}, {"date": DAY})
    assert "本次体检没有明显异常" in html


def test_user_input_is_escaped():
    p = {"name": "<script>x</script>", "age": 70, "sex": "M",
         "conditions": ["<b>高血压</b>"], "allergies": ["<i>青霉素</i>"],
         "meds": [{"raw": "<img src=x> 5mg", "freq": "每日一次"}],
         "labs": {}, "lifestyle": {}, "goals": [], "family": [], "memory": []}
    html = report.build_html(p, {"date": DAY, "consensus": ["<script>y</script>"],
                                 "note": "<hr>", "actions": ["<br>"]})
    assert "<script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html
    assert "<img" not in html and "<b>高血压" not in html and "<hr>" not in html


# ---------------------------------------------------------------- PDF
def test_render_pdf_produces_valid_pdf(demo, tmp_path):
    if not report._find_browser():
        pytest.skip("本机没有 Edge/Chrome，跳过真实渲染")
    html = report.build_html(demo, {"date": DAY})
    out = tmp_path / "report.pdf"
    ok, detail = report.render_pdf(html, out)
    assert ok, detail
    assert out.read_bytes()[:4] == b"%PDF"
    assert out.stat().st_size > 8192                   # 一页 A4 带表格，太小说明渲染成空页了


def test_render_pdf_reports_missing_browser(monkeypatch, tmp_path):
    monkeypatch.setattr(report, "_find_browser", lambda: "")
    ok, detail = report.render_pdf("<html></html>", tmp_path / "x.pdf")
    assert not ok and "Edge" in detail


def test_render_pdf_checks_magic_bytes(monkeypatch, tmp_path):
    """退出码 0 不等于成功：浏览器偶尔吐出半截文件，必须验 %PDF 头。"""
    class _Proc:
        returncode = 0
        stdout = ""
        stderr = "some noise"

    def fake_run(cmd, **kw):
        for c in cmd:
            if c.startswith("--print-to-pdf="):
                Path(c.split("=", 1)[1]).write_bytes(b"<html>not a pdf</html>")
        return _Proc()

    monkeypatch.setattr(report.subprocess, "run", fake_run)
    out = tmp_path / "junk.pdf"
    ok, detail = report.render_pdf("<html></html>", out)
    assert not ok and "%PDF" in detail


def test_daily_writes_pdf_and_html(demo, tmp_path, monkeypatch):
    monkeypatch.setattr(report, "REPORT_DIR", tmp_path / "reports")
    if not report._find_browser():
        pytest.skip("本机没有 Edge/Chrome，跳过真实渲染")
    res = report.daily(demo, {"date": DAY})
    assert res["ok"], res["detail"]
    assert res["name"] == f"药相安-每日报告-{DAY}.pdf"
    assert Path(res["path"]).is_file()
    assert Path(res["html_path"]).is_file()            # 留一份 html 便于排查
    assert res["url"].startswith("/api/report/file/")
    last = report.latest()
    assert last and last["path"] == res["path"]
    assert last["url"] == res["url"]


def test_latest_returns_none_when_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "REPORT_DIR", tmp_path / "nothing")
    assert report.latest() is None


# ---------------------------------------------------------------- wecom
def test_extract_key():
    assert wecom.extract_key(WH) == "test-key"
    assert wecom.extract_key(
        "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc-123&x=1") == "abc-123"
    assert wecom.extract_key("https://example.com/cgi-bin/webhook/send?key=abc") == ""
    assert wecom.extract_key("https://qyapi.weixin.qq.com.evil.com/x?key=abc") == ""
    assert wecom.extract_key("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=") == ""
    assert wecom.extract_key("") == ""


def test_upload_rejects_long_filename(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    # 长度这一关在碰磁盘之前就拦，所以不需要真把这个文件建出来
    ok, media_id, detail = wecom.upload_media(WH, str(tmp_path / ("药" * 200 + ".pdf")))
    assert not ok and media_id == "" and "文件名太长" in detail


def test_upload_rejects_file_over_20mb(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    big = tmp_path / "big.pdf"
    with big.open("wb") as fh:            # 稀疏文件，不真占 20MB
        fh.seek(wecom.MAX_BYTES + 1024)
        fh.write(b"0")
    assert big.stat().st_size > wecom.MAX_BYTES
    ok, media_id, detail = wecom.upload_media(WH, str(big))
    assert not ok and media_id == ""
    assert "20 MB" in detail and "没有上传" in detail


def test_upload_missing_file(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    ok, media_id, detail = wecom.upload_media(WH, str(tmp_path / "nope.pdf"))
    assert not ok and "文件不存在" in detail


def test_upload_media_builds_multipart(tmp_path, monkeypatch):
    pdf = tmp_path / "报告.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake body")
    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["url"] = req.full_url
        seen["ctype"] = req.headers.get("Content-type") or req.headers.get("Content-Type") or ""
        seen["body"] = req.data
        return _Resp(b'{"errcode":0,"errmsg":"ok","media_id":"MID-1"}')

    monkeypatch.setattr(wecom.urllib.request, "urlopen", fake_urlopen)
    ok, media_id, detail = wecom.upload_media(WH, str(pdf))
    assert ok and media_id == "MID-1"
    assert "/cgi-bin/webhook/upload_media" in seen["url"]
    assert "type=file" in seen["url"] and "key=test-key" in seen["url"]
    assert seen["ctype"].startswith("multipart/form-data; boundary=")
    assert b'name="media"' in seen["body"]
    assert b"filename=\"" in seen["body"]
    assert b"Content-Type: application/pdf" in seen["body"]
    assert seen["body"].endswith(b"--\r\n")


def test_send_file_surfaces_errcode(tmp_path, monkeypatch):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")

    def fake_urlopen(req, timeout=0):
        if "upload_media" in req.full_url:
            return _Resp(b'{"errcode":0,"media_id":"MID"}')
        return _Resp('{"errcode":93000,"errmsg":"invalid media_id"}'.encode())

    monkeypatch.setattr(wecom.urllib.request, "urlopen", fake_urlopen)
    ok, detail = wecom.send_file(WH, str(pdf))
    assert not ok
    assert "invalid media_id" in detail and "93000" in detail


def test_send_text_truncates_at_1800(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp(b'{"errcode":0,"errmsg":"ok"}')

    monkeypatch.setattr(wecom.urllib.request, "urlopen", fake_urlopen)
    ok, detail = wecom.send_text(WH, "长" * 2000)
    assert ok and "截断" in detail
    assert seen["body"]["msgtype"] == "text"
    assert len(seen["body"]["text"]["content"]) == 1800


def test_send_report_rejects_bad_webhook(tmp_path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")
    ok, detail = wecom.send_report("https://example.com/hook?key=x", str(pdf), "今天的报告")
    assert not ok
    assert "webhook" in detail


def test_send_report_degrades_to_text_with_local_path(tmp_path, monkeypatch):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")
    sent = []

    def fake_urlopen(req, timeout=0):
        if "upload_media" in req.full_url:      # 上传这一步故意失败
            return _Resp(b'{"errcode":40058,"errmsg":"file too large"}')
        sent.append(json.loads(req.data.decode("utf-8")))
        return _Resp(b'{"errcode":0,"errmsg":"ok"}')

    monkeypatch.setattr(wecom.urllib.request, "urlopen", fake_urlopen)
    ok, detail = wecom.send_report(WH, str(pdf), "今天的报告")
    assert not ok                                   # PDF 没送到，ok 就不能是 True
    assert "已降级为文本" in detail
    texts = [m["text"]["content"] for m in sent if m.get("msgtype") == "text"]
    assert len(texts) == 2                          # 说明一句 + 降级一句
    assert str(pdf.resolve()) in texts[-1]          # 降级文本里必须带本机完整路径


def test_send_report_notifies_success(tmp_path, monkeypatch):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")

    def fake_urlopen(req, timeout=0):
        if "upload_media" in req.full_url:
            return _Resp(b'{"errcode":0,"media_id":"MID"}')
        return _Resp(b'{"errcode":0,"errmsg":"ok"}')

    monkeypatch.setattr(wecom.urllib.request, "urlopen", fake_urlopen)
    ok, detail = wecom.send_report(WH, str(pdf), "今天的报告")
    assert ok and "成功" in detail


def test_network_errors_never_raise(tmp_path, monkeypatch):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")

    def boom(req, timeout=0):
        raise TimeoutError("timed out")

    monkeypatch.setattr(wecom.urllib.request, "urlopen", boom)
    ok, media_id, detail = wecom.upload_media(WH, str(pdf))
    assert not ok and media_id == "" and "超时" in detail
    ok2, d2 = wecom.send_text(WH, "x")
    assert not ok2 and "超时" in d2
    ok3, d3 = wecom.send_file(WH, str(pdf))
    assert not ok3
    ok4, d4 = wecom.send_report(WH, str(pdf), "今天的报告")
    assert not ok4 and "已降级为文本" in d4
