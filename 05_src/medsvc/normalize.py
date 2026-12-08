# -*- coding: utf-8 -*-
"""药名归一化：面向「老人/家属口中的药名」做容错识别。

四层匹配（命中即返回，并给出理由与置信度）：
  1) 名称/别名精确      —— 「络活喜」「拜阿司匹灵」
  2) 俗名与口头名        —— 「降压0号」「消炎痛」「拜糖平」
  3) 形近字/同音字归一    —— 「拜糖平 → 拜唐苹」「氯/绿」「唑/坐」
  4) 拼音一致 / 包含 / 编辑距离 —— 「安氯地平」「阿斯美胶囊」
置信度低于 0.9 或前两名接近时，标记 needs_confirm，交给界面让用户点选，不擅自决定。
"""
from __future__ import annotations

import difflib
import json
import re
from functools import lru_cache
from pathlib import Path

from pypinyin import lazy_pinyin

from . import kb

COLLOQUIAL: dict[str, str] = json.loads(
    (Path(__file__).parent / "kb" / "colloquial.json").read_text(encoding="utf-8-sig")
)["entries"]

HOMOPHONE = str.maketrans({
    "坐": "唑", "秦": "嗪", "塞": "噻", "绿": "氯", "派": "哌",
    "糖": "唐", "苄": "卞", "醣": "唐",
})

_PKG = re.compile(r"[（(][^）)]*[）)]")
_DOSE = re.compile(r"\d+(?:\.\d+)?\s*(?:mg|g|ml|μg|ug|iu|u|片|粒|袋|支|丸|滴|喷|揿)", re.I)
_FREQ = re.compile(r"(?:qd|bid|tid|qid|qod|qhs|qn|qm|qw|q\d+h|hs|prn|sos|po|iv|im|sc|"
                   r"每日|每晚|每天|睡前|口服|含服|顿服|早晚|饭前|饭后|"
                   r"进食时|随餐|餐中|与食物同服|餐后服|餐前服|空腹|晨服|早上服)", re.I)
_SUFFIX = re.compile(r"(胶囊|缓释片|控释片|肠溶片|分散片|咀嚼片|含片|注射液|口服液|颗粒|滴丸|软胶囊|片|丸)$")


def _homophone(s: str) -> str:
    return s.translate(HOMOPHONE)


@lru_cache(maxsize=8192)
def _pinyin(s: str) -> str:
    return "".join(lazy_pinyin(s))


_ALIAS_NORM: dict[str, str] = {}
_ALIAS_PY: dict[str, str] = {}


def rebuild_index() -> None:
    """知识库热重载后重建别名/拼音索引。"""
    global _ALIAS_NORM, _ALIAS_PY, _COLLO_NORM, _COLLO_PY
    _ALIAS_NORM = {_homophone(a): g for a, g in kb.ALIAS.items()}
    _ALIAS_PY = {}
    for _a, _g in kb.ALIAS.items():
        _ALIAS_PY.setdefault(_pinyin(_a), _g)
    _COLLO_NORM = {_homophone(k): v for k, v in COLLOQUIAL.items()}
    _COLLO_PY = {}
    for _k, _v in COLLOQUIAL.items():
        _COLLO_PY.setdefault(_pinyin(_k), _v)


_ALIAS_NORM = {_homophone(a): g for a, g in kb.ALIAS.items()}
_ALIAS_PY: dict[str, str] = {}
for _a, _g in kb.ALIAS.items():
    _ALIAS_PY.setdefault(_pinyin(_a), _g)
_COLLO_NORM = {_homophone(k): v for k, v in COLLOQUIAL.items()}
_COLLO_PY: dict[str, str] = {}
for _k, _v in COLLOQUIAL.items():
    _COLLO_PY.setdefault(_pinyin(_k), _v)


TRAD_MAP = str.maketrans({
    "鹽": "盐", "羅": "罗", "爾": "尔", "諾": "诺", "貝": "贝", "雙": "双", "黴": "霉",
    "膽": "胆", "鈣": "钙", "維": "维", "靈": "灵", "靜": "静", "賽": "赛", "來": "来",
    "壓": "压", "臟": "脏", "腸": "肠", "藥": "药", "羥": "羟", "穩": "稳", "樂": "乐",
    "齊": "齐", "緩": "缓", "釋": "释", "膠": "胶", "漿": "浆", "顆": "颗", "劑": "剂",
    "濃": "浓", "縮": "缩", "錠": "锭", "腎": "肾", "魯": "鲁", "適": "适", "開": "开",
})


def to_simplified(text: str) -> str:
    """繁体/异体 → 简体（语音输入与港台用户常见）。"""
    return str(text or "").translate(TRAD_MAP)


