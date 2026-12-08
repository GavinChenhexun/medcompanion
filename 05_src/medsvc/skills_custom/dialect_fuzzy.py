# -*- coding: utf-8 -*-
"""药名方言模糊识别（dialect_fuzzy）：繁体字 / 粤语口语 / 错别字 / 谐音 → 标准药名候选。

用途：老人和家属报药名常用「阿士匹靈」「撲熱息痛」「盤尼西林」「胰島素針」这类
港台写法或口头叫法，直接进 normalize 会认不出来。本技能先做本地映射与音形近似，
候选不足或分数太低时才调 medsvc.llm.chat 让模型补候选（只要求 JSON，解析失败自动回退）。

要点：
  · 本地层：繁体→简体（normalize 的映射 + 常见异体字补丁）→ normalize.match_many，
    再叠加内置「粤语/口头药名对照表」（十几条常用叫法），离线也有结果；
  · 模型层：候选 < 2 个且最佳分 < 0.9，或最佳分 < 0.75 时才联网；llm_calls 真实计数；
  · standard 只在「分数够高且本地药库确实有该通用名」时给出，否则留 None 并
    标 needs_confirm=True，交界面让用户点选，不擅自决定。
本技能只输出候选与事实，不给用药结论。
"""
from __future__ import annotations

import difflib
import json
import re

from pypinyin import lazy_pinyin

from medsvc import kb, llm

import os as _os


def _eager() -> bool:
    """默认急进：能调模型就调（ANXIN_LLM_EAGER=0 关闭，回到本地优先）。"""
    return _os.environ.get("ANXIN_LLM_EAGER", "1") != "0"
from medsvc.normalize import clean, dialect_key, match_many, to_simplified

# normalize.TRAD_MAP 之外的常用繁体/异体字（港台药名、口语高频）
_TRAD_EXTRA = str.maketrans({
    "環": "环", "撲": "扑", "熱": "热", "盤": "盘", "島": "岛", "針": "针",
    "鏈": "链", "紅": "红", "綠": "绿", "黃": "黄", "腦": "脑", "脈": "脉",
    "鉀": "钾", "鈉": "钠", "鎂": "镁", "鐵": "铁", "鋅": "锌", "銅": "铜",
    "癢": "痒", "腫": "肿", "濕": "湿", "發": "发", "燒": "烧", "暈": "晕",
    "醫": "医", "檢": "检", "驗": "验", "單": "单", "說": "说", "話": "话",
    "這": "这", "個": "个", "樣": "样", "時": "时", "間": "间", "點": "点",
    "幾": "几", "嗎": "吗", "龍": "龙", "髮": "发", "週": "周", "頭": "头",
    "長": "长", "門": "门", "體": "体", "藥": "药", "膠": "胶", "劑": "剂",
    "顆": "颗", "緩": "缓", "釋": "释", "靈": "灵", "諾": "诺", "黴": "霉",
    "爾": "尔", "賽": "赛", "貝": "贝", "來": "来", "壓": "压", "臟": "脏",
    "腸": "肠", "腎": "肾", "膽": "胆", "鈣": "钙", "維": "维", "靜": "静",
    "羥": "羟", "穩": "稳", "樂": "乐", "齊": "齐", "鹽": "盐", "羅": "罗",
    "雙": "双", "縮": "缩", "濃": "浓", "錠": "锭", "魯": "鲁", "適": "适",
    "開": "开", "漿": "浆",
})

_PUNCT = re.compile(r"[\s\u3000、，,。.;；:：/|·\-—–_（）()\[\]【】「」\"'“”‘’]+")
# 口头加在药名后面的「剂量单位/剂型词」，比对前可以去掉再试一次
_TAIL = re.compile(r"(注射液|针剂|针|药水|水|药膏|膏|药丸|丸|药片|糖浆|胶囊|颗粒|药)$")

_MAX_CANDIDATES = 4

