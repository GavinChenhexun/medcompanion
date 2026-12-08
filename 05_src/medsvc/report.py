# -*- coding: utf-8 -*-
"""每日健康报告：把档案里的事排成一页 A4，给子女看。

为什么不是病历：子女要的是「今天盯什么、做哪三件事」，不是诊断依据。
所以版面压成七块——页头、今天的药、顾问团的话、要留意的指标、三件事、给家人的一句话、免责声明。
所有判断都从档案里现算（检验项走 profile.lab_flags，药走 schedule.parse_med），
没数据就写「没有」，不编结论，更不编剂量。

为什么用浏览器打印而不是 PDF 库：交付包里不能带第三方依赖，Windows 上 Edge 一定有，
`--headless=new --print-to-pdf` 出来的分页、字体、中文折行都比手搓 reportlab 稳。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from html import escape as _esc
from pathlib import Path
from urllib.parse import quote

from .profile import lab_flags
from .profile import load as load_profile
from .schedule import SLOT_KEYS, parse_med

REPORT_DIR = Path.home() / ".anxin" / "reports"
NAME_PREFIX = "药相安-每日报告-"
DISCLAIMER = ("本报告由 AI 健康顾问团根据家庭自填资料生成，只用于日常照护参考，"
              "不构成诊断或处方；用药调整请遵医嘱。")

# 早/中/晚/睡前四列：把 schedule 的七个时段折成四个，家人只认「哪顿」
TICK_COLUMNS = [
    ("早", ("before_break", "breakfast")),
    ("中", ("before_lunch", "lunch")),
    ("晚", ("before_dinner", "dinner")),
    ("睡前", ("bed",)),
]

CSS = """
@page { size: A4; margin: 16mm; }
html, body { margin: 0; padding: 0; }
body {
  font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  font-size: 10.5pt; line-height: 1.7; color: #1F2933; background: #FFFFFF;
  font-variant-numeric: tabular-nums;
  -webkit-print-color-adjust: exact; print-color-adjust: exact;
}
/* 页头：顶部一条通栏青色细带，替掉原来那条压在标题下的粗横线 */
.band { height: 6px; background: #0F766E; margin-bottom: 3.4mm; }
.head { padding-bottom: 2.2mm; border-bottom: .8pt solid #DFE6E3; }
.hrow { display: flex; align-items: baseline; justify-content: space-between; }
h1 { font-size: 15pt; line-height: 1.35; color: #0F766E; margin: 0; font-weight: 700; }
.day { font-size: 9.5pt; color: #4B5A56; white-space: nowrap; padding-left: 6mm; }
.who { margin-top: 1.4mm; }
.who .pname { font-size: 12pt; font-weight: 700; color: #1F2933; }
.who .meta { font-size: 9.5pt; color: #6B7A76; }
/* 小节标题：12.5pt 加粗 + 左侧 3px 竖条，靠留白分隔，不用下边框 */
h2 {
  font-size: 12.5pt; font-weight: 700; color: #0F766E; line-height: 1.35;
  margin: 2.5mm 0 6px; padding-left: 2.8mm;
  border-left: 3px solid #0F766E; break-after: avoid;
}
.block { break-inside: avoid; }
/* 用药表：去掉竖线和外框，只留每行底部一条 1px 浅灰线 */
table.meds {
  width: 100%; border-collapse: collapse; border: 0;
  font-size: 10pt; font-variant-numeric: tabular-nums;
}
table.meds th {
  background: #F5F8F7; color: #3E4C48; text-align: left; font-weight: 700;
  padding: 1.25mm 2mm; border: 0; border-bottom: 1px solid #E2E8E5;
  line-height: 1.45;
}
table.meds th.c { text-align: center; width: 12mm; }
/* 表格和逐行清单用 1.45 的行距：正文仍是 1.7，但表格行与行之间靠细线分隔，
   再按 1.7 排会多占近一厘米，一天的药就顶掉半页 */
table.meds td {
  padding: .95mm 2mm; border: 0; border-bottom: 1px solid #EDF1EF;
  vertical-align: top; line-height: 1.45;
}
td.med { font-weight: 700; }
td.tick { text-align: center; width: 12mm; }
/* 没药的时段用极浅短横：圆点在黑白打印里像「已服」，短横不会被误读 */
td.on { font-weight: 700; font-size: 10.5pt; }
td.off { color: #C9D4D0; }
td.unknown { color: #4B5A56; font-size: 9.5pt; }
ul.dots { margin: 0; padding-left: 5mm; }
ul.dots li { margin: .4mm 0; line-height: 1.55; }
/* 三件事：1/2/3 用圆圈序号，不用裸数字加句点 */
ol.acts { list-style: none; margin: 0; padding: 0; counter-reset: act; }
ol.acts li {
  counter-increment: act; position: relative; padding-left: 7.6mm; margin: 1.2mm 0;
  line-height: 1.55;
}
ol.acts li::before {
  content: counter(act);
  position: absolute; left: 0; top: .45mm;
  width: 4.8mm; height: 4.8mm; line-height: 4.5mm; text-align: center;
  border: .9pt solid #0F766E; border-radius: 50%;
  color: #0F766E; font-size: 8.5pt; font-weight: 700;
  font-variant-numeric: tabular-nums;
}
/* 指标一行一项，但排两栏：八项横排一列会把页面撑到第二页，两栏仍是一行一项 */
ul.labs {
  list-style: none; margin: 0; padding: 0;
  column-count: 2; column-gap: 8mm;
}
ul.labs li {
  padding: .55mm 0; border-bottom: 1px solid #EDF1EF; break-inside: avoid;
  line-height: 1.5;
}
ul.labs li .v { font-weight: 700; }
ul.labs.vitals { column-count: 1; }
.dir { color: #B45309; font-weight: 700; }
.tag {
  display: inline-block; border: .8pt solid #B45309; color: #B45309; font-size: 8.5pt;
  font-weight: 700; padding: 0 1.2mm; margin-left: 1.6mm; vertical-align: 1pt;
}
.quiet { color: #4B5A56; }
.panel {
  background: #F5F8F7; border-left: 2.5pt solid #D8E2DF;
  padding: 2.2mm 3mm; margin-top: 2.4mm; font-size: 10pt;
}
/* 收尾整块绑定：装不下就一起换页，不留孤零零一句免责声明 */
.closing { break-inside: avoid; }
.family p {
  margin: 0; background: #F5F8F7; border-left: 2.5pt solid #0F766E;
  padding: 2.5mm 3.2mm; line-height: 1.6;
}
.foot {
  margin-top: 2.6mm; padding-top: 2mm; border-top: .8pt solid #DFE6E3;
  font-size: 8.5pt; line-height: 1.45; color: #5A6B66;
}
/* 屏幕上打开 HTML 时按 A4 纸显示；打印时这些规则全部失效，不影响 PDF 版面 */
@media screen {
  html { background: #E9EEEC; }
  body {
    width: 210mm; margin: 12mm auto; padding: 16mm; background: #FFFFFF;
    box-shadow: 0 12px 40px rgba(15, 23, 42, .14);
  }
  .band { margin: -16mm -16mm 3.4mm; }
}
"""


# ---------------------------------------------------------------- 文本小工具
def _clip(text: str, limit: int) -> str:
    """卡上限时留一个省略号，别把句子从中间切断又不给信号。"""
    t = str(text or "").strip()
    return t if len(t) <= limit else t[:limit - 1] + "…"


def _split_ref(text: str) -> tuple[str, str]:
    """lab_flags 给的是「偏低（参考 3.5-5.5）」，拆成方向和参考区间两段分开排版。"""
    t = str(text or "")
    m = re.match(r"^([^（(]*)[（(](.*)[）)]$", t)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return t, ""


def _med_line(raw: str, freq: str) -> tuple[str, str, list, bool, bool]:
    """把「药名 + 频次」拼回去交给 schedule 解析，返回 (显示名, 频次原文, 时段, 按需, 未识别)。

    为什么要把 freq 拼回 raw：档案里频次是单独一个字段，而 parse_med 只认 raw 文本里的
    「每日两次」这类词，不拼回去所有药都会掉进「频次未识别」。
    """
    text = (str(raw or "").strip() + " " + str(freq or "").strip()).strip()
    item = parse_med(text)
    name = str(item.get("name") or "")
    # schedule 的通用清名只认「一二三四」，档案里写「每日两次」会剩一个「两次」，
    # 也会留下「睡前」这类时机词，所以这里再补一刀，药名只留药名
    name = re.sub(r"[0-9一二三四五六两]+\s*次", "", name)
    name = re.sub(r"\b(qd|bid|tid|qid|qod|qhs|qn|qm|q8h)\b", "", name, flags=re.I)
    name = re.sub(r"(睡前|每晚|临睡|晨服|早上服|早上|晚服)$", "", name)
    name = re.sub(r"\s{2,}", " ", name).strip(" ·,，、/")
    dose = str(item.get("dose") or "")
    shown = (f"{name} {dose}".strip() or str(raw or "")).strip()
    return shown, item.get("freq_label") or "", list(item.get("slots") or []), \
        bool(item.get("as_needed")), bool(item.get("unparsed"))


# ---------------------------------------------------------------- 各版块
def _head_block(p: dict, day: str) -> str:
    name = str(p.get("name") or "").strip() or "档案未填姓名"
    age = p.get("age")
    who = f"{name} · {age} 岁" if age else f"{name} · 年龄未填"
    conds = [str(c).strip() for c in (p.get("conditions") or []) if str(c).strip()]
    meta = ""
    if conds:
        meta = ('<span class="meta"> · '
                + _esc("、".join(conds[:4]) + ("…" if len(conds) > 4 else ""))
                + "</span>")
    return (
        '<div class="band"></div>'
        '<header class="head">'
        '<div class="hrow"><h1>药相安 · 每日健康报告</h1>'
        f'<div class="day">{_esc(day)}</div></div>'
        f'<div class="who"><span class="pname">{_esc(who)}</span>{meta}</div>'
        "</header>"
    )


def _meds_block(p: dict) -> str:
    meds = [m for m in (p.get("meds") or []) if isinstance(m, dict)]
    head = (
        "<table class=\"meds\"><thead><tr>"
        "<th>药名</th><th>频次</th>"
        + "".join(f'<th class="c">{label}</th>' for label, _ in TICK_COLUMNS)
        + "</tr></thead><tbody>"
    )
    rows = []
    for m in meds:
        raw = str(m.get("raw") or m.get("name") or "").strip()
        if not raw:
            continue
        freq = str(m.get("freq") or "").strip()
        shown, freq_label, slots, as_needed, unparsed = _med_line(raw, freq)
        override = str(m.get("slot") or "")
        if override == "prn":
            slots, as_needed, unparsed = [], True, False
        elif override in SLOT_KEYS:
            slots, as_needed, unparsed = [override], False, False
        freq_text = freq or freq_label or "档案里没写频次"

        if as_needed:
            tail_cells = '<td colspan="4" class="unknown">按需服用，不排固定时段</td>'
        elif unparsed or not slots:
            tail_cells = '<td colspan="4" class="unknown">没排出时段，按频次原文执行</td>'
        else:
            cells = []
            for _, keys in TICK_COLUMNS:
                hit = bool(set(keys) & set(slots))
                cells.append(f'<td class="tick {"on" if hit else "off"}">'
                             f'{"✓" if hit else "–"}</td>')
            tail_cells = "".join(cells)
        rows.append(f"<tr><td class=\"med\">{_esc(shown)}</td>"
                    f"<td>{_esc(freq_text)}</td>{tail_cells}</tr>")

    if not rows:
        rows.append('<tr><td colspan="6" class="unknown">档案里还没有登记用药。</td></tr>')
    return head + "".join(rows) + "</tbody></table>"


def _auto_advice(p: dict, flags: list) -> list[str]:
    """没有顾问团输出时的三条基础建议：只从已登记的事实里推，不编具体药和剂量。"""
    out: list[str] = []
    meds = [m for m in (p.get("meds") or []) if isinstance(m, dict)]
    if flags:
        names = "、".join(str(f.get("name") or "") for f in flags[:3])
        out.append(f"体检有 {len(flags)} 项不在参考范围（{names}），复诊时把单子带上。")
    if meds:
        out.append(f"今天 {len(meds)} 种药，按早中晚睡前分格装好，吃之前对着单子核一遍。")
    allergies = [str(a).strip() for a in (p.get("allergies") or []) if str(a).strip()]
    if allergies:
        out.append(f"档案记着对 {'、'.join(allergies[:3])} 过敏，开新药前先提这一条。")
    try:
        if int(p.get("age") or 0) >= 70:
            out.append("起床先坐半分钟再站起来，夜里留一盏小灯。")
    except (TypeError, ValueError):
        pass
    for pad in ("白天分几次喝水，别等渴了才喝。",
                "药盒别一次掰出一星期的量，现吃现分不容易混。"):
        if len(out) >= 3:
            break
        out.append(pad)
    return [_clip(x, 40) for x in out[:5]]


def _similar(a: str, b: str) -> bool:
    """两句字面重合度够高就算重复。顾问团四个人的 headline 常常是同一句的改写。"""
    def grams(t: str) -> set:
        t = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", str(t or ""))
        return {t[i:i + 2] for i in range(max(0, len(t) - 1))}
    ga, gb = grams(a), grams(b)
    if not ga or not gb:
        return a == b
    return len(ga & gb) / len(ga | gb) >= 0.45


def _insight_lines(ex: dict) -> list[str]:
    """把 team.insights() 的 [{title,text}] 压成一句一条，作为 consensus 的替补。

    只取 title+text：detail 往往是半段说明书，塞进一页纸的通知里既挤又吓人，
    真要细节，下面的「需要留意的指标」已经写了。
    """
    out: list[str] = []
    for r in (ex.get("insights") or []):
        if isinstance(r, dict):
            bits = [str(r.get("title") or "").strip(), str(r.get("text") or "").strip()]
            t = " ".join(x for x in bits if x)
        else:
            t = str(r or "").strip()
        if t:
            out.append(_clip(t, 40))
    return out[:5]


def _advisor_lines(p: dict, ex: dict, flags: list) -> list[str]:
    """3–5 条。consensus 与 insights 只取一个——两者都是顾问团的输出，一起渲染就是同一段话说两遍；
    取到之后去重，不够 3 条用档案里的事实补齐。"""
    given = [_clip(str(x), 40) for x in (ex.get("consensus") or []) if str(x).strip()]
    if not given:
        given = _insight_lines(ex)
    kept: list[str] = []
    for t in given[:5]:
        if not any(_similar(t, k) for k in kept):
            kept.append(t)
    if len(kept) < 3:
        for t in _auto_advice(p, flags):
            if len(kept) >= 3:
                break
            if not any(_similar(t, k) for k in kept):
                kept.append(t)
    return kept[:5]


def _advisor_block(p: dict, ex: dict, flags: list) -> str:
    items = "".join(f"<li>{_esc(t)}</li>" for t in _advisor_lines(p, ex, flags))
    return f'<ul class="dots">{items}</ul>'


def _vitals_block(p: dict) -> str:
    """最近三次自测，一行一次；没有记录就返回空串，不占版面。"""
    rows = [v for v in (p.get("vitals") or []) if isinstance(v, dict)][-3:]
    if not rows:
        return ""
    items = []
    for v in reversed(rows):
        at = str(v.get("at") or "")
        bits = []
        if v.get("sbp"):
            bits.append("血压 <span class=\"v\">%g/%g</span> mmHg" % (v["sbp"], v.get("dbp") or 0))
        if v.get("glu"):
            bits.append("血糖 <span class=\"v\">%g</span> mmol/L" % v["glu"])
        if v.get("weight"):
            bits.append("体重 <span class=\"v\">%g</span> kg" % v["weight"])
        note = str(v.get("note") or "").strip()
        tail = f'<span class="quiet">（{_esc(note)}）</span>' if note else ""
        items.append('<li><span class="quiet">%s</span>　%s%s</li>' % (_esc(at[-11:]), "　".join(bits), tail))
    return '<ul class="labs vitals">%s</ul>' % "".join(items)


def _labs_block(p: dict, flags: list) -> str:
    if not flags:
        return '<p class="quiet">本次体检没有明显异常。</p>'
    rows = []
    for f in flags[:12]:
        direction, ref = _split_ref(f.get("text"))
        try:
            val = f"{float(f.get('value')):g}"
        except (TypeError, ValueError):
            val = str(f.get("value") or "")
        crit = ' <span class="tag">重点</span>' if f.get("level") == "critical" else ""
        # lab_flags 的 text 里已经带「参考 x-y」，只补一个前缀就会变成「参考 参考 x-y」
        ref_txt = ""
        if ref:
            ref_txt = (f'<span class="quiet">{_esc(ref)}</span>' if ref.startswith("参考")
                       else f'<span class="quiet">参考 {_esc(ref)}</span>')
        rows.append(
            f'<li><strong>{_esc(f.get("name"))}</strong> '
            f'<span class="v">{_esc(val)}</span> {_esc(f.get("unit") or "")} '
            f'<span class="dir">{_esc(direction)}</span> {ref_txt}{crit}</li>')
    return '<ul class="labs">' + "".join(rows) + "</ul>"


def _auto_actions(p: dict) -> list[str]:
    """从生活习惯里推三件事：口重就少放盐，起夜就留灯，少动就扶墙站。

    这些是从自填字段里读出来的对应动作，不涉及药物和剂量，所以可以自动生成。
    """
    life = p.get("lifestyle") or {}
    out: list[str] = []
    salt = str(life.get("salt") or "") + str(life.get("diet") or "")
    if any(k in salt for k in ("咸", "口重", "酱菜", "咸菜", "腌")):
        out.append("炒菜少放半勺盐，咸菜换成一碟凉拌黄瓜，先把碟子换小一号。")
    sleep = str(life.get("sleep") or "")
    if any(k in sleep for k in ("起夜", "醒", "夜")):
        out.append("睡前两小时不喝浓茶，床头放盏小灯，起夜先坐半分钟再站。")
    move = str(life.get("exercise") or "")
    if any(k in move for k in ("不出门", "下楼", "扶", "少动", "卧床", "走不动")):
        out.append("扶墙站 30 秒，做三回；天气好就在楼下走十分钟。")
    mood = str(life.get("mood") or "")
    if any(k in mood for k in ("没人", "没用", "闷", "不想", "孤单")):
        out.append("晚饭后给他打个电话，让他说三件今天发生的小事。")
    for pad in ("把今天的药按四格分好，吃一次划掉一次。",
                "上午和下午各量一次血压，写在纸上，复诊带上。",
                "白天分几次喝水，每次小半杯。"):
        if len(out) >= 3:
            break
        out.append(pad)
    return [_clip(x, 44) for x in out[:3]]


def _actions_block(p: dict, ex: dict) -> str:
    """三件事：extras 给的优先，去重后不够三条就用档案里的生活习惯补，别把同一句占两个坑。"""
    kept: list[str] = []
    for t in [str(x).strip() for x in (ex.get("actions") or []) if str(x).strip()][:5]:
        if not any(_similar(t, k) for k in kept):
            kept.append(_clip(t, 60))
    for t in _auto_actions(p):
        if len(kept) >= 3:
            break
        if not any(_similar(t, k) for k in kept):
            kept.append(t)
    return '<ol class="acts">' + "".join(f"<li>{_esc(t)}</li>" for t in kept[:5]) + "</ol>"


def _family_note(p: dict, flags: list) -> str:
    """给家人的一段话：说清今天盯什么、怎么盯，不抒情、不喊口号。"""
    bits: list[str] = []
    crit = [f for f in flags if f.get("level") == "critical"]
    watch = crit[0] if crit else (flags[0] if flags else None)
    if watch:
        direction, _ = _split_ref(watch.get("text"))
        try:
            val = f"{float(watch.get('value')):g}"
        except (TypeError, ValueError):
            val = str(watch.get("value") or "")
        names = str(watch.get("name") or "")
        if len(flags) > 1:
            more = "、".join(str(f.get("name") or "") for f in flags[1:3])
            bits.append(f"今天最该看的是{names}（{val} {watch.get('unit') or ''}，{direction}），"
                        f"{more}也不在参考范围内，下次复查一起对。")
        else:
            bits.append(f"今天最该看的是{names}（{val} {watch.get('unit') or ''}，{direction}），"
                        f"下次复查对一下这个数。")
    else:
        bits.append("这次体检没查出明显异常，今天按原来的节奏来就行。")

    life = p.get("lifestyle") or {}
    sleep = str(life.get("sleep") or "")
    mood = str(life.get("mood") or "")
    move = str(life.get("exercise") or "")
    if any(k in sleep for k in ("起夜", "醒", "夜")):
        bits.append("夜里他得起几回，床头留盏小灯，地上别放东西。")
    elif any(k in mood for k in ("没人", "没用", "闷", "孤单")):
        bits.append("他白天一个人在家，晚上打个电话，聊几句家常就行。")
    elif any(k in move for k in ("不出门", "扶", "少动", "走不动")):
        bits.append("他下楼要人扶，出门时别让他自己拎东西。")

    meds = [m for m in (p.get("meds") or []) if isinstance(m, dict)]
    if meds:
        bits.append(f"{len(meds)} 种药分在早中晚睡前四格里，吃错比少吃更麻烦，核一遍再吃。")
    else:
        bits.append("药量有变化先问医生，别自己加减。")
    return "".join(bits[:3])


def build_html(profile_data: dict, extras: dict | None = None) -> str:
    """把档案拼成一张 A4 报告。所有用户数据过 html.escape，档案里有 < > 也不会破版。"""
    p = profile_data if isinstance(profile_data, dict) else {}
    ex = extras if isinstance(extras, dict) else {}
    day = str(ex.get("date") or "").strip() or time.strftime("%Y-%m-%d")
    flags = lab_flags(p) if p else []

    block_labs_at = p.get("labs_at") or ""
    labs_hint = (f'<span class="quiet">（体检日期 {_esc(block_labs_at)}）</span>'
                 if block_labs_at and flags else "")
    note = str(ex.get("note") or "").strip()
    note_block = f'<div class="panel">{_esc(note)}</div>' if note else ""

    body = "".join([
        _head_block(p, day),
        '<section class="block"><h2>今天要吃的药</h2>', _meds_block(p), "</section>",
        '<section class="block"><h2>顾问团今天说了什么</h2>',
        _advisor_block(p, ex, flags), "</section>",
        f'<section class="block"><h2>需要留意的指标{labs_hint}</h2>',
        _labs_block(p, flags), "</section>",
        ('<section class="block"><h2>最近的血压和血糖</h2>' + _vitals_block(p) + "</section>")
        if _vitals_block(p) else "",
        '<section class="block"><h2>今天可以做的三件事</h2>',
        _actions_block(p, ex), note_block, "</section>",
        # 末段和页脚绑在一起：万一这一页装不下，挪到下一页的是一整条收尾，
        # 而不是孤零零一句免责声明
        '<div class="closing">',
        '<section class="family"><h2>给家人的一句话</h2>',
        f"<p>{_esc(_family_note(p, flags))}</p></section>",
        f'<footer class="foot">{_esc(DISCLAIMER)}<br>'
        f'生成时间 {_esc(time.strftime("%Y-%m-%d %H:%M"))}</footer>',
        "</div>",
    ])
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<title>药相安 · 每日健康报告</title>\n"
            f"<style>{CSS}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n")


# ---------------------------------------------------------------- PDF
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _find_browser() -> str:
    for c in BROWSERS:
        if Path(c).is_file():
            return c
    for name in ("msedge", "chrome", "chromium", "google-chrome"):
        hit = shutil.which(name)
        if hit:
            return hit
    return ""


def _temp_html(doc: str) -> Path:
    """写临时 HTML。必须显式声明 UTF-8，否则浏览器按 GBK 猜，中文全成方块。"""
    text = doc or "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head><body></body></html>"
    if "charset" not in text.lower():
        text = re.sub(r"(<head[^>]*>)", r'\1<meta charset="utf-8">', text, count=1, flags=re.I)
    fd, name = tempfile.mkstemp(prefix="anxin-report-", suffix=".html")
    os.close(fd)
    path = Path(name)
    path.write_text(text, encoding="utf-8")
    return path


def render_pdf(html: str, out_path: str | Path) -> tuple[bool, str]:
    """浏览器 headless 打印成 PDF。生成后验 %PDF 文件头，不做「返回码 0 就当成功」的假设。"""
    out = Path(str(out_path)).expanduser()
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return False, f"建不了输出目录：{e}"
    exe = _find_browser()
    if not exe:
        return False, "本机没找到 Edge 或 Chrome，生成不了 PDF（HTML 已经存好，可以用浏览器手动打印）"

    src = None
    try:
        src = _temp_html(html)
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-sandbox",
               f"--print-to-pdf={out}", "--no-pdf-header-footer", src.as_uri()]
        proc = subprocess.run(cmd, capture_output=True, timeout=90,
                              creationflags=_NO_WINDOW,
                              text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return False, "浏览器生成 PDF 超过 90 秒，已放弃（HTML 已存，可手动打印）"
    except Exception as e:
        return False, f"渲染失败（临时 HTML 或浏览器启动）：{type(e).__name__}: {e}"
    finally:
        if src is not None:
            try:
                src.unlink(missing_ok=True)
            except OSError:
                pass

    err = (proc.stderr or "").strip().replace("\n", " ")[-300:]
    if not out.is_file():
        return False, f"浏览器没吐出 PDF（退出码 {proc.returncode}）：{err or '没有输出'}"
    try:
        with out.open("rb") as fh:
            head = fh.read(4)
        size = out.stat().st_size
    except OSError as e:
        return False, f"PDF 写出来了但读不回：{e}"
    if head != b"%PDF":
        return False, f"文件头不是 %PDF（{head!r}），浏览器参数可能被忽略了：{err or '无输出'}"
    return True, f"{out.name} 已生成（{size / 1024:.1f} KB）"


# ---------------------------------------------------------------- 落盘
def daily(profile_data: dict | None = None, extras: dict | None = None, date: str = "") -> dict:
    """生成当天的报告，同名覆盖。HTML 也留一份，PDF 出问题时能直接看是哪一步坏了。"""
    p = profile_data if isinstance(profile_data, dict) else load_profile()
    ex = dict(extras or {})
    day = str(date or ex.get("date") or "").strip() or time.strftime("%Y-%m-%d")
    ex["date"] = day

    doc = build_html(p, ex)
    name = f"{NAME_PREFIX}{day}.pdf"
    try:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return {"ok": False, "path": "", "name": name, "html_path": "",
                "detail": f"建不了报告目录：{e}", "url": ""}
    out = REPORT_DIR / name
    html_path = out.with_suffix(".html")
    try:
        html_path.write_text(doc, encoding="utf-8")
    except OSError as e:
        return {"ok": False, "path": "", "name": name, "html_path": "",
                "detail": f"HTML 写不进去：{e}", "url": ""}

    ok, detail = render_pdf(doc, out)
    if not ok:
        return {"ok": False, "path": "", "name": name, "html_path": str(html_path),
                "detail": detail, "url": ""}
    return {"ok": True, "path": str(out), "name": name, "html_path": str(html_path),
            "detail": detail, "url": f"/api/report/file/{quote(name)}"}


def latest() -> dict | None:
    """最近一份报告，给首页「今天的报告」用。没生成过就 None，不假装有。"""
    try:
        files = [f for f in REPORT_DIR.glob(f"{NAME_PREFIX}*.pdf") if f.is_file()]
    except OSError:
        return None
    if not files:
        return None
    newest = max(files, key=lambda f: f.stat().st_mtime)
    day = newest.stem[len(NAME_PREFIX):]
    html_path = newest.with_suffix(".html")
    return {
        "ok": True,
        "path": str(newest),
        "name": newest.name,
        "html_path": str(html_path) if html_path.is_file() else "",
        "detail": f"最近一份：{day}，{newest.stat().st_size / 1024:.1f} KB",
        "url": f"/api/report/file/{quote(newest.name)}",
    }
