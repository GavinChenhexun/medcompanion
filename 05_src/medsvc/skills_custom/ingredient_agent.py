# -*- coding: utf-8 -*-
"""ingredient_agent：用大模型做主成分拆解，再做成分层面的重复 / 过敏 / 配伍风险检查。

与内置的 ingredient_profile 的分工：
  ingredient_profile  只读 kb 里人工标注的 ingredients 字段——库里没标注（复方感冒药、
                      中成药、外院商品名）就看不见，也不会告诉你成分之间为什么冲突；
  ingredient_agent    库里没有 ingredients、或者不是单一成分时，**真的调用**
                      medsvc.llm.chat，让模型拆主成分、说明每个成分的作用与成分层面风险；
                      模型必须返回 JSON（容错抽取第一个 {...}），解析失败自动回退规则结果。
                      两者结果合并后再做一次成分级碰撞检查（重复 / 过敏 / 总量）。

输出契约（任何情况下都返回 dict，不抛异常）：
  {"ok": True, "items": [...], "duplicates": [...], "allergy_hits": [...],
   "warnings": [...], "llm_calls": N, "summary": "..."}

无密钥（llm.status()["available"] 为 False）或模型调用失败时自动降级：只用静态库，
llm_calls=0，结果结构不变。
"""
from __future__ import annotations

import re

from medsvc import kb, llm

import os as _os


def _eager() -> bool:
    """默认急进：能调模型就调（ANXIN_LLM_EAGER=0 关闭，回到本地优先）。"""
    return _os.environ.get("ANXIN_LLM_EAGER", "1") != "0"
from medsvc.normalize import clean as nclean
from medsvc.normalize import components, normalize, to_simplified

MAX_LLM_CALLS = 5          # 单次运行最多几次模型拆解（长药单不至于把时间耗在模型上）
LLM_TIMEOUT = 25           # 单次模型调用的超时（秒）

# ---------------------------------------------------------------- 文本归一

_LOCAL_TRAD = str.maketrans({"島": "岛", "臺": "台", "灣": "湾", "黴": "霉", "羥": "羟"})


def _simp(text: str) -> str:
    """繁体/异体 → 简体（港台用户与语音输入常见），再做一次本地补充映射。"""
    return to_simplified(str(text or "")).translate(_LOCAL_TRAD)


# 同一物质的不同写法（kb.INGREDIENT_TO_GENERIC 之外再补几个高频俗名）
INGREDIENT_SYNONYM: dict[str, str] = {
    "扑热息痛": "对乙酰氨基酚",
    "醋氨酚": "对乙酰氨基酚",
    "乙酰氨基酚": "对乙酰氨基酚",
    "扑尔敏": "氯苯那敏",
    "乙酰水杨酸": "阿司匹林",
    "麻黄素": "麻黄碱",
    "假麻黄碱": "伪麻黄碱",
}


# 酸的盐基前缀：模型常给「马来酸氯苯那敏」，kb 里记的是「氯苯那敏」，不去掉就会漏判重复
_SALT_PREFIX = ("马来酸", "盐酸", "硫酸", "氢溴酸", "枸橼酸", "柠檬酸", "酒石酸", "磷酸",
                "醋酸", "乙酸", "富马酸", "琥珀酸", "葡萄糖酸", "乳酸", "甲磺酸", "苯磺酸")


def _canon(name: str) -> str:
    """成分名规范化：去空白 + 俗名/盐基/别名归一到主成分名。

    注意顺序：先按「成分级归一表」映射（氨茶碱→茶碱、阿片粉→可待因），再查 kb 别名表。
    反过来做会踩别名覆盖的坑（例如 氨茶碱 同时是 茶碱 与 氨茶碱注射 的别名）。
    """
    n = str(name or "").strip()
    if not n:
        return ""
    n = INGREDIENT_SYNONYM.get(n, n)
    n = kb.INGREDIENT_TO_GENERIC.get(n, n)
    if n in kb.ALIAS:
        n = kb.ALIAS[n]
    n = kb.INGREDIENT_TO_GENERIC.get(n, n)
    for prefix in _SALT_PREFIX:
        if not n.startswith(prefix) or len(n) <= len(prefix) + 1:
            continue
        base = n[len(prefix):]
        if (base in kb.ALIAS or base in kb.BY_GENERIC or base in kb.INGREDIENT_TO_GENERIC
                or base in COMPONENT_RISK or base in DUP_HINT):
            base = INGREDIENT_SYNONYM.get(base, base)
            base = kb.INGREDIENT_TO_GENERIC.get(base, base)
            n = kb.ALIAS.get(base, base)
            break
    return n


