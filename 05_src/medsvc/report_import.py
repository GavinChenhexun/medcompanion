# -*- coding: utf-8 -*-
"""体检报告 PDF 导入：抽文本 → 解析化验 → 写入档案 → 与上一次对比并让模型讲解。

只解析明确的“项目 + 数值”行，不猜测图片里的字；扫描版 PDF 会明确提示改传图片。
"""
from __future__ import annotations

import io
import re
import time
from pathlib import Path

from . import labs as labs_mod
from . import llm, profile as profile_mod

REPORTS_UP = Path.home() / ".anxin" / "reports" / "uploads"


def extract_pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:
        raise RuntimeError("缺少 pypdf，无法读取 PDF") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in reader.pages[:20]]
    except Exception as exc:
        raise RuntimeError(f"PDF 读取失败：{type(exc).__name__}") from exc
    return "\n".join(pages).strip()


def find_date(text: str, fallback: str = "") -> str:
    m = re.search(r"(20\d{2})\s*[年./\-]\s*(\d{1,2})\s*[月./\-]\s*(\d{1,2})", text or "")
    if m:
        y, mo, d = (int(x) for x in m.groups())
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return fallback or time.strftime("%Y-%m-%d")


def parse_report(text: str, sex: str = "M") -> dict:
    raw = labs_mod.parse_text(text or "")
    # 英文缩写报告：K 3.1 / HB 96 / SCR 200 这类一行一项，补一遍
    codes = "|".join(sorted(labs_mod.REF_BY_CODE, key=len, reverse=True))
    found = {}
    for m in re.finditer(rf"\b({codes})\b\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*([A-Za-zµμ×10⁹/^]+)?", text or "", re.I):
        code = m.group(1).upper()
        try:
            found[code] = {"code": code, "name": code, "value": float(m.group(2)), "unit": m.group(3) or None}
        except ValueError:
            continue
    have = {x["code"] for x in raw}
    raw += [v for k, v in found.items() if k not in have]
    packed = labs_mod.to_panel(raw, sex)
    panel = packed.get("items") or []
    values = {x["code"]: x["value"] for x in panel}
    units = {x["code"]: x.get("unit") or "" for x in panel}
    abnormal = packed.get("abnormal") or []
    return {"values": values, "units": units, "panel": panel, "abnormal": abnormal,
            "count": len(values), "date": find_date(text)}


