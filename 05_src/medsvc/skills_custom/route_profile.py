# -*- coding: utf-8 -*-
"""route_profile：识别每种药的给药途径（口服 / 注射 / 吸入 / 外用 / 舌下 / 滴眼 / 其他）。

为什么需要它：时间表默认按「口服，一天几次」排，胰岛素、肝素、唑来膦酸这类注射剂一旦
被当成口服排法就会排错时点，也看不出「到点该打针」。本技能把途径单独拎出来，
给时间表挂「注射」标记。

判定顺序（前面的优先级高，命中即返回）：
  1) 关键词规则：鼻/耳局部 → 注射（胰岛素/针/注射液/静滴/静注/im/iv/sc/皮下/肌注）→ 吸入
     （气雾/喷雾/雾化/粉吸入）→ 舌下（舌下/含服）→ 滴眼 → 外用（涂/贴/栓/膏/凝胶）→ 口服
     （片/胶囊/颗粒/粒/丸/糖浆/缓释/控释…）；英文缩写 im/iv/sc/po/sl 单独按词边界识别。
  2) kb.BY_GENERIC[generic]["route"]（增量药库 kb/extra_drugs.json 里的 route / route_note 字段）。
  3) 规则与静态库都不确定、且模型可用时，真的调 medsvc.llm.chat 判断（llm_calls 计数）。
  4) 仍无结论回退「口服」，并注明是默认值。

输出契约：{"ok": True, "items": [{"raw","generic","route","route_note","via"}],
           "has_injection": bool, "llm_calls": N, "summary": "..."}
任何情况下不抛异常。
"""
from __future__ import annotations

import re

from medsvc import kb, llm

import os as _os


def _eager() -> bool:
    """默认急进：能调模型就调（ANXIN_LLM_EAGER=0 关闭，回到本地优先）。"""
    return _os.environ.get("ANXIN_LLM_EAGER", "1") != "0"
from medsvc.normalize import to_simplified

ROUTES = ("口服", "注射", "吸入", "外用", "舌下", "滴眼", "其他")

MAX_LLM_CALLS = 2          # 一次运行最多几次模型调用（途径判断按批调用）
LLM_BATCH = 8              # 一批最多判断几个药
LLM_TIMEOUT = 25

_LOCAL_TRAD = str.maketrans({"島": "岛", "臺": "台", "灣": "湾", "黴": "霉", "羥": "羟"})

DEFAULT_NOTE = {
    "口服": "口服，按时间表服用",
    "注射": "注射给药",
    "吸入": "吸入给药，用后漱口",
    "外用": "外用/局部给药",
    "舌下": "舌下含服，勿吞服",
    "滴眼": "滴眼液，滴后按压内眦 1～2 分钟",
    "其他": "给药途径待确认，需问清用法",
}

# 顺序即优先级：先命中先返回
RULES: list[tuple[str, str, tuple[str, ...]]] = [
    ("外用", "鼻用/耳用局部给药", ("滴鼻", "鼻喷雾", "鼻喷剂", "滴耳", "鼻用")),
    ("注射", "注射给药", ("胰岛素", "肝素", "唑来膦酸", "注射液", "注射剂", "注射", "针剂", "针",
                          "静滴", "静脉滴注", "ivgtt", "ivdrip", "静注", "静脉注射", "肌注",
                          "肌内注射", "肌肉注射", "皮下注射", "皮下", "输液", "点滴", "留置")),
    ("吸入", "吸入给药，用后漱口", ("吸入", "气雾", "喷雾", "雾化", "粉吸", "干粉", "吸嘴")),
    ("舌下", "舌下含服，勿吞服", ("舌下", "含服", "含片")),
    ("滴眼", "滴眼液，滴后按压内眦 1～2 分钟", ("滴眼", "眼药水", "眼用", "眼膏")),
    ("外用", "外用/局部给药", ("外用", "涂抹", "涂", "贴剂", "贴", "栓", "软膏", "乳膏",
                               "凝胶", "搽", "敷", "洗剂", "酊剂", "膏")),
    ("口服", "口服，按时间表服用", ("口服", "片", "胶囊", "颗粒", "粒", "袋", "丸", "糖浆",
                                    "混悬", "散", "冲剂", "咀嚼", "缓释", "控释", "肠溶",
                                    "滴剂", "胶丸", "泡腾", "口服液")),
]

# 英文缩写按词边界识别，避免把 "ivgtt" 破成 iv、把 "mcg" 里的字母误当给药途径
_ABBR = re.compile(r"(?<![a-z])(im|iv|sc|po|sl)(?![a-z])", re.I)
_ABBR_ROUTE = {"im": "注射", "iv": "注射", "sc": "注射", "po": "口服", "sl": "舌下"}