def _uniq(seq) -> list[str]:
    return list(dict.fromkeys(str(x) for x in seq if str(x or "").strip()))


# ---------------------------------------------------------------- 静态知识

# 成分层面的已知风险（与是否重复无关）→ (等级, 说明)
COMPONENT_RISK: dict[str, tuple[str, str]] = {
    "麻黄": ("medium", "含麻黄类：可升高血压、加快心率，高血压/冠心病/甲亢/前列腺增生的老人慎用"),
    "麻黄碱": ("medium", "麻黄碱类：升压升心率，与降压药作用相反"),
    "伪麻黄碱": ("medium", "伪麻黄碱：收缩血管升高血压，鼻塞类复方感冒药里常见"),
    "甘草": ("medium", "甘草类：长期大量可致低钾、水钠潴留与血压升高，合用地高辛/利尿剂时风险更高"),
    "甘草流浸膏": ("medium", "含甘草：长期用可致假性醛固酮增多、低钾与血压升高"),
    "咖啡因": ("medium", "咖啡因：与镇静催眠药作用相反，影响睡眠与心率"),
    "氯苯那敏": ("medium", "第一代抗组胺：嗜睡、口干、抗胆碱能负荷，老人易跌倒与意识混乱"),
    "扑尔敏": ("medium", "同氯苯那敏：嗜睡与抗胆碱能负荷"),
    "茶碱": ("medium", "茶碱类：治疗窗窄，可致心率增快、失眠与恶心，需按肾功能与相互作用复核"),
    "氨茶碱": ("medium", "茶碱类：治疗窗窄，注意心率增快与恶心"),
    "右美沙芬": ("medium", "右美沙芬：与 SSRI/曲马多等合用有 5-HT 风险，老人易头晕"),
    "可待因": ("high", "阿片类（可待因/阿片粉）：便秘、嗜睡、呼吸抑制，老人跌倒与谵妄风险高"),
    "阿片粉": ("high", "含阿片粉：阿片类共性风险，便秘与呼吸抑制"),
    "氨基比林": ("high", "氨基比林：老一代解热镇痛药，粒细胞缺乏风险，老人不宜"),
    "大黄": ("medium", "泻下成分：长期用致电解质紊乱与肾功能影响"),
    "樟脑": ("medium", "樟脑：过量可致头晕、抽搐，应避免与口服制剂叠加"),
}

# 重复出现时补一句为什么危险
DUP_HINT: dict[str, str] = {
    "对乙酰氨基酚": "两药叠加即双倍剂量，日总量务必 ≤ 2 g，超量伤肝",
    "氯苯那敏": "多个药含同一抗胆碱能成分，嗜睡与跌倒风险叠加",
    "麻黄": "麻黄碱叠加会明显升压、加快心率",
    "麻黄碱": "麻黄碱叠加会明显升压、加快心率",
    "伪麻黄碱": "伪麻黄碱叠加会明显升压",
    "甘草": "甘草成分叠加更易低钾、血压升高",
}

ACETAMINOPHEN = "对乙酰氨基酚"

