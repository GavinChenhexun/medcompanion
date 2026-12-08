# -*- coding: utf-8 -*-
"""过敏源模糊识别（allergy_fuzzy）：错字 / 口语 / 繁体 → 标准药名或药物类别，再与在吃药的药联动命中。

三层结构（离线也能用，只有认不出时才真的联网）：
  1) 本地层：to_simplified（繁体→简体，含常见异体字补丁）→ clean → normalize / match_many，
     再叠加内置「过敏源类别表」（青霉素/头孢/磺胺/四环素/喹诺酮/大环内酯/氨基糖苷/他汀/
     ACEI/ARB/胰岛素/磺脲/NSAIDs/阿司匹林/对乙酰氨基酚…）做字形 + 拼音 + 包含度近似匹配。
     老人常说的「四環四」「青黴素类」「阿司匹林过敏」在本地层就会被认成标准名称。
  2) 模型层：本地匹配不到、或最佳置信度 < 0.75 时，调用 medsvc.llm.chat，要求模型只输出 JSON
     （标准药名/类别 + 药理类别 + 同类药 + 置信度）。JSON 解析失败自动回退本地结果，绝不抛异常。
  3) 命中层：每个标准过敏源按「同名药 / 同药理类别 / 药名类别词尾 / 主成分」逐条比对药单，
     支持类别过敏 → 同类药全部命中（青霉素过敏 → 阿莫西林命中；四环素类过敏 → 米诺环素命中）。
     与过敏源存在交叉过敏的组（如青霉素 × 头孢）记为 medium，只提示核对，不下停药结论。

llm_calls 是本次真实 llm.chat 成功次数（离线恒为 0），供界面显示「AI 调用 N 次」。
本技能只输出事实与提示，临床判断仍由 engine 的规则给出。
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
from medsvc.normalize import clean, dialect_key, match_many, normalize, to_simplified

# normalize.TRAD_MAP 之外的常用繁体/异体字（药名与口语里高频出现）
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

_NOISE = re.compile(r"(药物过敏史|药物过敏|过敏史|过敏反应|过敏|過敏反應|過敏|反應|反应)$")
_PUNCT = re.compile(r"[\s\u3000、，,。.;；:：/|·\-—–_（）()\[\]【】「」\"'“”‘’]+")
_CLASS_TAIL = re.compile(r"(类|類)$")

_MAX_SUGGESTIONS = 6

# 药理类别 → 中文说法（用于命中提示，未收录的直接显示原 group）
_GROUP_CN = {
    "penicillin": "青霉素类（β-内酰胺）",
    "cephalosporin": "头孢菌素类",
    "sulfonamide": "磺胺类",
    "macrolide": "大环内酯类",
    "fluoroquinolone": "喹诺酮类",
    "aminoglycoside": "氨基糖苷类",
    "tetracycline": "四环素类",
    "四环素类": "四环素类",
    "insulin": "胰岛素类",
    "statin": "他汀类",
    "ACEI": "ACEI（普利类）",
    "ARB": "ARB（沙坦类）",
    "SU": "磺脲类",
    "NSAID": "NSAIDs（非甾体抗炎药）",
    "antiplatelet": "抗血小板药",
    "analgesic": "解热镇痛药",
    "biguanide": "双胍类",
    "anticoagulant": "抗凝药",
    "contrast": "含碘造影剂",
}

# 内置过敏源知识：standard 是标准药名/类别名；aliases 是老人口语、错字、繁体与缩写
_CONCEPTS: list[dict] = [
    {
        "standard": "青霉素", "kind": "class", "groups": ["penicillin"],
        "aliases": ["青霉素类", "青霉", "苄青霉素", "青霉素g", "盘尼西林", "配尼西林"],
        "members": ["阿莫西林", "氨苄西林", "哌拉西林", "青霉素"],
        "suffixes": ["西林"], "prefixes": [],
        "cross_groups": ["cephalosporin"],
        "label": "青霉素类（β-内酰胺）",
        "note": "同类药原则上应避免；头孢类需按侧链结构评估交叉过敏",
    },
    {
        "standard": "头孢", "kind": "class", "groups": ["cephalosporin"],
        "aliases": ["头孢类", "头孢菌素", "头孢菌素类", "先锋类", "头饱", "头胞"],
        "members": ["头孢呋辛", "头孢克肟", "头孢曲松", "头孢唑林"],
        "suffixes": [], "prefixes": ["头孢"],
        "cross_groups": ["penicillin"],
        "label": "头孢菌素类",
        "note": "与青霉素交叉过敏比例低，但速发型反应者应避免",
    },
    {
        "standard": "磺胺", "kind": "class", "groups": ["sulfonamide"],
        "aliases": ["磺胺类", "磺胺药", "磺胺类药", "磺安", "黄安"],
        "members": ["复方磺胺甲噁唑", "磺胺甲噁唑", "柳氮磺吡啶"],
        "suffixes": ["磺胺"], "prefixes": ["磺胺"],
        "ingredients": ["磺胺甲噁唑"],
        "cross_groups": [],
        "label": "磺胺类",
        "note": "磺胺类抗菌药之间交叉过敏明确",
    },
    {
        "standard": "四环素", "kind": "class", "groups": ["四环素类", "tetracycline"],
        "aliases": ["四环素类", "四环霉素", "四圜素", "四还素"],
        "members": ["米诺环素", "多西环素", "土霉素", "四环素"],
        "suffixes": ["环素"], "prefixes": [],
        "cross_groups": [],
        "label": "四环素类",
        "note": "四环素类之间存在类效应，通常应整类避开",
    },
    {
        "standard": "喹诺酮", "kind": "class", "groups": ["fluoroquinolone"],
        "aliases": ["喹诺酮类", "氟喹诺酮", "氟喹诺酮类", "奎诺酮", "沙星类"],
        "members": ["左氧氟沙星", "环丙沙星", "莫西沙星"],
        "suffixes": ["沙星"], "prefixes": [],
        "cross_groups": [],
        "label": "喹诺酮类",
        "note": "同类药共用不良反应谱，过敏后通常整类避开",
    },
    {
        "standard": "大环内酯", "kind": "class", "groups": ["macrolide"],
        "aliases": ["大环内酯类", "大环内脂类", "红霉素类"],
        "members": ["阿奇霉素", "克拉霉素", "红霉素"],
        "suffixes": ["霉素"], "prefixes": [],
        "cross_groups": [],
        "label": "大环内酯类",
        "note": "红霉素、阿奇霉素、克拉霉素之间交叉过敏少见但需留意",
    },
    {
        "standard": "氨基糖苷", "kind": "class", "groups": ["aminoglycoside"],
        "aliases": ["氨基糖苷类", "氨基糖甙类", "氨基苷类"],
        "members": ["阿米卡星", "庆大霉素", "依替米星"],
        "suffixes": ["米星", "卡星"], "prefixes": [],
        "cross_groups": [],
        "label": "氨基糖苷类",
        "note": "同类药存在交叉过敏，且有耳/肾毒性，老年人尤需核对",
    },
    {
        "standard": "阿司匹林", "kind": "drug", "groups": ["NSAID"],
        "aliases": ["阿斯匹林", "阿司匹灵", "拜阿司匹灵", "乙酰水杨酸", "阿士匹林"],
        "members": ["阿司匹林"],
        "suffixes": [], "prefixes": [],
        "cross_groups": [],
        "label": "NSAIDs（非甾体抗炎药）",
        "note": "阿司匹林哮喘（AERD）对全部 NSAIDs 存在类效应",
    },
    {
        "standard": "布洛芬", "kind": "drug", "groups": ["NSAID"],
        "aliases": ["芬必得", "诺福丁", "布洛分", "布络芬"],
        "members": ["布洛芬"],
        "suffixes": [], "prefixes": [],
        "cross_groups": [],
        "label": "NSAIDs（非甾体抗炎药）",
        "note": "与阿司匹林同属 NSAIDs，存在类效应",
    },
    {
        "standard": "对乙酰氨基酚", "kind": "drug", "groups": ["analgesic"],
        "aliases": ["扑热息痛", "扑热息疼", "必理通", "必理痛", "泰诺林", "普拿疼", "醋氨酚"],
        "members": ["对乙酰氨基酚"],
        "suffixes": [], "prefixes": [],
        "cross_groups": [],
        "label": "解热镇痛药",
        "note": "多个感冒药含此成分，注意叠加超量伤肝",
    },
    {
        "standard": "二甲双胍", "kind": "drug", "groups": ["biguanide"],
        "aliases": ["格华止", "盐酸二甲双胍", "美迪康", "二甲双瓜"],
        "members": ["二甲双胍"],
        "suffixes": [], "prefixes": [],
        "cross_groups": [],
        "label": "双胍类",
        "note": "罕见乳酸酸中毒风险，肾功能不全时尤需注意",
    },
    {
        "standard": "胰岛素", "kind": "class", "groups": ["insulin"],
        "aliases": ["胰岛素类", "胰岛素针", "打胰岛素", "降糖针", "胰島素"],
        "members": ["甘精胰岛素", "门冬胰岛素"],
        "suffixes": ["胰岛素"], "prefixes": [],
        "cross_groups": [],
        "label": "胰岛素类",
        "note": "不同胰岛素制剂之间交叉过敏罕见但需核对辅料",
    },
    {
        "standard": "磺脲", "kind": "class", "groups": ["SU"],
        "aliases": ["磺脲类", "磺酰脲类", "磺尿类", "格列类"],
        "members": ["格列美脲", "格列齐特", "格列本脲", "格列喹酮"],
        "suffixes": [], "prefixes": ["格列"],
        "cross_groups": [],
        "label": "磺脲类",
        "note": "低血糖风险较高，老年人尤需谨慎",
    },
    {
        "standard": "他汀", "kind": "class", "groups": ["statin"],
        "aliases": ["他汀类", "他汀药", "斯他汀"],
        "members": ["阿托伐他汀", "瑞舒伐他汀", "辛伐他汀"],
        "suffixes": ["他汀"], "prefixes": [],
        "cross_groups": [],
        "label": "他汀类",
        "note": "肌痛/肌病耐受不良时可换药、减量或隔日服",
    },
    {
        "standard": "ACEI", "kind": "class", "groups": ["ACEI"],
        "aliases": ["ACEI类", "普利类", "血管紧张素转换酶抑制剂", "干咳"],
        "members": ["培哚普利", "依那普利", "贝那普利", "卡托普利"],
        "suffixes": ["普利"], "prefixes": [],
        "cross_groups": ["ARB"],
        "label": "ACEI（普利类）",
        "note": "干咳为类效应，换用 ARB 通常可缓解",
    },
    {
        "standard": "ARB", "kind": "class", "groups": ["ARB"],
        "aliases": ["ARB类", "沙坦类", "血管紧张素受体拮抗剂"],
        "members": ["缬沙坦", "厄贝沙坦", "氯沙坦", "奥美沙坦"],
        "suffixes": ["沙坦"], "prefixes": [],
        "cross_groups": ["ACEI"],
        "label": "ARB（沙坦类）",
        "note": "与 ACEI 作用机制相近，换药需医生评估",
    },
    {
        "standard": "别嘌醇", "kind": "drug", "groups": ["antigout"],
        "aliases": ["别嘌呤醇", "别漂醇"],
        "members": ["别嘌醇"],
        "suffixes": [], "prefixes": [],
        "cross_groups": [],
        "label": "降尿酸药",
        "note": "可致严重皮肤过敏（SJS/TEN），有过敏史者需避开",
    },
    {
        "standard": "造影剂", "kind": "class", "groups": ["contrast"],
        "aliases": ["碘造影剂", "含碘造影剂", "增强ct造影剂", "碘剂"],
        "members": [],
        "suffixes": [], "prefixes": [],
        "cross_groups": [],
        "label": "含碘造影剂",
        "note": "与药物过敏无直接类效应，但既往造影剂反应者需预处理",
    },
]

_CONCEPT_BY_STANDARD = {c["standard"]: c for c in _CONCEPTS}

_SYS_PROMPT = "你是药物过敏史标准化助手。只输出 JSON，不要解释，不要 Markdown 代码块。"


# ------------------------------------------------------------------ 小工具
def _simplify(text: str) -> str:
    """繁体/异体 → 简体（normalize 的映射 + 本文件的补丁）。"""
    return to_simplified(str(text or "")).translate(_TRAD_EXTRA)


def _py(text: str) -> str:
    return dialect_key("".join(lazy_pinyin(str(text or ""))))


def _punct(text: str) -> str:
    return _PUNCT.sub("", str(text or ""))


def _variants(raw: str) -> list[str]:
    """同一句口头过敏源的几种写法：原文 / 去剂型 / 去标点 / 去「过敏」字样。"""
    base = _simplify(raw).strip()
    out: list[str] = []
    for s in (base, clean(base), _punct(clean(base)), _punct(base)):
        s = str(s or "").strip()
        if not s:
            continue
        for v in (s, _NOISE.sub("", s).strip(), _CLASS_TAIL.sub("", s).strip()):
            v = v.strip()
            if v and v not in out:
                out.append(v)
    return out


def _pair_score(text: str, target: str) -> float:
    """字形 + 拼音 + 包含度综合相似度，返回 0~1。"""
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


def _confidence(score: float) -> float:
    if score >= 0.999:
        return 0.97
    if score >= 0.93:
        return 0.93
    return round(min(0.9, score * 0.95), 3)


def _parse_json(text: str):
    """模型返回的容错解析：去 ``` 包裹，再抽取第一个 JSON 对象/数组。"""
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


def _concept_record(typed: str, concept: dict, score: float, target: str) -> dict:
    if score >= 0.999:
        reason = "内置过敏源表精确命中「%s」" % target
    elif score >= 0.9:
        reason = "内置过敏源表包含匹配「%s」" % target
    else:
        reason = "内置过敏源表与「%s」字形/拼音近似（%.2f）" % (target, score)
    return {
        "typed": typed, "standard": concept["standard"], "kind": concept["kind"],
        "confidence": _confidence(score), "reason": reason,
        "groups": list(concept.get("groups") or []),
        "members": list(concept.get("members") or []),
        "suffixes": list(concept.get("suffixes") or []),
        "prefixes": list(concept.get("prefixes") or []),
        "ingredients": list(concept.get("ingredients") or []),
        "cross_groups": list(concept.get("cross_groups") or []),
        "label": concept.get("label") or concept["standard"],
    }


def _local_records(typed: str) -> list[dict]:
    """本地层：内置过敏源类别表 + 药名归一化（含别名/拼音/繁体）。"""
    records: list[dict] = []
    variants = _variants(typed)

    for variant in variants:
        for concept in _CONCEPTS:
            best, target = 0.0, ""
            for name in [concept["standard"], *concept.get("aliases", [])]:
                score = _pair_score(variant, name)
                if score > best:
                    best, target = score, name
            if best >= 0.62:
                records.append(_concept_record(typed, concept, best, target))

    rows = match_many(variants[:3])
    for row in rows:
        for cand in row.get("candidates") or []:
            generic = cand.get("generic")
            score = float(cand.get("score") or 0.0)
            if not generic or generic not in kb.BY_GENERIC or score < 0.55:
                continue
            drug = kb.BY_GENERIC.get(generic) or {}
            group = str(drug.get("group") or "")
            why = cand.get("why") or row.get("why") or "相似度匹配"
            records.append({
                "typed": typed, "standard": generic, "kind": "drug",
                "confidence": round(min(0.96, score * 0.97), 3),
                "reason": "本地药名归一化：%s（%.2f）" % (why, score),
                "groups": [group] if group else [],
                "members": [generic],
                "suffixes": [], "prefixes": [],
                "ingredients": [str(x) for x in (drug.get("ingredients") or [])],
                "cross_groups": [],
                "label": _GROUP_CN.get(group, group or generic),
            })
    return records


def _dedupe(records: list[dict]) -> list[dict]:
    best: dict[str, dict] = {}
    for rec in records:
        cur = best.get(rec["standard"])
        if cur is None or rec["confidence"] > cur["confidence"] + 1e-9:
            best[rec["standard"]] = rec
    return sorted(best.values(), key=lambda r: -r["confidence"])


def _attach_typed(typed: str, needing: list[str]) -> str:
    typed = str(typed or "").strip()
    if typed in needing:
        return typed
    if typed:
        for need in needing:
            if typed in need or need in typed:
                return need
    return needing[0] if needing else typed


def _llm_records(needing: list[str], meds_hint: str, counter: dict) -> list[dict]:
    """识别不了时真的调模型；不可用 / 报错 / 解析失败都安静回退。"""
    try:
        status = llm.status() or {}
    except Exception:
        return []
    if not status.get("available"):
        return []

    prompt = (
        "把下面这些老年人/家属口述的过敏源（可能有错字、粤语或闽南语口语、繁体字）"
        "标准化成「标准药名」或「药物类别」，并与用药清单对照。\n"
        "待识别：%s\n"
        "正在服用的药：%s\n\n"
        "只输出如下 JSON（不要解释）：\n"
        '{"items":[{"typed":"原输入","standard":"标准药名或类别名","kind":"drug 或 class",'
        '"group":"英文药理类别，如 penicillin/NSAID/tetracycline，不确定填空字符串",'
        '"members":["同类别下可能的药名"],"confidence":0.0,"reason":"一句话依据"}]}\n'
        "规则：standard 用简体中文标准药名；kind 只能是 drug 或 class；"
        "confidence 是 0 到 1 的小数；完全无法判断时 standard 填空字符串、confidence 填 0.2。"
    ) % ("、".join(needing), meds_hint or "（未提供）")

    try:
        text = llm.chat([{"role": "user", "content": prompt}], system=_SYS_PROMPT,
                        timeout=45, max_tokens=900)
    except Exception:
        return []
    counter["calls"] += 1  # 只有 llm.chat 真的成功才计数

    data = _parse_json(text)
    raw_items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        return []

    records: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        standard = str(item.get("standard") or item.get("标准") or item.get("name") or "").strip()
        if not standard or standard.lower() in ("none", "null", "未知", "不确定"):
            continue
        typed = _attach_typed(item.get("typed") or item.get("input") or "", needing)
        kind_raw = str(item.get("kind") or item.get("类别") or "").strip().lower()
        kind = "class" if kind_raw in ("class", "类别", "类", "药物类别", "group") else "drug"
        try:
            confidence = float(item.get("confidence") or 0.7)
        except (TypeError, ValueError):
            confidence = 0.7
        confidence = max(0.3, min(0.95, round(confidence, 3)))
        members = [str(x).strip() for x in (item.get("members") or item.get("同类药") or [])
                   if str(x).strip()]
        group = str(item.get("group") or item.get("药理类别") or "").strip()
        reason = str(item.get("reason") or item.get("依据") or "模型识别").strip()[:80]
        if standard in kb.BY_GENERIC:
            drug = kb.BY_GENERIC[standard]
            groups = [str(drug.get("group") or "")] if drug.get("group") else []
            if group:
                groups.append(group)
            label = _GROUP_CN.get(groups[0], groups[0]) if groups else standard
            ingredients = [str(x) for x in (drug.get("ingredients") or [])]
            members = sorted(set(members + [standard]))
        else:
            groups = [group] if group else []
            label = _GROUP_CN.get(group, group or standard)
            ingredients = []
            members = sorted(set(members + ([standard] if kind == "drug" else [])))
        records.append({
            "typed": typed, "standard": standard, "kind": kind, "confidence": confidence,
            "reason": "模型识别：%s" % reason,
            "groups": groups, "members": members,
            "suffixes": [], "prefixes": [], "ingredients": ingredients,
            "cross_groups": [], "label": label,
        })
    return records


# ------------------------------------------------------------------ 命中层
def _med_entries(meds) -> list[dict]:
    entries: list[dict] = []
    for raw in meds or []:
        if isinstance(raw, dict):
            generic = str(raw.get("generic") or "").strip()
            text = str(raw.get("raw") or generic).strip()
        else:
            generic = ""
            text = str(raw).strip()
        if not generic and text:
            try:
                generic = normalize(text).get("generic") or ""
            except Exception:
                generic = ""
        drug = kb.BY_GENERIC.get(generic) or {}
        ingredients = [str(x) for x in (drug.get("ingredients") or [])]
        # 药不在本地药库时，用 clean 去掉剂量/频次/剂型，留下干净药名做词尾与相似度判断
        drug_name = generic or clean(text) or text
        # 身份比对只看通用名/干净药名；主成分单独走成分命中分支，措辞更准确
        names = [n for n in [generic, drug_name] if n]
        group = str(drug.get("group") or "")
        entries.append({
            "drug": drug_name, "generic": generic, "group": group,
            "ingredients": ingredients, "names": names, "raw": text,
        })
    return entries


def _name_hit(target: str, names: list[str]) -> bool:
    if not target:
        return False
    for name in names:
        if not name:
            continue
        if target == name:
            return True
        if len(target) >= 3 and target in name:
            return True
    return False


def _ingredient_hit(target: str, ingredients: list[str]) -> str:
    if not target:
        return ""
    for ing in ingredients:
        if not ing:
            continue
        if target == ing:
            return ing
        if len(target) >= 2 and (target in ing or ing in target):
            return ing
    return ""


def _match_med(rec: dict, med: dict) -> dict | None:
    allergy = rec["standard"]
    label = rec.get("label") or allergy
    drug = med["drug"]

    # 1) 药单里的药就是过敏源本身 / 同类具体药
    targets = [allergy, *rec.get("members", [])]
    for target in targets:
        if _name_hit(target, med["names"]):
            same = target == allergy
            ingredient = allergy if not same else target
            message = ("药单里的 %s 就是过敏源「%s」" % (drug, allergy) if same else
                       "药单里的 %s 属过敏源「%s」的同类具体药，应一并避开" % (drug, allergy))
            return {"allergy": allergy, "drug": drug, "ingredient": ingredient,
                    "level": "high", "message": message}

    # 2) 药理类别相同 → 同类药全部命中
    group = str(med.get("group") or "")
    matched_groups = [g for g in rec.get("groups", []) if group and g == group]
    if matched_groups:
        matched = matched_groups[0]
        group_label = _GROUP_CN.get(matched, label)
        return {"allergy": allergy, "drug": drug, "ingredient": allergy, "level": "high",
                "message": "对「%s」过敏；%s 与它同属%s，同类过敏原则上应避免"
                           % (allergy, drug, group_label)}

    # 3) 药名类别词尾/前缀（药不在本地药库时也能判断，如米诺环素→四环素类）
    for suffix in rec.get("suffixes", []):
        if suffix and len(suffix) >= 2 and str(med["drug"]).endswith(suffix):
            return {"allergy": allergy, "drug": drug, "ingredient": allergy, "level": "high",
                    "message": "%s 属%s（词尾「%s」），对「%s」过敏时应避开同类药"
                               % (drug, label, suffix, allergy)}
    for prefix in rec.get("prefixes", []):
        if prefix and len(prefix) >= 2 and str(med["drug"]).startswith(prefix):
            return {"allergy": allergy, "drug": drug, "ingredient": allergy, "level": "high",
                    "message": "%s 以「%s」开头，属%s；对「%s」过敏时应避开同类药"
                               % (drug, prefix, label, allergy)}

    # 4) 主成分级命中（复方药里的成分）
    for target in [*rec.get("ingredients", []), *rec.get("members", []), allergy]:
        matched = _ingredient_hit(target, med["ingredients"])
        if matched:
            return {"allergy": allergy, "drug": drug, "ingredient": matched, "level": "high",
                    "message": "%s 含主成分「%s」，与过敏史「%s」相符" % (drug, matched, allergy)}

    # 5) 交叉过敏（青霉素 × 头孢）→ 只提示核对
    if group and group in rec.get("cross_groups", []):
        return {"allergy": allergy, "drug": drug, "ingredient": group, "level": "medium",
                "message": "与「%s」存在交叉过敏可能（%s），需医生按既往反应类型评估"
                           % (allergy, _GROUP_CN.get(group, group))}

    # 6) 药名高度相似 → 提示核对
    if med["drug"] and _pair_score(str(med["drug"]), allergy) >= 0.85:
        return {"allergy": allergy, "drug": drug, "ingredient": allergy, "level": "medium",
                "message": "药名与过敏源「%s」高度相似，建议核对确认" % allergy}
    return None


def _hit_level_rank(hit: dict) -> int:
    return 0 if hit["level"] == "high" else 1


def _identify(args: dict) -> dict:
    counter = {"calls": 0}
    allergies = args.get("allergies")
    if not isinstance(allergies, list):
        allergies = [allergies] if allergies not in (None, "") else []
    typed_list = [str(a).strip() for a in allergies if str(a or "").strip()]
    meds = args.get("meds") if isinstance(args.get("meds"), list) else []
    med_entries = _med_entries(meds)
    meds_hint = "、".join(m["drug"] for m in med_entries[:12] if m["drug"])

    if not typed_list:
        return {"ok": False, "suggestions": [], "hits": [], "llm_calls": 0,
                "summary": "未提供过敏源，无法做模糊识别"}

    per_typed: dict[str, list[dict]] = {}
    for typed in typed_list:
        per_typed[typed] = _local_records(typed)

    needing: list[str] = []
    for typed in typed_list:
        records = _dedupe(per_typed[typed])
        # 急进模式：即使本地有结果也让模型复核一遍，拿更标准的药名/类别
        if _eager() or not records or records[0]["confidence"] < 0.75:
            needing.append(typed)
    if needing:
        for rec in _llm_records(needing, meds_hint, counter):
            typed = _attach_typed(rec.get("typed"), needing)
            per_typed.setdefault(typed, []).append(rec)

    best_by_typed: dict[str, dict] = {}
    for typed in typed_list:
        records = _dedupe(per_typed.get(typed) or [])
        if records:
            best_by_typed[typed] = records[0]

    hits: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for typed in typed_list:
        rec = best_by_typed.get(typed)
        # 置信度太低的猜测只当候选给人看，不用来下命中结论，避免误报
        if not rec or rec["confidence"] < 0.7:
            continue
        for med in med_entries:
            hit = _match_med(rec, med)
            if not hit:
                continue
            key = (hit["allergy"], hit["drug"])
            if key in seen:
                continue
            seen.add(key)
            hits.append(hit)
    hits.sort(key=lambda h: (_hit_level_rank(h), h["allergy"], h["drug"]))

    # 每个输入先给一条最可信的，再用其余高置信候选补位，避免同一输入刷屏
    ordered: list[dict] = list(best_by_typed.values())
    extras: list[dict] = []
    for typed in typed_list:
        extras.extend(_dedupe(per_typed.get(typed) or [])[1:])
    ordered.extend(sorted(extras, key=lambda r: -r["confidence"]))

    picked: list[dict] = []
    seen_std: set[str] = set()
    primary_count = len(best_by_typed)
    # 类别名已命中时，不再把「该类下的具体药名」当成另一条建议，避免误导
    blocked: set[str] = set()
    for rec in ordered[:primary_count]:
        if rec.get("kind") == "class":
            blocked.update(rec.get("members") or [])
    for index, rec in enumerate(ordered):
        if len(picked) >= _MAX_SUGGESTIONS:
            break
        if index >= primary_count and (rec["confidence"] < 0.8 or rec["standard"] in blocked):
            continue
        if rec["standard"] in seen_std:
            continue
        seen_std.add(rec["standard"])
        picked.append(rec)
    suggestions = [
        {"typed": r["typed"], "standard": r["standard"], "kind": r["kind"],
         "confidence": r["confidence"], "reason": r["reason"]}
        for r in picked
    ]

    unresolved = [t for t in typed_list
                  if t not in best_by_typed or best_by_typed[t]["confidence"] < 0.75]
    n_high = sum(1 for h in hits if h["level"] == "high")
    parts = ["识别标准过敏源 %d/%d 个" % (len(typed_list) - len(unresolved), len(typed_list))]
    if unresolved:
        parts.append("%d 个未识别（%s）需人工补录"
                     % (len(unresolved), "、".join(unresolved[:3])))
    if counter["calls"]:
        parts.append("AI 调用 %d 次" % counter["calls"])
    elif needing:
        parts.append("模型不可用，已用本地规则兜底")
    if hits:
        parts.append("药单命中 %d 处（高危 %d）" % (len(hits), n_high))
    else:
        parts.append("药单未命中同类药物")

    return {"ok": bool(suggestions or hits), "suggestions": suggestions, "hits": hits,
            "llm_calls": counter["calls"], "summary": "；".join(parts)}


def register(skill):
    @skill("allergy_fuzzy",
           "把老人/家属口述的过敏源（错字、口语、繁体）模糊识别成标准药名或药物类别，"
           "再与在吃的药按同类药和主成分联动命中；离线走本地规则，认不出时才调模型",
           {"type": "object",
            "properties": {"allergies": {"type": "array"}, "meds": {"type": "array"}},
            "required": ["allergies"]})
    def _run(args: dict) -> dict:
        try:
            return _identify(args or {})
        except Exception as exc:  # 技能失败不能拖垮规划循环
            return {"ok": False, "suggestions": [], "hits": [], "llm_calls": 0,
                    "summary": "过敏源识别失败（%s），已回退空结果" % type(exc).__name__}
    return ["allergy_fuzzy"]