def _save_raw(data: bytes, filename: str, ext: str) -> dict:
    import json as _json
    import uuid as _uuid
    REPORTS_UP.mkdir(parents=True, exist_ok=True)
    rid = _uuid.uuid4().hex[:12]
    path = REPORTS_UP / (rid + ext)
    path.write_bytes(data)
    meta = {"id": rid, "name": Path(filename or ("体检报告" + ext)).name[:80],
            "at": time.strftime("%Y-%m-%d %H:%M"), "size": len(data), "ext": ext}
    (REPORTS_UP / (rid + ".json")).write_text(_json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def _previous(history: list[dict], current_date: str) -> dict | None:
    older = [h for h in history if str(h.get("date") or "") < current_date]
    older.sort(key=lambda h: str(h.get("date") or ""))
    return older[-1] if older else None


def _diff(prev: dict | None, now: dict) -> list[dict]:
    if not prev:
        return []
    out = []
    for code, val in now.items():
        old = (prev.get("values") or {}).get(code)
        if old is None:
            continue
        try:
            delta = round(float(val) - float(old), 2)
        except Exception:
            continue
        ref = labs_mod.REF_BY_CODE.get(code) or {}
        name = ref.get("name") or code
        out.append({"code": code, "name": name, "prev": old, "now": val, "delta": delta,
                    "unit": (now.get("units") or {}).get(code) or ref.get("unit") or ""})
    return out


def _analysis(question: str, p: dict, current: dict, prev: dict | None, changes: list[dict]) -> str:
    now_txt = "；".join(f"{x['name']} {x['value']}{x['unit']}（{x['text']}）"
                       for x in current.get("panel") or [])
    prev_txt = "；".join(f"{k} {v}" for k, v in (prev or {}).get("values", {}).items()) or "没有上一次数据"
    chg_txt = "；".join(f"{c['name']} {c['prev']}→{c['now']}（{c['delta']:+}）" for c in changes) or "无可比项"
    meds = "、".join(str(m.get("raw") or "") for m in (p.get("meds") or []))
    conds = "、".join(str(x) for x in (p.get("conditions") or []))
    prompt = (f"【用户】{p.get('name') or '老人'}，{p.get('age') or ''}岁，基础病：{conds}；在吃：{meds}。\n"
              f"【最新报告 {current.get('date')}】{now_txt}\n"
              f"【上一次】{prev_txt}\n【变化】{chg_txt}\n\n"
              "请用中文给家属写一段 280-400 字的解读：先一句总体判断，再讲 2-3 个值得注意的变化，"
              "最后给今天能做的 1-2 件事。只依据上面的数据，不诊断病名、不改药；"
              "异常值要说明可能和哪些基础病/药物有关，但用“需要和医生核对”而不是下结论。"
              "如果这次没有明显异常，也要明确说“这次比上次稳/没看到新的坏信号”。不要列 markdown 清单。")
    try:
        out = llm.chat([{"role": "user", "content": prompt}],
                       system="你是药相安的健康管家，负责把体检报告讲给家属听；只依据给定数据，不编造。",
                       max_tokens=800, timeout=45, tag="report_pdf")
        text = str(out or "").strip()
        if len(text) >= 100 and "```" not in text:
            return text
    except Exception:
        pass
    ab = "、".join(f"{x['name']} {x['value']}{x['unit']}（{x['text']}）" for x in current.get("abnormal") or [])
    head = f"这次报告是 {current.get('date')} 的，共识别 {current.get('count')} 项。"
    if ab:
        head += f"有异常的项目：{ab}。"
    else:
        head += "这次没有看到明显超出参考区间的项目。"
    if changes:
        head += "和上一次比：" + "；".join(f"{c['name']}从 {c['prev']} 变成 {c['now']}" for c in changes[:4]) + "。"
    head += "这些是报告上的数，具体怎么处理要请医生结合人看；先别自己改药。"
    return head


def import_pdf(data: bytes, filename: str, question: str = "") -> dict:
    text = extract_pdf_text(data)
    if len(text.strip()) < 20:
        raise ValueError("这份 PDF 没有可读文字，可能是扫描件；请改传报告照片，或上传文字版 PDF。")
    p = profile_mod.load()
    parsed = parse_report(text, "F" if str(p.get("sex") or "").upper().startswith("F") else "M")
    if not parsed["count"]:
        raise ValueError("PDF 里没有识别到化验项目。请确认是体检/化验报告，或把关键页拍照上传。")
    meta = _save_raw(data, filename, ".pdf")
    date = parsed["date"]
    history = [h for h in (p.get("labs_history") or []) if isinstance(h, dict)]
    prev = _previous(history, date)
    # 同一天重复导入：替换当天记录，不叠加
    history = [h for h in history if str(h.get("date") or "") != date]
    entry = {"date": date, "imported_at": time.strftime("%Y-%m-%d %H:%M"),
             "report_id": meta["id"], "filename": meta["name"],
             "values": parsed["values"], "units": parsed["units"]}
    history.append(entry)
    history.sort(key=lambda h: str(h.get("date") or ""))
    p["labs_history"] = history[-24:]
    current_labs_at = str(p.get("labs_at") or "")
    if not current_labs_at or date >= current_labs_at:
        p["labs"] = parsed["values"]
        p["labs_at"] = date
        p["labs_source"] = meta["name"]
    profile_mod.save(p)
    changes = _diff(prev, parsed)
    analysis = _analysis(question, p, parsed, prev, changes)
    return {"ok": True, "report": meta, "date": date, "labs": parsed["values"],
            "panel": parsed["panel"], "abnormal": parsed["abnormal"],
            "previous": prev, "changes": changes, "analysis": analysis,
            "updated_current": (not current_labs_at or date >= current_labs_at),
            "text_chars": len(text)}