# 过敏类别 → 可命中的成分名与命名特征（kb/allergy.json 里没有的类别在这里补）
ALLERGY_CLASS: list[dict] = [
    {"keys": ("四环素", "环素类"),
     "names": ("四环素", "多西环素", "米诺环素", "土霉素", "金霉素", "替加环素"),
     "patterns": ("环素",), "level": "high",
     "note": "四环素类之间存在类效应交叉过敏，同类药物均应避免"},
    {"keys": ("青霉素", "西林"),
     "names": ("青霉素", "青霉素G", "青霉素V", "阿莫西林", "氨苄西林", "哌拉西林", "美洛西林", "苄星青霉素"),
     "patterns": ("青霉素",), "level": "high",
     "note": "青霉素类之间交叉过敏明确，严重速发型反应者应避免同类"},
    {"keys": ("头孢",),
     "names": ("头孢呋辛", "头孢克肟", "头孢曲松", "头孢拉定", "头孢克洛", "头孢他啶", "头孢吡肟"),
     "patterns": ("头孢",), "level": "high",
     "note": "头孢菌素类存在交叉过敏风险（约 1%～3%，取决于侧链）"},
    {"keys": ("磺胺",),
     "names": ("复方磺胺甲噁唑", "磺胺甲噁唑", "柳氮磺吡啶"),
     "patterns": ("磺胺",), "level": "high",
     "note": "磺胺类抗菌药之间交叉过敏明确"},
    {"keys": ("喹诺酮", "沙星"),
     "names": ("左氧氟沙星", "莫西沙星", "环丙沙星", "诺氟沙星"),
     "patterns": ("沙星",), "level": "high",
     "note": "氟喹诺酮类存在类效应，同类药物需避免"},
    {"keys": ("氨基糖苷",),
     "names": ("庆大霉素", "阿米卡星", "妥布霉素", "依替米星", "链霉素"),
     "patterns": (), "level": "high",
     "note": "氨基糖苷类存在交叉过敏与耳肾毒性叠加"},
    {"keys": ("大环内酯", "红霉素"),
     "names": ("阿奇霉素", "克拉霉素", "红霉素", "罗红霉素"),
     "patterns": (), "level": "medium",
     "note": "大环内酯类存在交叉过敏可能"},
    {"keys": ("阿司匹林", "NSAID", "布洛芬", "解热镇痛"),
     "names": ("阿司匹林", "布洛芬", "双氯芬酸", "塞来昔布", "吲哚美辛", "萘普生",
               "洛索洛芬", "美洛昔康", "艾瑞昔布"),
     "patterns": (), "level": "high",
     "note": "NSAIDs 存在类效应；阿司匹林哮喘者应避免全部 NSAIDs（对乙酰氨基酚通常可耐受）"},
]

# 给药途径/剂量写法，仅用于把「展示名」洗干净（如「低分子肝素 4000iu 皮下注射」→「低分子肝素」）
_NAME_NOISE = ("皮下注射", "肌肉注射", "静脉滴注", "静脉注射", "注射液", "注射剂", "注射",
               "静滴", "静注", "皮下", "肌注", "皮试", "外用", "舌下含服", "含服", "舌下",
               "吸入", "气雾剂", "喷雾剂", "滴眼液", "滴鼻液", "口服液", "口服", "顿服")

_COMPOUND_HINT = ("复方", "感冒", "中成", "颗粒", "颗", "合剂", "冲剂", "糖浆")
_DOSE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|毫克|g|克|μg|ug|微克)", re.I)
_UNIT_DOSE_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:iu|u|ml|毫升)", re.I)
_TIMES_RE = re.compile(r"(?:每日|每天|一日|1日)\s*([1-4一二三四])\s*次")
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4}


# ---------------------------------------------------------------- 小工具

def _available() -> bool:
    """模型是否可用（无密钥/关闭 LLM 时返回 False，整条链路降级）。"""
    try:
        return bool(llm.status().get("available"))
    except Exception:
        return False


def _first_json(text: str):
    """容错抽取模型输出里的第一个合法 JSON 对象（允许 ```json 包裹、前后有解释文字）。"""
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
    """按大括号配对切出所有顶层 {...}，能容忍字符串里的花括号。"""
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


def _display_name(raw_text: str, generic: str | None) -> str:
    """给界面/报告看的药名：去掉剂量、频次、给药途径等噪声。"""
    s = nclean(raw_text) if raw_text else ""
    s = _UNIT_DOSE_RE.sub("", s)
    for token in _NAME_NOISE:
        s = s.replace(token, "")
    s = s.strip()
    return s or (generic or "")


def _dose_mg(text: str):
    """从一条用药记录里取单次剂量（mg）；取不到返回 None。"""
    m = _DOSE_RE.search(text)
    if not m:
        return None
    try:
        value = float(m.group(1))
    except ValueError:
        return None
    unit = m.group(2).lower()
    if unit in ("g", "克"):
        return value * 1000.0
    if unit in ("μg", "ug", "微克"):
        return value / 1000.0
    return value