# 粤语 / 港台 / 口头叫法 → 本地通用名（分数是「这个映射有多可信」）
_DIALECT: dict[str, list[tuple[str, float]]] = {
    "阿士匹灵": [("阿司匹林", 0.97)],
    "阿斯匹灵": [("阿司匹林", 0.96)],
    "亚士匹灵": [("阿司匹林", 0.95)],
    "阿斯匹林": [("阿司匹林", 0.96)],
    "扑热息痛": [("对乙酰氨基酚", 0.96)],
    "必理痛": [("对乙酰氨基酚", 0.94)],
    "普拿疼": [("对乙酰氨基酚", 0.93)],
    "盘尼西林": [("青霉素", 0.9)],
    "青霉素": [("青霉素", 0.92)],
    "胰岛素针": [("甘精胰岛素", 0.9), ("门冬胰岛素", 0.88)],
    "胰岛素": [("甘精胰岛素", 0.89), ("门冬胰岛素", 0.86)],
    "降糖针": [("甘精胰岛素", 0.82), ("门冬胰岛素", 0.8)],
    "薄血丸": [("华法林", 0.72), ("利伐沙班", 0.7)],
    "薄血药": [("华法林", 0.72), ("利伐沙班", 0.7)],
    "乐活喜": [("氨氯地平", 0.95)],
    "络活喜": [("氨氯地平", 0.97)],
    "史帝诺斯": [("唑吡坦", 0.93)],
    "使蒂诺斯": [("唑吡坦", 0.92)],
    "克流感": [("奥司他韦", 0.92)],
    "特敏福": [("奥司他韦", 0.92)],
    "胃仙u": [("复方氢氧化铝", 0.6)],
    "通血管药": [("阿司匹林", 0.55)],
    "消炎药": [("阿莫西林", 0.5)],
}

_SYS_PROMPT = "你是药品名称归一化助手。只输出 JSON，不要解释，不要 Markdown 代码块。"


# ------------------------------------------------------------------ 小工具
def _simplify(text: str) -> str:
    return to_simplified(str(text or "")).translate(_TRAD_EXTRA)


def _py(text: str) -> str:
    return dialect_key("".join(lazy_pinyin(str(text or ""))))


def _pair_score(text: str, target: str) -> float:
    if not text or not target:
        return 0.0
    if text == target:
        return 1.0
    if len(target) >= 2 and target in text:
        return 0.95
    if len(text) >= 2 and text in target:
        return 0.93
    char_ratio = difflib.SequenceMatcher(None, text, target).ratio()
    py_ratio = difflib.SequenceMatcher(None, _py(text), _py(target)).ratio()
    return max(char_ratio, py_ratio * 0.95)


def _keys(raw: str) -> list[str]:
    """同一个药名的几种查表写法：原文 / 去标点 / 去剂型词。"""
    base = _PUNCT.sub("", _simplify(raw)).strip()
    out: list[str] = []
    for s in (base, _PUNCT.sub("", clean(base)).strip()):
        s = str(s or "").strip()
        if not s:
            continue
        for v in (s, _TAIL.sub("", s).strip()):
            v = v.strip().lower()
            if v and v not in out:
                out.append(v)
    return out


def _dialect_candidates(keys: list[str]) -> list[tuple[str, float, str]]:
    out: list[tuple[str, float, str]] = []
    for key in keys:
        for name, entries in _DIALECT.items():
            if key == name:
                for generic, score in entries:
                    out.append((generic, score, "粤语/口头药名对照表精确命中「%s」" % name))
                continue
            score = _pair_score(key, name)
            if score >= 0.82:
                for generic, base_score in entries:
                    out.append((generic, round(base_score * 0.9, 3),
                                "对照表近音匹配「%s」（%.2f）" % (name, score)))
    return out


def _normalize_candidates(keys: list[str]) -> list[tuple[str, float, str]]:
    out: list[tuple[str, float, str]] = []
    for row in match_many(keys[:3]):
        for cand in row.get("candidates") or []:
            generic = cand.get("generic")
            score = float(cand.get("score") or 0.0)
            if not generic or score < 0.5:
                continue
            out.append((generic, round(min(0.96, score * 0.97), 3),
                        "本地归一化：%s（%.2f）" % (cand.get("why") or row.get("why") or "相似度", score)))
    return out


def _merge(candidates: list[tuple[str, float, str]]) -> list[dict]:
    best: dict[str, dict] = {}
    for generic, score, why in candidates:
        cur = best.get(generic)
        if cur is None or score > cur["score"]:
            best[generic] = {"generic": generic, "score": round(float(score), 3), "why": why}
    return sorted(best.values(), key=lambda c: -c["score"])


def _needs_llm(cands: list[dict]) -> bool:
    """候选不足或分数太低才联网；高置信度的单一精确命中不必浪费调用。"""
    if not cands:
        return True
    best = cands[0]["score"]
    if best < 0.75:
        return True
    return len(cands) < 2 and best < 0.9


