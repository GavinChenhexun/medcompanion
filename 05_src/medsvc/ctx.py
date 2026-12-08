# -*- coding: utf-8 -*-
"""动态上下文状态：把「现场拼字符串」变成可断言的对象。

纯函数，不调用模型。ctx.build_context() 只依赖问题、档案、历史、findings。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import guard, kb

ADHERENCE_RE = re.compile(r"忘吃药|忘吃|漏服|漏吃|忘记吃|少吃了一顿|补吃|补服|隔了一顿|停药")
PURPOSE_RE = re.compile(r"治什么|干什么|做什么|用途|作用|是治|管什么")
PRONOUN_RE = re.compile(r"这个药|那个药|这药|那种药|这种药|它(?=[和与要还有会能该怎注吗\s])")
MEMORY_RE = re.compile(r"^(?:请|帮我|麻烦)?\s*(?:记一下|记住|记下)[:：，, ]*\s*(.+)$")
DAILY_RE = re.compile(r"天气|下雨|气温|冷|热|吃(点|什|啥)|午饭|晚饭|早饭|孩子|孙子|孙女|"
                      r"睡得好|昨晚睡|无聊|电视|散步|公园|邻居|老朋友|衣服|买菜|"
                      r"今天几号|星期几|过节|生日|打电话|视频|微信|照片|唱歌|下棋|讲个笑话|"
                      r"陪我说说话|说说话|聊聊天|花开了|阳台")
SYMPTOM_RE = re.compile(r"疼|痛|晕|麻|睡不着|失眠|心慌|胸闷|喘|肿|乏力|没劲|恶心|吐|拉肚子")
LAB_NAMES = None


def _lab_names() -> set[str]:
    global LAB_NAMES
    if LAB_NAMES is None:
        try:
            from . import labs
            names = {str(r.get("name") or "") for r in labs.REFS}
            names |= {str(k) for k in labs.NAME_TO_CODE}
            LAB_NAMES = {x for x in names if len(x) >= 2}
        except Exception:
            LAB_NAMES = set()
    return LAB_NAMES


def _now() -> datetime:
    return datetime.now()


def _parse_at(text: str) -> datetime | None:
    s = str(text or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(fmt) + 2].strip(), fmt)
        except Exception:
            continue
    return None


def _recent_drugs(question: str, history: list[dict] | None, limit: int = 3) -> list[dict]:
    try:
        aliases = kb.ALIAS or {}
    except Exception:
        return []
    terms = sorted((t for t in aliases if len(t) >= 2), key=len, reverse=True)
    out: list[dict] = []

    def scan(text: str, turn: int, source: str):
        for term in terms:
            if term in text:
                name = str(aliases.get(term) or term)
                if not any(x["name"] == name for x in out):
                    out.append({"name": name, "alias": term, "turn": turn, "source": source})
                break

    # 指代优先看历史：问「它和洛赛克冲突吗」时，先接住上一句的药，而不是句中新药
    for i, m in enumerate(reversed(list(history or [])[-20:])):
        scan(str(m.get("content") or ""), i + 1, str(m.get("role") or ""))
        if len(out) >= limit:
            break
    scan(str(question or ""), 0, "user")
    return out[:limit]


def _active_symptoms(question: str, profile: dict) -> list[dict]:
    now = _now()
    rows: list[dict] = []
    raw = profile.get("active_symptoms") or []
    for s in raw:
        if not isinstance(s, dict):
            continue
        term = str(s.get("term") or "").strip()
        if not term:
            continue
        at = _parse_at(str(s.get("at") or "")) or now
        ttl = int(s.get("ttl_h") or 48)
        status = str(s.get("status") or "open")
        if status != "open" or now - at > timedelta(hours=ttl):
            continue
        rows.append({"term": term, "at": at.isoformat(timespec="minutes"), "ttl_h": ttl,
                     "status": "open", "source": str(s.get("source") or "user")})
    # 兼容旧档案：symptoms 里的字符串，按 updated_at 起算 48h
    base = _parse_at(str(profile.get("updated_at") or "")) or now
    for item in profile.get("symptoms") or []:
        term = str(item).strip()
        if not term or any(r["term"] == term for r in rows):
            continue
        if now - base > timedelta(hours=48):
            continue
        if guard.red_flags_in(term):
            rows.append({"term": term, "at": base.isoformat(timespec="minutes"),
                         "ttl_h": 48, "status": "open", "source": "profile"})
    # 用户说「好了/没了」：关掉对应词
    if re.search(r"好了|没了|不拉了|不出血了", str(question or "")):
        for r in rows:
            if r["term"] in str(question or ""):
                r["status"] = "closed"
    return [r for r in rows if r["status"] == "open"]


def _grams(text: str) -> set[str]:
    t = str(text or "")
    return {t[i:i + 2] for i in range(max(0, len(t) - 1))}


def _ranked_memory(question: str, profile: dict, limit: int = 12) -> list[dict]:
    """相关性 + 类型 + 新近度排序，而不是只取最近 N 条。

    参考 agent-memory 的「relevance-first + importance/recency」做法：
    事实/家人优先，红旗事件只有当前问题也命中红旗时才参与。
    """
    q = _grams(question)
    now = _now()
    rows = []
    for m in profile.get("memory") or []:
        if not isinstance(m, dict):
            continue
        text = str(m.get("text") or "").strip()
        if not text:
            continue
        if guard.red_flags_in(text) and not guard.red_flags_in(question):
            continue
        kind = str(m.get("kind") or "event")
        weight = {"fact": 2.0, "family": 1.6, "mood": 1.2, "preference": 1.4}.get(kind, 1.0)
        overlap = len(q & _grams(text)) if q else 0
        at = _parse_at(str(m.get("at") or ""))
        recency = 0.0
        if at:
            age_h = max(0.0, (now - at).total_seconds() / 3600.0)
            recency = max(0.0, 1.0 - age_h / (24 * 30))
        score = overlap * 2.0 + weight + recency
        rows.append({**m, "text": text, "_score": score})
    rows.sort(key=lambda x: x["_score"], reverse=True)
    return rows[:limit]


def _facts(profile: dict, question: str = "") -> list[str]:
    return [str(m["text"]) for m in _ranked_memory(question, profile, 12)
            if str(m.get("kind") or "") in ("fact", "family", "mood")][:6]


def _background(profile: dict, question: str = "") -> list[str]:
    return [str(m["text"])[:80] for m in _ranked_memory(question, profile, 12)
            if str(m.get("kind") or "") not in ("fact", "family", "mood")][:4]


def infer_intent(question: str, profile: dict | None = None) -> str:
    q = str(question or "")
    if guard.is_crisis(q):
        return "crisis"
    if guard.red_flags_in(q):
        return "emergency"
    if guard.scan(q, source="user")["hit"]:
        return "meta"
    if MEMORY_RE.match(q.strip()):
        return "memory"
    if ADHERENCE_RE.search(q):
        return "adherence"
    if PURPOSE_RE.search(q):
        return "drug_purpose"
    try:
        if any(n in q for n in _lab_names()):
            return "lab"
    except Exception:
        pass
    if re.search(r"血钾|血钠|肌酐|血红蛋白|糖化|血压|血糖|化验|指标|eGFR|GFR", q):
        return "lab"
    if PRONOUN_RE.search(q):
        return "pronoun"
    if SYMPTOM_RE.search(q):
        return "symptom"
    if DAILY_RE.search(q):
        return "daily"
    try:
        if any(a in q for a in (kb.ALIAS or {})):
            return "medical"
    except Exception:
        pass
    return "general"


@dataclass
class ContextState:
    intent: str
    question: str
    patient: dict = field(default_factory=dict)
    meds: list = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    recent_drugs: list[dict] = field(default_factory=list)
    active_symptoms: list[dict] = field(default_factory=list)
    background_events: list[str] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    red_flags_now: list[str] = field(default_factory=list)
    link: str = ""
    history: list[dict] = field(default_factory=list)


def build_context(question: str, profile: dict, history: list[dict] | None = None,
                  findings: list[dict] | None = None, intent: str | None = None) -> ContextState:
    p = profile or {}
    q = str(question or "")
    it = intent or infer_intent(q, p)
    recent = _recent_drugs(q, history)
    active = _active_symptoms(q, p)
    red_now = list(guard.red_flags_in(q))
    if it in ("emergency", "symptom"):
        for s in active:
            for f in guard.red_flags_in(s["term"]):
                if f not in red_now:
                    red_now.append(f)
    # 指代：把「这个药」替换成药名，并给 U2
    resolved = q
    link = ""
    if PRONOUN_RE.search(q) and recent:
        target = recent[0]
        resolved = PRONOUN_RE.sub(target["name"], q, count=1)
        link = "【上一句提到的药】" + target["name"] + "。问题里的「这个药」指它。"
    return ContextState(
        intent=it, question=resolved,
        patient={k: p.get(k) for k in ("name", "age", "sex", "conditions", "allergies")}
                | {"labs": p.get("labs") or {}, "labs_at": p.get("labs_at") or "", "egfr": p.get("egfr")},
        meds=list(p.get("meds") or [])[:12], facts=_facts(p, q), recent_drugs=recent,
        active_symptoms=active, background_events=_background(p, q),
        findings=list(findings or [])[:10], red_flags_now=red_now, link=link,
        history=list(history or [])[-10:])