def _times_per_day(text: str):
    """从一条用药记录里取每日给药次数；取不到返回 None。"""
    m = _TIMES_RE.search(text)
    if m:
        t = m.group(1)
        return int(t) if t.isdigit() else _CN_NUM.get(t)
    low = text.lower()
    for abbr, n in (("qid", 4), ("tid", 3), ("bid", 2), ("qd", 1), ("qn", 1), ("qhs", 1), ("qod", 0.5)):
        if re.search(r"(?<![a-z])%s(?![a-z])" % abbr, low):
            return n
    if "每晚" in text or "睡前" in text or "顿服" in text:
        return 1
    if "早晚" in text:
        return 2
    if "每日" in text or "每天" in text or "一日" in text:
        return 1
    return None


def _normalize_allergies(raw) -> list[str]:
    out: list[str] = []
    for a in raw or []:
        if isinstance(a, dict):
            a = a.get("allergy") or a.get("name") or a.get("component") or ""
        s = _simp(str(a or "")).strip()
        if s and s not in out:
            out.append(s)
    return out


def _normalize_meds(raw_meds) -> list[dict]:
    """meds 里的每条可能是 dict（含 raw/generic）或字符串，统一成内部结构。"""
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
            generic = normalize(simp)["generic"]
        display = _display_name(simp, generic)
        out.append({"raw": raw or generic or "", "simp": simp, "generic": generic,
                    "display": display, "comps": []})
    return out


# ---------------------------------------------------------------- 静态成分 / 过敏上下文

def _static_components(generic: str | None) -> list[str]:
    """优先 kb.BY_GENERIC[generic]["ingredients"]；没有就退回「别名归一 + components()」。"""
    if not generic:
        return []
    drug = kb.BY_GENERIC.get(generic) or {}
    ingredients = [str(x).strip() for x in (drug.get("ingredients") or []) if str(x).strip()]
    if ingredients:
        return _uniq(_canon(x) for x in ingredients)
    return _uniq(_canon(x) for x in components(generic))


def _needs_llm(generic: str | None, comps: list[str], text: str) -> bool:
    """库里没有 / 不是单一成分 / 名字像复方（感冒药、中成药、颗粒）→ 交给模型拆。"""
    if not generic or generic not in kb.BY_GENERIC:
        return True
    if len(comps) > 1:
        return True
    return any(k in (text or "") for k in _COMPOUND_HINT)


def _kb_allergy_targets(allergy: str) -> tuple[set[str], list[str], str]:
    """kb/allergy.json 里的过敏类别 → (药组, 交叉过敏说明, 等级)。"""
    groups: set[str] = set()
    notes: list[str] = []
    level = "medium"
    for row in kb.ALLERGY:
        name = str(row.get("allergy") or "")
        label = str(row.get("label") or "")
        if not name:
            continue
        if name in allergy or allergy in label or (len(allergy) >= 2 and allergy in name):
            groups |= set(row.get("match_groups") or ())
            note = str(row.get("cross_note") or "").strip()
            if note:
                notes.append(note)
            if str(row.get("severity")) in ("contraindicated", "major"):
                level = "high"
    return groups, notes, level


def _allergy_ctx(allergy: str) -> dict:
    """一条过敏史 → 可以命中的成分名集合 / 命名特征 / 等级 / 说明。"""
    names: set[str] = set()
    patterns: set[str] = set()
    notes: list[str] = []
    level = "medium"
    for cls in ALLERGY_CLASS:
        if any(k in allergy for k in cls["keys"]):
            names.update(cls["names"])
            patterns.update(cls.get("patterns") or ())
            notes.append(cls["note"])
            if cls.get("level") == "high":
                level = "high"
    canon = normalize(allergy)["generic"]
    if canon:
        names.update(_canon(c) for c in components(canon))
    groups, kb_notes, kb_level = _kb_allergy_targets(allergy)
    if groups:
        names.update(g for g, d in kb.BY_GENERIC.items() if d.get("group") in groups)
        notes.extend(kb_notes)
        if kb_level == "high":
            level = "high"
    return {"names": {n for n in names if n}, "patterns": {p for p in patterns if p},
            "level": level,
            "note": notes[0] if notes else "存在交叉过敏风险，建议由药师核对后停用或换药"}


