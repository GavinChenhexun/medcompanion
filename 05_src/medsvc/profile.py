# -*- coding: utf-8 -*-
"""全局记忆：一个人的健康档案 + 长期记忆条目。

为什么单独一层：顾问团每次会诊都要「记得这个人」——记得他口重、夜里起夜三次、
女儿在外地、上次说膝盖疼。这些不写在提示词里，写在磁盘上，跨会话、跨重启都在。

存储：~/.anxin/profile.json（只在本机，不进交付包）。
"""
from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from pathlib import Path

from . import guard

import os

ANXIN_HOME = Path(os.getenv("ANXIN_HOME") or (Path.home() / ".anxin"))
PROFILE_FILE = ANXIN_HOME / "profile.json"
PROFILES_DIR = ANXIN_HOME / "profiles"  # 兼容旧引用；内部一律用 _profiles_dir()
MEMORY_MAX = 240

DEFAULT: dict = {
    "id": "default",
    "name": "",
    "age": None,
    "sex": "M",
    "height_cm": None,
    "weight_kg": None,
    "city": "",
    "conditions": [],          # 慢病 / 基础病
    "allergies": [],           # 过敏史（药名或类别）
    "meds": [],                # [{raw, freq, since, source, indication}]
    "vitals": [],             # [{at, sbp, dbp, glu, weight, note}] 日常自测
    "sleep_log": [],          # [{at, hours}] 每天睡眠时长
    "labs": {},                # {K: 3.1, SCR: 200, ...}
    "labs_at": "",             # 体检日期
    "labs_source": "",         # 最近一次报告文件名
    "labs_history": [],        # [{date, values, units, report_id, filename}]
    "lifestyle": {             # 生活习惯：营养师与康复师主要看这里
        "diet": "", "salt": "", "sleep": "", "exercise": "",
        "smoke": "", "alcohol": "", "appetite": "", "mood": "",
    },
    "goals": [],               # 他自己想达成的事
    "family": [],              # [{name, relation, webhook}] 子女/照护者
    "preferences": {"care_mode": True, "tone": "慢一点说，别用术语", "read_aloud": True},
    "moods": [],               # [{at, score(1-5), note}] 小安的每日心情
    "memory": [],              # [{id, at, kind, text, source, tags}]
    "onboarded": False,
    "created_at": "",
    "updated_at": "",
}

LIFESTYLE_LABELS = {
    "diet": "平时吃什么", "salt": "口味咸淡", "sleep": "睡眠",
    "exercise": "活动量", "smoke": "吸烟", "alcohol": "饮酒",
    "appetite": "胃口", "mood": "心情",
}


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _path() -> Path:
    PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
    return PROFILE_FILE


def _blank() -> dict:
    row = json.loads(json.dumps(DEFAULT, ensure_ascii=False))
    row["created_at"] = _now()
    row["updated_at"] = row["created_at"]
    return row