def dialect_key(pinyin: str) -> str:
    """方言/口音容错：zh/z、ch/c、sh/s、n/l、in/ing、en/eng 视为同音。"""
    s = str(pinyin or "").lower()
    for a, b in (("zh", "z"), ("ch", "c"), ("sh", "s"), ("n", "l"),
                 ("ing", "in"), ("eng", "en")):
        s = s.replace(a, b)
    return s


def _strip(raw: str) -> str:
    s = (raw or "").strip()
    s = _PKG.sub("", s)
    s = _DOSE.sub("", s)
    s = _FREQ.sub("", s)
    s = re.sub(r"[或和、，,]", "", s)
    s = re.sub(r"\s+", "", s)
    return s.strip()


def clean(raw: str) -> str:
    return _SUFFIX.sub("", _strip(to_simplified(raw))).strip()


def _variants(raw: str) -> list[str]:
    full = _strip(raw)
    out = [full]
    stripped = _SUFFIX.sub("", full).strip()
    if stripped and stripped != full:
        out.append(stripped)
    return [v for v in out if v]


def _candidates(raw: str, topk: int = 3) -> list[dict]:
    variants = _variants(raw)
    if not variants:
        return []
    seen: dict[str, dict] = {}

    def push(generic, score, why):
        if not generic:
            return
        cur = seen.get(generic)
        if cur is None or score > cur["score"]:
            seen[generic] = {"generic": generic, "score": round(float(score), 3), "why": why}

    for v in variants:
        if v in kb.ALIAS:
            push(kb.ALIAS[v], 1.0, "名称/别名精确匹配")
        if v in COLLOQUIAL:
            push(COLLOQUIAL[v], 0.98, "俗名/口头名")
        hv = _homophone(v)
        if hv in _ALIAS_NORM:
            push(_ALIAS_NORM[hv], 0.95, "形近字/同音字归一")
        if hv in _COLLO_NORM:
            push(_COLLO_NORM[hv], 0.94, "俗名（形近字归一）")
        pv = _pinyin(v)
        if len(pv) >= 4:
            if pv in _ALIAS_PY:
                push(_ALIAS_PY[pv], 0.92, "拼音一致")
            if pv in _COLLO_PY:
                push(_COLLO_PY[pv], 0.9, "俗名（拼音一致）")

    base = variants[0]
    for a, g in kb.ALIAS.items():
        if len(a) >= 2 and (a in base or base in a):
            push(g, 0.88, "名称包含")
    scored = sorted(((difflib.SequenceMatcher(None, base, a).ratio(), g) for a, g in kb.ALIAS.items()),
                    reverse=True)
    for ratio, g in scored[:8]:
        if ratio >= 0.72:
            push(g, ratio * 0.85, "相似度匹配")

    out = sorted(seen.values(), key=lambda x: -x["score"])
    return out[:topk]


def normalize(raw: str, topk: int = 3) -> dict:
    cands = _candidates(raw, topk)
    c = clean(raw)
    if not cands:
        return {"raw": raw, "clean": c, "generic": None, "confidence": 0.0,
                "candidates": [], "detail": [], "why": "未识别", "via": "unresolved",
                "needs_confirm": True}
    best = cands[0]
    runner = cands[1]["score"] if len(cands) > 1 else 0.0
    needs = best["score"] < 0.9 or (runner > 0 and best["score"] - runner < 0.05)
    return {
        "raw": raw, "clean": c,
        "generic": best["generic"], "confidence": best["score"],
        "candidates": [(x["generic"], x["score"]) for x in cands],
        "detail": cands, "why": best["why"], "via": best["why"],
        "needs_confirm": bool(needs),
    }


def match_many(names: list[str]) -> list[dict]:
    out = []
    for raw in names or []:
        n = normalize(raw)
        out.append({
            "raw": raw, "generic": n["generic"], "confidence": n["confidence"],
            "why": n["why"], "needs_confirm": n["needs_confirm"],
            "candidates": [{"generic": g, "score": s,
                            "why": next((d["why"] for d in n.get("detail", []) if d["generic"] == g), "")}
                           for g, s in n["candidates"]],
        })
    return out


def components(generic: str) -> list[str]:
    drug = kb.BY_GENERIC.get(generic)
    if not drug:
        return [generic]
    out = [generic]
    for ing in drug.get("ingredients", []):
        mapped = kb.INGREDIENT_TO_GENERIC.get(ing, ing)
        if mapped not in out:
            out.append(mapped)
    return out


def groups_of_generic(generic: str) -> set[str]:
    drug = kb.BY_GENERIC.get(generic)
    return {drug["group"]} if drug else set()


def acb_of(generic: str) -> int:
    drug = kb.BY_GENERIC.get(generic)
    return int(drug.get("acb", 0)) if drug else 0