def _ctx_match(ctx: dict, name: str) -> bool:
    if not name:
        return False
    if name in ctx["names"]:
        return True
    return any(p in name for p in ctx["patterns"])


# ---------------------------------------------------------------- 大模型拆解

DECOMPOSE_SYSTEM = (
    "你是老年用药审评用的药品成分拆解器。只输出一个 JSON 对象，不要 Markdown 代码块，不要任何解释文字。"
)


def _decompose_prompt(med: dict, allergies: list[str], others: list[str]) -> str:
    lines = ["药品：%s" % (med["raw"] or med["display"])]
    if med["generic"]:
        lines.append("已知通用名：%s" % med["generic"])
    lines.append("已知过敏史：%s" % ("、".join(allergies) if allergies else "无"))
    rest = [x for x in others if x and x != med["display"]][:8]
    lines.append("同批在用的其他药：%s" % ("、".join(rest) if rest else "无"))
    lines.append("")
    lines.append("任务：拆出这个药的全部主成分（复方制剂、中西药复方、中成药都要逐个列出；"
                 "拿不准的成分不要编造），说明每个成分的作用，以及该药在成分层面与过敏史、"
                 "与其他药重复或配伍的风险。")
    lines.append('输出 JSON：{"drug":"药品原文","generic":"通用名或空字符串",'
                 '"ingredients":[{"name":"成分通用名","role":"active","effect":"不超过12字的作用"}],'
                 '"risks":["一句话成分层面风险"]}')
    lines.append("role 只能取 active（主成分）或 excipient（辅料）。成分名用简体中文通用名，"
                 "不要带剂量、剂型、商品名。")
    return "\n".join(lines)


def _llm_decompose(med: dict, allergies: list[str], others: list[str]):
    """真的调一次模型拆成分；失败返回 None（调用方回退静态库）。"""
    if not _available():
        return None
    try:
        text = llm.chat([{"role": "user", "content": _decompose_prompt(med, allergies, others)}],
                        system=DECOMPOSE_SYSTEM, timeout=LLM_TIMEOUT, max_tokens=700)
    except Exception:
        return None
    data = _first_json(text)
    if not isinstance(data, dict):
        return None

    ingredients: list[dict] = []
    for x in data.get("ingredients") or []:
        if isinstance(x, str):
            name, role, effect = x.strip(), "active", ""
        elif isinstance(x, dict):
            name = str(x.get("name") or x.get("ingredient") or "").strip()
            role_raw = str(x.get("role") or "").strip().lower()
            role = "excipient" if role_raw.startswith(("exc", "inactive", "辅")) else "active"
            effect = str(x.get("effect") or x.get("action") or "").strip()
        else:
            continue
        if not name:
            continue
        ing = {"name": name, "role": role}
        if effect:
            ing["effect"] = effect[:24]
        ingredients.append(ing)
    if not ingredients:
        return None

    risks: list[str] = []
    for r in data.get("risks") or []:
        if isinstance(r, dict):
            r = r.get("message") or r.get("risk") or ""
        r = str(r or "").strip()
        if r and r not in risks:
            risks.append(r)
    return {"generic": str(data.get("generic") or "").strip(),
            "ingredients": ingredients, "risks": risks[:4]}


# ---------------------------------------------------------------- 成分级检查

def _acetaminophen_total(meds: list[dict]) -> tuple[float, str]:
    """估算整张药单的对乙酰氨基酚日总量（mg），返回 (总量, 明细说明)。"""
    total = 0.0
    parts: list[str] = []
    for m in meds:
        if ACETAMINOPHEN not in (m.get("comps") or []):
            continue
        text = m["simp"] or m["raw"]
        dose = _dose_mg(text)
        times = _times_per_day(text)
        if dose is None:
            continue
        times = times if times else 1
        amount = dose * times
        total += amount
        parts.append("%s %s×%s 次" % (m["display"] or ACETAMINOPHEN,
                                      ("%g mg" % dose), ("%g" % times)))
    return total, "；".join(parts)


def _find_duplicates(comp_drugs: dict[str, list[str]]) -> list[dict]:
    dups: list[dict] = []
    for comp, drugs in comp_drugs.items():
        names = _uniq(drugs)
        if len(names) < 2:
            continue
        msg = ("%s 同时出现在 %d 种药（%s）中，属成分级重复用药，剂量会被叠加"
               % (comp, len(names), "、".join(names)))
        if comp in DUP_HINT:
            msg += "；" + DUP_HINT[comp]
        dups.append({"component": comp, "drugs": names, "level": "high", "message": msg})
    dups.sort(key=lambda d: (-len(d["drugs"]), d["component"]))
    return dups