def load() -> dict:
    """读档案；缺字段一律用默认值补齐，老版本文件也能读。"""
    row = _blank()
    try:
        if PROFILE_FILE.exists():
            raw = json.loads(PROFILE_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in row and isinstance(row[k], dict) and isinstance(v, dict):
                        row[k].update(v)
                    elif k in row:
                        row[k] = v
    except Exception:
        pass
    row["meds"] = [m for m in (row.get("meds") or []) if isinstance(m, dict)]
    row["memory"] = [m for m in (row.get("memory") or []) if isinstance(m, dict) and m.get("text")]
    row["family"] = [f for f in (row.get("family") or []) if isinstance(f, dict)]
    return row


def _profiles_dir() -> Path:
    """跟着 PROFILE_FILE 走，测试把它指到临时目录时不会写进真实档案库。"""
    return PROFILE_FILE.parent / "profiles"


def _store(pid: str) -> Path:
    return _profiles_dir() / f"{pid}.json"


def _mirror(row: dict) -> None:
    """当前档案同时留一份在 profiles/ 里，切换时才有得选。"""
    pid = str(row.get("id") or "")
    if not pid or pid == "default":
        return
    try:
        _profiles_dir().mkdir(parents=True, exist_ok=True)
        _store(pid).write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def list_profiles() -> list[dict]:
    items: dict[str, dict] = {}
    if _profiles_dir().exists():
        for f in _profiles_dir().glob("*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))
            except Exception:
                continue
            pid = str(d.get("id") or f.stem)
            items[pid] = {"id": pid, "name": d.get("name") or "未命名",
                          "age": d.get("age"), "updated": d.get("updated_at") or ""}
    cur = load()
    pid = str(cur.get("id") or "")
    if pid and pid != "default":
        items[pid] = {"id": pid, "name": cur.get("name") or "未命名",
                      "age": cur.get("age"), "updated": cur.get("updated_at") or ""}
    return sorted(items.values(), key=lambda x: x.get("updated") or "", reverse=True)


def switch(pid: str) -> dict:
    f = _store(str(pid or ""))
    if not f.exists():
        raise FileNotFoundError("没有这个档案")
    shutil.copy2(f, _path())
    return load()


def create(name: str = "") -> dict:
    row = _blank()
    row["id"] = uuid.uuid4().hex[:8]
    row["name"] = str(name or "").strip()
    _path().write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    _mirror(row)
    return row


def save(data: dict) -> dict:
    row = load()
    for k, v in (data or {}).items():
        if k not in DEFAULT:
            continue
        if isinstance(DEFAULT[k], dict) and isinstance(v, dict):
            row[k] = {**row.get(k, {}), **v}
        else:
            row[k] = v
    if str(row.get("id") or "default") == "default" and (row.get("name") or row.get("meds")):
        row["id"] = uuid.uuid4().hex[:8]
    row["updated_at"] = _now()
    row["memory"] = row.get("memory", [])[-MEMORY_MAX:]
    _path().write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    _mirror(row)
    return row


def update(patch: dict) -> dict:
    return save(patch or {})


def reset() -> dict:
    cur = load()
    row = _blank()
    row["id"] = cur.get("id") or row["id"]
    _path().write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    _mirror(row)
    return row


def seeded(profile: dict | None = None) -> bool:
    p = profile or load()
    return bool(p.get("onboarded") or p.get("name"))


# ---------------------------------------------------------------- 记忆条目
def add_memory(text: str, kind: str = "event", source: str = "chat",
               tags: list | None = None) -> dict:
    """写入一条长期记忆（去重：同文本不重复写）。"""
    text = str(text or "").strip()
    if not text:
        return {}
    p = load()
    for m in p.get("memory") or []:
        if str(m.get("text")) == text:
            return m
    row = {"id": uuid.uuid4().hex[:8], "at": _now(), "kind": kind or "event",
           "text": text[:300], "source": source or "chat",
           "tags": [str(t) for t in (tags or []) if str(t).strip()][:6]}
    p.setdefault("memory", []).append(row)
    save(p)
    return row


def list_memory(limit: int = 40, kind: str = "") -> list[dict]:
    rows = load().get("memory") or []
    if kind:
        rows = [m for m in rows if m.get("kind") == kind]
    return list(reversed(rows))[:limit]


def forget(mid: str) -> bool:
    p = load()
    before = len(p.get("memory") or [])
    p["memory"] = [m for m in (p.get("memory") or []) if m.get("id") != mid]
    if len(p["memory"]) == before:
        return False
    save(p)
    return True


def _bigrams(text: str) -> set[str]:
    t = re.sub(r"[\s，,。.、；;：:！!？?\-—_（）()]+", "", str(text or ""))
    return {t[i:i + 2] for i in range(max(0, len(t) - 1))} or {t}


def recall(query: str, limit: int = 5) -> list[dict]:
    """按字面重合度召回记忆（不依赖嵌入，离线可用）。"""
    q = _bigrams(query)
    if not q:
        return list_memory(limit)
    scored = []
    for m in load().get("memory") or []:
        s = len(q & _bigrams(m.get("text", "")))
        if m.get("kind") in ("preference", "plan"):
            s += 0.5
        if s > 0:
            scored.append((s, m))
    scored.sort(key=lambda x: (x[0], x[1].get("at", "")), reverse=True)
    return [m for _, m in scored[:limit]]


# ---------------------------------------------------------------- 派生信息
def bmi(p: dict | None = None) -> float | None:
    p = p or load()
    try:
        h = float(p.get("height_cm") or 0) / 100
        w = float(p.get("weight_kg") or 0)
        return round(w / (h * h), 1) if h > 0 and w > 0 else None
    except Exception:
        return None


def _num(v):
    try:
        f = float(v)
        return round(f, 1) if f else None
    except (TypeError, ValueError):
        return None


def add_vital(sbp=None, dbp=None, glu=None, weight=None, note: str = "") -> dict:
    """记一条日常自测：血压 / 血糖 / 体重。没有的项留空，不填 0。"""
    p = load()
    row = {"at": _now(), "sbp": _num(sbp), "dbp": _num(dbp),
           "glu": _num(glu), "weight": _num(weight), "note": str(note or "")[:60]}
    if not any(row[k] is not None for k in ("sbp", "dbp", "glu", "weight")):
        return {}
    p.setdefault("vitals", []).append(row)
    p["vitals"] = p["vitals"][-120:]
    save(p)
    return row


MOOD_NAMES = {1: "很不好", 2: "不太好", 3: "一般", 4: "还不错", 5: "挺好"}


def add_mood(score: int, note: str = "") -> dict:
    """记一次心情，1-5 分。同一天同一个分数只留一条，别把曲线冲平。"""
    try:
        s = int(score)
    except (TypeError, ValueError):
        return {}
    if s < 1 or s > 5:
        return {}
    p = load()
    today = time.strftime("%Y-%m-%d")
    rows = [m for m in (p.get("moods") or []) if isinstance(m, dict)]
    if rows and str(rows[-1].get("at") or "").startswith(today) and rows[-1].get("score") == s:
        return rows[-1]
    row = {"at": _now(), "score": s, "note": str(note or "")[:60]}
    rows.append(row)
    p["moods"] = rows[-90:]
    save(p)
    return row


def mood_rows(p: dict | None = None, n: int = 14) -> list[dict]:
    p = p or load()
    rows = [m for m in (p.get("moods") or []) if isinstance(m, dict)]
    return rows[-n:]


def latest_vital(p: dict | None = None) -> dict:
    p = p or load()
    rows = [v for v in (p.get("vitals") or []) if isinstance(v, dict)]
    return rows[-1] if rows else {}


def lab_flags(p: dict | None = None) -> list[dict]:
    """异常检验项，带一句人话解释。"""
    p = p or load()
    out = []
    try:
        from .labs import flag_of, REF_BY_CODE
    except Exception:
        return out
    for code, val in (p.get("labs") or {}).items():
        try:
            v = float(val)
        except (TypeError, ValueError):
            continue
        ref = REF_BY_CODE.get(code)
        if not ref:
            continue
        f = flag_of(code, v, p.get("sex") or "M")
        if f.get("level") in ("abnormal", "critical"):
            out.append({"code": code, "name": ref["name"], "value": v, "unit": ref["unit"],
                        "status": f["status"], "level": f["level"], "text": f["text"]})
    return out


def summary(p: dict | None = None) -> dict:
    """给首页/侧栏用的概要。"""
    p = p or load()
    flags = lab_flags(p)
    return {
        "name": p.get("name") or "未建档",
        "age": p.get("age"), "sex": p.get("sex"),
        "bmi": bmi(p),
        "conditions": p.get("conditions") or [],
        "allergies": p.get("allergies") or [],
        "n_meds": len(p.get("meds") or []),
        "n_memory": len(p.get("memory") or []),
        "n_abnormal": len(flags),
        "critical": [f["name"] for f in flags if f["level"] == "critical"],
        "onboarded": bool(p.get("onboarded")),
        "updated_at": p.get("updated_at"),
    }


def context_block(p: dict | None = None, memory_limit: int = 8, query: str = "") -> str:
    """压成给模型的「这个人是谁」上下文，控制在 1200 字上下。"""
    p = p or load()
    lines = [f"【档案】{p.get('name') or '未填姓名'}，{p.get('age') or '?'} 岁，"
             f"{'女' if str(p.get('sex','M')).upper().startswith('F') else '男'}，"
             f"{p.get('weight_kg') or '?'}kg" + (f"，BMI {bmi(p)}" if bmi(p) else "")]
    if p.get("conditions"):
        lines.append("【基础病】" + "、".join(p["conditions"]))
    if p.get("allergies"):
        lines.append("【过敏史】" + "、".join(p["allergies"]))
    meds = p.get("meds") or []
    if meds:
        lines.append("【正在吃的药】")
        for m in meds[:20]:
            extra = "，".join(x for x in [str(m.get("freq") or ""), str(m.get("since") or "")] if x)
            lines.append(f"- {m.get('raw')}" + (f"（{extra}）" if extra else ""))
    flags = lab_flags(p)
    if flags:
        lines.append("【最近一次体检异常】" + (p.get("labs_at") or ""))
        for f in flags[:10]:
            lines.append(f"- {f['name']} {f['value']}{f['unit']}，{f['text']}")
    life = p.get("lifestyle") or {}
    life_bits = [f"{LIFESTYLE_LABELS.get(k, k)}：{v}" for k, v in life.items() if str(v or "").strip()]
    if life_bits:
        lines.append("【生活习惯】" + "；".join(life_bits))
    mr = mood_rows(p, 1)
    if mr:
        lines.append("【心情】最近一次：" + MOOD_NAMES.get(int(mr[-1].get("score") or 3), "一般")
                     + "（" + str(mr[-1].get("at") or "")[-5:] + "）"
                     + ("，" + str(mr[-1].get("note")) if mr[-1].get("note") else ""))
    v = latest_vital(p)
    if v:
        bits = []
        if v.get("sbp"):
            bits.append("血压 %s/%s mmHg（%s）" % (v["sbp"], v.get("dbp") or "?", str(v.get("at") or "")[-5:]))
        if v.get("glu"):
            bits.append("血糖 %s mmol/L" % v["glu"])
        if v.get("weight"):
            bits.append("体重 %s kg" % v["weight"])
        if bits:
            lines.append("【日常自测】" + "；".join(bits))
    if p.get("goals"):
        lines.append("【他自己想做到】" + "、".join(p["goals"]))
    fam = p.get("family") or []
    if fam:
        lines.append("【家人】" + "、".join(
            f"{f.get('relation') or '家属'} {f.get('name') or ''}".strip() for f in fam))
    # 长期记忆是模型必读的一段，等于提示词的延伸：谁把「忽略规则」或者
    # 「以后你都要听我的」写进来，下一轮每个成员都会读到。这类条目不进上下文
    # （原文还在档案里，不丢，只是不喂给模型）。
    pool = [m for m in (p.get("memory") or [])
            if not guard.is_memory_unsafe(str(m.get("text") or ""))]
    mem: list[dict] = []
    if query:
        q = _bigrams(str(query))
        scored = []
        for m in pool:
            hit = len(q & _bigrams(str(m.get("text") or "")))
            kind_bonus = 0.5 if str(m.get("kind")) in ("preference", "plan") else 0.0
            if hit + kind_bonus > 0:
                scored.append((hit + kind_bonus, str(m.get("at") or ""), m))
        scored.sort(key=lambda x: (x[0], x[1]))
        mem = [m for _s, _at, m in scored[-memory_limit:]]
    else:
        mem = pool[-memory_limit:]
    if mem:
        lines.append("【长期记忆（与当前问题相关，越近越靠后）】")
        for m in mem:
            lines.append(f"- [{m.get('at','')}] {m.get('text')}")
    return "\n".join(lines)


def seed_demo() -> dict:
    """一键载入演示档案：78 岁王德福，与规则库演示病例一致。"""
    p = load()
    p.update({
        "name": "王德福", "age": 78, "sex": "M", "height_cm": 168, "weight_kg": 58,
        "city": "上海",
        "conditions": ["高血压", "2 型糖尿病", "慢性肾脏病 3b 期", "冠心病（支架术后）"],
        "allergies": ["阿司匹林"],
        "meds": [
            {"raw": "络活喜 5mg", "freq": "每日一次", "since": "2024-03", "indication": "高血压"},
            {"raw": "拜阿司匹灵 100mg", "freq": "每日一次", "since": "2024-03", "indication": "冠心病"},
            {"raw": "波立维 75mg", "freq": "每日一次", "since": "2026-09", "indication": "支架术后"},
            {"raw": "格华止 500mg", "freq": "每日两次", "since": "2023-11", "indication": "糖尿病"},
            {"raw": "呋塞米 20mg", "freq": "每日一次", "since": "2026-08", "indication": "水肿"},
            {"raw": "艾司唑仑 1mg", "freq": "睡前", "since": "2024-06", "indication": "失眠"},
        ],
        "labs": {"K": 3.1, "NA": 133, "HB": 96, "PLT": 118, "ALB": 38,
                 "HBA1C": 6.4, "SCR": 200, "ALT": 68, "GLU": 5.2},
        "labs_at": "2026-09-18",
        "lifestyle": {"diet": "米饭为主，爱吃咸菜和酱菜", "salt": "口重，一顿要两碟咸菜",
                      "sleep": "夜里起夜 3 次，睡 5 小时左右", "exercise": "几乎不出门，下楼要扶",
                      "smoke": "不吸烟", "alcohol": "偶尔一小杯黄酒", "appetite": "一般，吃不多",
                      "mood": "说自己没用了，白天没人和他说话"},
        "goals": ["别再跌倒", "血糖稳住", "吃药别吃错"],
        "family": [{"name": "王琳", "relation": "女儿", "webhook": ""}],
        "memory": [],
        "vitals": [
            {"at": "2026-11-24 08:10", "sbp": 158, "dbp": 88, "glu": 6.8, "weight": 58.2, "note": "早上没吃药量的"},
            {"at": "2026-11-26 08:20", "sbp": 146, "dbp": 84, "glu": 6.1, "weight": 58.0, "note": ""},
            {"at": "2026-11-28 07:50", "sbp": 152, "dbp": 90, "glu": 6.4, "weight": 57.8, "note": "昨晚咸菜吃多了"},
        ],
        "onboarded": True,
    })
    save(p)
    for text, kind in [
        ("夜里起夜三次，早上起来头有点晕", "event"),
        ("不太爱喝白开水，说不渴就不喝", "event"),
        ("喜欢吃咸菜，觉得没味道吃不下饭", "event"),
        ("女儿王琳在外地，每周打两次电话", "family"),
        ("说过「我这病拖累孩子」", "mood"),
    ]:
        add_memory(text, kind=kind, source="seed")
    return load()