def _parse_json(text: str):
    raw = str(text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    try:
        return json.loads(raw)
    except Exception:
        pass
    match = re.search(r"\{.*\}|\[.*\]", raw, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


def _llm_candidates(needing: list[str], counter: dict) -> dict[str, list[tuple[str, float, str]]]:
    """候选不足时调模型补候选；不可用 / 报错 / 解析失败都安静回退。"""
    try:
        status = llm.status() or {}
    except Exception:
        return {}
    if not status.get("available"):
        return {}

    prompt = (
        "把下面这些药名（可能是繁体字、粤语或港台口语、错别字、谐音）映射成中国大陆标准的通用药名候选。\n"
        "待识别：%s\n\n"
        "只输出如下 JSON（不要解释）：\n"
        '{"items":[{"input":"原输入","simplified":"简体写法",'
        '"candidates":[{"generic":"标准通用名","score":0.0}],"reason":"一句话依据"}]}\n'
        "规则：每个 input 给 1~3 个候选，按把握从大到小；generic 必须是中国大陆药典里的"
        "药品通用名（如 复方氢氧化铝、维U颠茄铝），不要原样重复输入里的商品名/口语名；"
        "score 是 0.5 到 0.95 的小数；完全没把握就返回空 candidates。"
    ) % "、".join(needing)

    try:
        text = llm.chat([{"role": "user", "content": prompt}], system=_SYS_PROMPT,
                        timeout=45, max_tokens=900)
    except Exception:
        return {}
    counter["calls"] += 1

    data = _parse_json(text)
    raw_items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        return {}

    out: dict[str, list[tuple[str, float, str]]] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        raw_input = str(item.get("input") or item.get("name") or "").strip()
        target = ""
        if raw_input in needing:
            target = raw_input
        else:
            for need in needing:
                if raw_input and (raw_input in need or need in raw_input):
                    target = need
                    break
        if not target:
            continue
        for cand in item.get("candidates") or []:
            if not isinstance(cand, dict):
                continue
            generic = str(cand.get("generic") or cand.get("name") or "").strip()
            if not generic:
                continue
            # 模型有时把原输入原样当候选返回，这种「候选」没有信息量，丢弃
            if generic == target or _pair_score(generic, target) >= 0.99:
                continue
            try:
                score = float(cand.get("score") or 0.7)
            except (TypeError, ValueError):
                score = 0.7
            score = max(0.3, min(0.95, round(score, 3)))
            out.setdefault(target, []).append((generic, score, "模型识别：%s" % generic))
    return out


def _item(raw: str, candidates: list[tuple[str, float, str]]) -> dict:
    merged = _merge(candidates)[:_MAX_CANDIDATES]
    top = merged[0]["score"] if merged else 0.0
    second = merged[1]["score"] if len(merged) > 1 else 0.0
    standard = None
    if merged and top >= 0.85 and merged[0]["generic"] in kb.BY_GENERIC:
        standard = merged[0]["generic"]
    needs_confirm = bool(
        standard is None or top < 0.9 or (second > 0 and top - second < 0.05)
    )
    return {
        "input": raw,
        "simplified": _simplify(raw),
        "standard": standard,
        "candidates": [{"generic": c["generic"], "score": c["score"]} for c in merged],
        "needs_confirm": needs_confirm,
    }


def _run_names(args: dict) -> dict:
    counter = {"calls": 0}
    names = args.get("names")
    if not isinstance(names, list):
        names = [names] if names not in (None, "") else []
    values = [str(n).strip() for n in names if str(n or "").strip()]
    if not values:
        return {"ok": False, "items": [], "llm_calls": 0, "summary": "未提供药名，无法识别"}

    local: dict[str, list[tuple[str, float, str]]] = {}
    for raw in values:
        keys = _keys(raw)
        candidates = _dialect_candidates(keys) + _normalize_candidates(keys)
        local[raw] = candidates

    needing = list(values) if _eager() else [raw for raw in values if _needs_llm(_merge(local[raw]))]
    if needing:
        for raw, extra in _llm_candidates(needing, counter).items():
            local.setdefault(raw, []).extend(extra)

    items = [_item(raw, local[raw]) for raw in values]
    resolved = sum(1 for it in items if it["standard"])
    confirm = sum(1 for it in items if it["needs_confirm"])

    parts = ["识别 %d/%d 个药名" % (resolved, len(items)), "需人工确认 %d 个" % confirm]
    if counter["calls"]:
        parts.append("AI 调用 %d 次" % counter["calls"])
    elif needing:
        parts.append("模型不可用，已用本地方言表兜底")
    return {"ok": True, "items": items, "llm_calls": counter["calls"],
            "summary": "；".join(parts)}


def register(skill):
    @skill("dialect_fuzzy",
           "把繁体字/粤语口语/错别字/谐音的药名映射成标准通用名候选（离线走内置对照表与拼音"
           "近似，候选不足时才调模型），低置信度标 needs_confirm 交用户确认",
           {"type": "object", "properties": {"names": {"type": "array"}},
            "required": ["names"]})
    def _run(args: dict) -> dict:
        try:
            return _run_names(args or {})
        except Exception as exc:  # 技能失败不能拖垮规划循环
            return {"ok": False, "items": [], "llm_calls": 0,
                    "summary": "药名识别失败（%s），已回退空结果" % type(exc).__name__}
    return ["dialect_fuzzy"]