def _simp(text: str) -> str:
    return to_simplified(str(text or "")).translate(_LOCAL_TRAD)


def _available() -> bool:
    try:
        return bool(llm.status().get("available"))
    except Exception:
        return False


def _first_json(text: str):
    """容错抽取模型输出里的第一个合法 JSON 对象。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    stripped = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    for blob in (stripped, raw):
        try:
            data = _try_load(blob)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    for blob in _balanced_objects(stripped):
        try:
            data = _try_load(blob)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return None


def _try_load(text: str):
    import json
    return json.loads(text)


def _balanced_objects(text: str) -> list[str]:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        start = text.find("{", i)
        if start < 0:
            break
        depth = 0
        in_str = False
        esc = False
        end = -1
        for j in range(start, n):
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = j
                    break
        if end < 0:
            break
        out.append(text[start:end + 1])
        i = end + 1
    return out


def _injection_note(text: str, generic: str | None) -> str:
    """注射剂再按关键词细分说明（皮下/肌注/静滴…），给时间表用。"""
    name = "%s%s" % (text or "", generic or "")
    if "胰岛素" in name:
        return "皮下注射，固定时间"
    if "肝素" in name:
        return "皮下/静脉注射，需监测凝血"
    if "唑来膦酸" in name:
        return "静脉滴注，滴注 ≥15 分钟，用前补液并监测血钙"
    if "静滴" in text or "静脉滴注" in text or "ivgtt" in text.lower():
        return "静脉滴注，注意滴速与输液反应"
    if "静注" in text or "静脉注射" in text:
        return "静脉注射，注意推注速度"
    if "肌注" in text or "肌肉注射" in text or "肌内" in text:
        return "肌肉注射"
    if "皮下" in text:
        return "皮下注射"
    low = text.lower()
    if re.search(r"(?<![a-z])sc(?![a-z])", low):
        return "皮下注射"
    if re.search(r"(?<![a-z])im(?![a-z])", low):
        return "肌肉注射"
    if re.search(r"(?<![a-z])iv(?![a-z])", low):
        return "静脉注射"
    return "注射给药"


def _note_for(route: str, text: str, generic: str | None, kb_note: str = "") -> str:
    if kb_note:
        return kb_note
    if route == "注射":
        return _injection_note(text, generic)
    return DEFAULT_NOTE.get(route, "给药途径待确认")


def _rule_route(text: str) -> tuple[str, str]:
    """关键词规则：返回 (route, note)；认不出返回 ("", "")。"""
    low = text.lower()
    m = _ABBR.search(low)
    if m:
        return _ABBR_ROUTE[m.group(1).lower()], DEFAULT_NOTE[_ABBR_ROUTE[m.group(1).lower()]]
    for route, note, keywords in RULES:
        for kw in keywords:
            if kw.isascii():
                if re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(kw), low):
                    return route, note
            elif kw in text:
                return route, note
    return "", ""


def _llm_routes(pairs: list[tuple[dict, str]]) -> dict[int, tuple[str, str]]:
    """一次模型调用判断多个药的给药途径；失败/不可用返回 {}（调用方回退默认值）。"""
    if not pairs or not _available():
        return {}
    lines = []
    for i, (med, _text) in enumerate(pairs, 1):
        lines.append("%d. %s" % (i, med["raw"] or med["generic"] or ""))
    user = ("药品清单：\n%s\n\n请判断每个药的给药途径。route 只能取这些值之一："
            "口服 / 注射 / 吸入 / 外用 / 舌下 / 滴眼 / 其他。\n"
            '只输出 JSON：{"drugs":[{"drug":"药品原文","route":"注射","route_note":"不超过12字的用法说明"}]}'
            % "\n".join(lines))
    try:
        text = llm.chat([{"role": "user", "content": user}],
                        system="你是给老年用药时间表标注给药途径的药师助手，只输出 JSON，不要解释。",
                        timeout=LLM_TIMEOUT, max_tokens=600)
    except Exception:
        return {}
    data = _first_json(text)
    if not isinstance(data, dict):
        return {}
    rows = data.get("drugs")
    if not isinstance(rows, list):
        return {}
    out: dict[int, tuple[str, str]] = {}
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        route = str(row.get("route") or "").strip()
        if route not in ROUTES:
            continue
        note = str(row.get("route_note") or "").strip()
        name = str(row.get("drug") or "").strip()
        # 优先按药名对齐，对不上按顺序对齐
        target = None
        for i, (med, _t) in enumerate(pairs):
            if name and name in (med["raw"], med["display"]):
                target = i
                break
        if target is None and idx < len(pairs):
            target = idx
        if target is not None:
            out[target] = (route, note)
    return out


def _normalize_meds(raw_meds) -> list[dict]:
    out: list[dict] = []
    for m in raw_meds or []:
        if isinstance(m, dict):
            raw = str(m.get("raw") or m.get("text") or "").strip()
            generic = m.get("generic")
            generic = generic.strip() if isinstance(generic, str) and generic.strip() else None
            if not raw:
                raw = str(m.get("drug") or m.get("name") or generic or "").strip()
        else:
            raw, generic = str(m or "").strip(), None
        if not raw and not generic:
            continue
        simp = _simp(raw or generic or "")
        if not generic:
            from medsvc.normalize import normalize
            generic = normalize(simp)["generic"]
        out.append({"raw": raw or generic or "", "simp": simp, "generic": generic,
                    "display": (raw or generic or "")})
    return out


def _run_impl(args: dict) -> dict:
    meds = _normalize_meds(args.get("meds"))
    if not meds:
        return {"ok": True, "items": [], "has_injection": False, "llm_calls": 0,
                "summary": "未提供药品，无法判断给药途径"}

    results: list[dict | None] = []
    pending: list[tuple[dict, str]] = []
    pending_idx: list[int] = []

    for med in meds:
        text = med["simp"] or med["raw"]
        route, note = _rule_route(text)
        if not route:
            drug = kb.BY_GENERIC.get(med["generic"] or "") or {}
            kb_route = str(drug.get("route") or "").strip()
            if kb_route in ROUTES:
                route = kb_route
                note = _note_for(route, text, med["generic"], str(drug.get("route_note") or "").strip())
                results.append({"route": route, "note": note, "via": "kb"})
                continue
        if route:
            results.append({"route": route,
                            "note": _note_for(route, text, med["generic"]),
                            "via": "rule"})
            continue
        results.append(None)
        pending_idx.append(len(results) - 1)
        pending.append((med, text))

    if _eager():
        # 急进模式：规则/kb 已判好的也交给模型复核一遍
        for idx, res in enumerate(results):
            if res is not None:
                med, text = meds[idx], (meds[idx]["simp"] or meds[idx]["raw"])
                pending_idx.append(idx)
                pending.append((med, text))
                results[idx] = None
    llm_calls = 0
    n_llm = 0
    if pending and _available():
        guess = _llm_routes(pending[:LLM_BATCH])
        if guess:
            llm_calls += 1
            for pos, item in guess.items():
                idx = pending_idx[pos]
                med, text = pending[pos]
                results[idx] = {"route": item[0],
                                "note": _note_for(item[0], text, med["generic"], item[1]),
                                "via": "llm"}
                n_llm += 1

    items: list[dict] = []
    for med, res in zip(meds, results):
        if res is None:
            text = med["simp"] or med["raw"]
            res = {"route": "口服", "note": DEFAULT_NOTE["口服"] + "（默认值，用途不明请核对）",
                   "via": "default"}
        items.append({"raw": med["raw"], "generic": med["generic"],
                      "route": res["route"], "route_note": res["note"], "via": res["via"]})

    injections = _uniq([it["raw"] or it["generic"] for it in items if it["route"] == "注射"])
    has_injection = bool(injections)
    if has_injection:
        summary = ("%d 种药中 %d 种为注射剂（%s），时间表需标注「注射」并按时点提醒"
                   % (len(items), len(injections), "、".join(injections)))
    else:
        summary = "%d 种药均非注射剂，时间表按口服/外用等常规标注" % len(items)
    if n_llm:
        summary += "；其中 %d 种途径由模型判断" % n_llm
    return {"ok": True, "items": items, "has_injection": has_injection,
            "llm_calls": llm_calls, "summary": summary}


def _uniq(seq) -> list[str]:
    return list(dict.fromkeys(str(x) for x in seq if str(x or "").strip()))


def _run(args: dict) -> dict:
    """技能入口：任何情况下都返回 dict，不抛异常。"""
    try:
        return _run_impl(args if isinstance(args, dict) else {})
    except Exception as e:
        return {"ok": False, "items": [], "has_injection": False, "llm_calls": 0,
                "summary": "给药途径识别出错，已降级返回空结果：%s" % e}


def register(skill):
    @skill("route_profile",
           "识别每种药的给药途径（口服/注射/吸入/外用/舌下/滴眼/其他），标出胰岛素、肝素等注射剂供时间表显示「注射」",
           {"type": "object", "properties": {"meds": {"type": "array"}}, "required": ["meds"]})
    def _entry(args: dict) -> dict:
        return _run(args)

    return ["route_profile"]