def _risk_component(message: str, comps: list[str], fallback: str) -> str:
    """模型给的风险是一句话，尽量把 component 归到它真正说的那个成分上。"""
    for c in comps:
        if c and c in message and c != fallback:
            return c
    for c in COMPONENT_RISK:
        if c in message:
            return c
    return fallback


def _find_warnings(meds: list[dict], comp_drugs: dict[str, list[str]],
                   llm_risk_notes: list[tuple[str, str]],
                   allergy_hits: list[dict]) -> list[dict]:
    warns: list[dict] = []

    total, detail = _acetaminophen_total(meds)
    if total > 2000:
        warns.append({
            "component": ACETAMINOPHEN, "level": "high",
            "message": "对乙酰氨基酚日总量估算约 %.2f g（%s），超过 2 g/日上限，肝损伤风险升高，"
                       "需核对单次剂量与服药次数" % (total / 1000.0, detail or "按每日 1 次估算"),
            "drugs": _uniq(d for d in comp_drugs.get(ACETAMINOPHEN, [])),
        })

    for comp, drugs in comp_drugs.items():
        risk = COMPONENT_RISK.get(comp)
        if not risk:
            continue
        level, msg = risk
        warns.append({"component": comp, "level": level, "message": msg,
                      "drugs": _uniq(drugs)})

    all_comps = list(comp_drugs)
    llm_seen: set[str] = set()
    for comp, msg in llm_risk_notes:
        # 过敏这条我们自己的确定性检查报得更准（allergy_hits），模型那句只算噪声
        if "过敏" in msg and allergy_hits:
            continue
        # 「无成分重复」「无配伍禁忌」这类否定句不是风险，直接丢掉
        if any(k in msg for k in ("无成分重复", "无重复", "未见", "无交叉", "不存在",
                                  "无直接", "无配伍禁忌", "无需")):
            continue
        target = _risk_component(msg, all_comps, comp) or "成分"
        # 确定性表已经覆盖的成分风险更有分量，模型补充每个成分最多留一条
        if target in llm_seen:
            continue
        llm_seen.add(target)
        warns.append({"component": target, "level": "medium",
                      "message": "模型提示：" + msg, "source": "llm"})

    seen: set[str] = set()
    out: list[dict] = []
    for w in warns:
        key = "%s|%s" % (w["component"], w["message"])
        if key in seen:
            continue
        seen.add(key)
        out.append(w)
    out.sort(key=lambda w: 0 if w.get("level") == "high" else 1)
    return out[:8]


def _find_allergy_hits(meds: list[dict], allergies: list[str]) -> list[dict]:
    hits: list[dict] = []
    for al in allergies:
        ctx = _allergy_ctx(al)
        for m in meds:
            names = _uniq([*(m.get("comps") or []), m["display"] or "", m["generic"] or ""])
            for name in names:
                if not _ctx_match(ctx, name):
                    continue
                hits.append({
                    "allergy": al, "component": name, "drug": m["display"] or m["generic"] or "",
                    "level": ctx["level"],
                    "message": "过敏史「%s」与 %s 的成分「%s」相撞：%s"
                               % (al, m["display"] or m["generic"] or "该药", name, ctx["note"]),
                })
                break  # 同一条过敏 × 同一药只报一次
    return hits


# ---------------------------------------------------------------- 主流程

def _run_impl(args: dict) -> dict:
    meds = _normalize_meds(args.get("meds"))
    allergies = _normalize_allergies(args.get("allergies"))
    if not meds:
        return {"ok": True, "items": [], "duplicates": [], "allergy_hits": [], "warnings": [],
                "llm_calls": 0, "summary": "未提供药品，没有可拆解的成分"}

    llm_calls = 0
    n_llm_drugs = 0
    others = [m["display"] for m in meds if m["display"]]
    items: list[dict] = []
    comp_drugs: dict[str, list[str]] = {}
    llm_risk_notes: list[tuple[str, str]] = []

    for med in meds:
        static = _static_components(med["generic"])
        source = "kb"
        llm_ings: list[dict] = []
        note = ""

        needed = _eager() or _needs_llm(med["generic"], static, med["simp"])
        if needed and llm_calls < MAX_LLM_CALLS:
            got = _llm_decompose(med, allergies, others)
            if got:
                llm_calls += 1
                n_llm_drugs += 1
                llm_ings = got["ingredients"]
                source = "llm"
                main_comp = _canon(llm_ings[0]["name"]) if llm_ings else (med["display"] or "")
                for risk in got["risks"]:
                    llm_risk_notes.append((main_comp, risk))
                if not med["generic"] and got.get("generic"):
                    guess = got["generic"].strip()
                    if 2 <= len(guess) <= 20 and " " not in guess:
                        med["llm_generic"] = guess
            elif _available():
                note = "模型拆解失败，已回退静态库结果"
        elif needed:
            note = "已达单次模型拆解上限（%d 种），其余药按静态库结果处理" % MAX_LLM_CALLS

        comps: list[str] = []
        for c in static:
            if c and c not in comps:
                comps.append(c)
        for ing in llm_ings:
            c = _canon(ing["name"])
            if c and c not in comps:
                comps.append(c)
        if len(comps) > 1:
            kept = [c for c in comps if c not in (med["generic"], med["display"])]
            comps = kept or comps
        if not comps and med["display"]:
            # 库里没有、模型也没拆出来：先用原文占位，避免成分层检查整段消失
            comps = [med["display"]]
            note = note or "静态库未收录该药，成分名按原文占位"

        ingredients: list[dict] = []
        for c in comps:
            role, effect = "active", ""
            for ing in llm_ings:
                if _canon(ing["name"]) == c:
                    role = ing.get("role") or "active"
                    effect = ing.get("effect") or ""
                    break
            entry = {"name": c, "role": role}
            if effect:
                entry["effect"] = effect
            ingredients.append(entry)
            bucket = comp_drugs.setdefault(c, [])
            if med["display"] and med["display"] not in bucket:
                bucket.append(med["display"])
        med["comps"] = comps

        item = {"drug": med["display"] or med["generic"] or "",
                "generic": med["generic"], "ingredients": ingredients, "source": source}
        if med.get("llm_generic"):
            item["llm_generic"] = med["llm_generic"]
        if note:
            item["note"] = note
        items.append(item)

    duplicates = _find_duplicates(comp_drugs)
    allergy_hits = _find_allergy_hits(meds, allergies)
    warnings = _find_warnings(meds, comp_drugs, llm_risk_notes, allergy_hits)

    parts: list[str] = []
    if duplicates:
        parts.append("成分重复 %d 处" % len(duplicates))
    if allergy_hits:
        parts.append("过敏命中 %d 处" % len(allergy_hits))
    if warnings:
        parts.append("成分风险 %d 条" % len(warnings))
    if not parts:
        parts.append("未见成分重复、过敏命中与已知成分风险")
    mode = ("其中 %d 种由模型拆解" % n_llm_drugs) if llm_calls else "未调用模型，纯静态库"
    summary = "拆解 %d 种药（%s）：%s" % (len(items), mode, "；".join(parts))

    return {"ok": True, "items": items, "duplicates": duplicates,
            "allergy_hits": allergy_hits, "warnings": warnings,
            "llm_calls": llm_calls, "summary": summary}


def _run(args: dict) -> dict:
    """技能入口：任何情况下都返回 dict，不抛异常。"""
    try:
        return _run_impl(args if isinstance(args, dict) else {})
    except Exception as e:  # 契约：技能失败不拖垮规划器
        return {"ok": False, "items": [], "duplicates": [], "allergy_hits": [], "warnings": [],
                "llm_calls": 0, "summary": "成分拆解过程出错，已降级返回空结果：%s" % e}


def register(skill):
    @skill("ingredient_agent",
           "用大模型拆解每种药的主成分（复方感冒药/中成药也能拆），并做成分层面的重复、过敏与总量风险检查",
           {"type": "object", "properties": {"meds": {"type": "array"}, "allergies": {"type": "array"}},
            "required": ["meds"]})
    def _entry(args: dict) -> dict:
        return _run(args)

    return ["ingredient_agent"]
