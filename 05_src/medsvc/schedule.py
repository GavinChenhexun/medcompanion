# -*- coding: utf-8 -*-
"""把药物清单排成一天的时间表。

七个时段：三餐前 / 三餐后 / 睡前。频次决定「哪几餐」，进食时机决定「餐前还是餐后」：
    每日一次 + 餐后 -> 早餐后
    每日两次 + 餐前 -> 早餐前 + 晚餐前
    每日三次 + 餐后 -> 三餐后
    每晚一次        -> 睡前
时间默认值只是起点，界面上可以逐时段改。
"""
from __future__ import annotations

import re

SLOTS = [
    {"key": "before_break", "label": "早餐前", "time": "07:30"},
    {"key": "breakfast", "label": "早餐后", "time": "08:00"},
    {"key": "before_lunch", "label": "午餐前", "time": "11:45"},
    {"key": "lunch", "label": "午餐后", "time": "12:30"},
    {"key": "before_dinner", "label": "晚餐前", "time": "17:45"},
    {"key": "dinner", "label": "晚餐后", "time": "18:30"},
    {"key": "bed", "label": "睡前", "time": "21:30"},
]
SLOT_KEYS = [s["key"] for s in SLOTS]
BEFORE_MEALS = ["before_break", "before_lunch", "before_dinner"]
AFTER_MEALS = ["breakfast", "lunch", "dinner"]

FREQ_PATTERNS = [
    (r"qid|每日4次|每日四次|4次/日|一天四次|一日四次|每天4次|每天四次", 4),
    (r"tid|每日3次|每日三次|3次/日|一天三次|一日三次|每天3次|每天三次|q8h|每8小时|8小时一次", 3),
    (r"bid|每日2次|每日两次|2次/日|一天两次|一日两次|每天2次|每天两次|早晚各一次|12小时一次|q12h", 2),
    (r"qd|qm|每日1次|每日一次|1次/日|一天一次|一日一次|每天1次|每天一次|每天早上一次|每日早上一次", 1),
]
EVERY_OTHER = re.compile(r"qod|隔日|隔天|隔一天")
WEEKLY = re.compile(r"qw|每周一次|每周1次|一周一次|每周一次")
BED_RE = re.compile(r"qn|qhs|睡前|每晚|晚上睡前|临睡")
BEFORE_RE = re.compile(r"餐前服|餐前半小时|餐前30分|餐前|空腹|饭前")
AFTER_RE = re.compile(r"进食时|随餐|餐中|与食物同服|餐后服|饭后服|餐后|饭后")
AS_NEEDED = re.compile(r"prn|sos|按需|必要时|临时")
DOSE_RE = re.compile(r"(\d+(?:\.\d+)?\s*(?:mg|g|ml|μg|ug|iu|u))", re.I)
UNIT_DOSE_RE = re.compile(r"(\d+(?:\.\d+)?\s*(?:片|粒|袋|支|滴|丸|喷|揿))", re.I)
CN_COUNT = {1: "一", 2: "两", 3: "三", 4: "四"}


def meal_slots(timing: str, count: int) -> list[str]:
    if timing == "bed":
        return ["bed"]
    pool = BEFORE_MEALS if timing == "before" else AFTER_MEALS
    n = max(1, min(count, len(pool)))
    if n == 1:
        return [pool[0]]
    if n == 2:
        return [pool[0], pool[2]]
    return pool[:n]


def classify_kind(name: str, source: str = "") -> str:
    src = (source or "").lower()
    text = name or ""
    if src == "tcm" or (re.search(r"(颗粒|丸|口服液|合剂|糖浆|膏|散)$", text)
                        and any(k in text for k in ("清热", "解毒", "感冒", "抗病毒", "安神", "补", "活血", "通络"))):
        return "中成药"
    if src == "supplement":
        return "保健品"
    if src == "otc":
        return "非处方药"
    return "处方药"


def _clean_display(text: str) -> str:
    d = text
    d = re.sub(r"[（(][^）)]{1,10}[）)]", "", d)
    d = re.sub(r"(每日|每天|一天|每晚)\s*[0-9一二三四]+\s*次", "", d)
    d = re.sub(r"[0-9一二三四]\s*次\s*/\s*(日|天|晚)", "", d)
    d = re.sub(r"(qd|bid|tid|qid|qod|qhs|qn|qm|q8h|prn|sos)\b", "", d, flags=re.I)
    d = re.sub(r"[或和、，,]?\s*(餐前服|餐前半小时|餐前30分|餐前|空腹|饭前|进食时|随餐|餐中|与食物同服|餐后服|饭后服|餐后|饭后|晨服|早上服)", "", d)
    d = re.sub(r"[0-9]+(?:\.[0-9]+)?\s*(?:mg|g|ml|μg|ug|iu|u|片|粒|袋|支|丸|滴|喷|揿)", "", d, flags=re.I)
    d = re.sub(r"[:：;；|｜]+", " ", d)
    d = re.sub(r"(每次|每日|每晚|一次|二次|三次|四次|顿服)", "", d)
    d = re.sub(r"\s{2,}", " ", d)
    return re.sub(r"^[\s，,、;；:：.·\-]+|[\s，,、;；:：.·\-]+$", "", d).strip()


def parse_med(raw: str, generic: str | None = None) -> dict:
    text = str(raw or "").strip()
    low = text.lower()
    dose = ""
    m = DOSE_RE.search(text) or UNIT_DOSE_RE.search(text)
    if m:
        dose = re.sub(r"\s+", "", m.group(1))

    count = 0
    for pattern, n in FREQ_PATTERNS:
        if re.search(pattern, low):
            count = n
            break
    every_other = bool(EVERY_OTHER.search(low))
    weekly = bool(WEEKLY.search(low))
    if every_other:
        count = max(count, 1)
    if weekly:
        count = 1
    if BED_RE.search(low):
        timing = "bed"
    elif BEFORE_RE.search(low):
        timing = "before"
    elif AFTER_RE.search(low):
        timing = "after"
    else:
        timing = "after"

    inferred = False
    if AS_NEEDED.search(low):
        slots, label = [], "按需服用"
    elif weekly:
        slots, label, inferred = ["breakfast"], "每周一次（按早餐后记）", True
    elif every_other:
        slots = meal_slots(timing, count)
        where = {"before": "餐前", "after": "餐后", "bed": "睡前"}[timing]
        label = "隔日一次·%s" % where
    elif count:
        slots = meal_slots(timing, count)
        where = {"before": "餐前", "after": "餐后", "bed": "睡前"}[timing]
        label = "每日%s次·%s" % (CN_COUNT.get(count, str(count)), where)
    elif timing == "bed":
        slots, label, inferred = ["bed"], "每晚一次", True
    elif timing == "before":
        slots, label, inferred = ["before_break"], "餐前（按早餐前算）", True
    elif AFTER_RE.search(low):
        slots, label, inferred = ["breakfast"], "餐后（按早餐后算）", True
    else:
        slots, label, inferred = [], "频次未识别", False

    name = _clean_display(text) or text
    return {
        "raw": text, "name": name, "generic": generic,
        "dose": dose, "slots": slots, "freq_label": label,
        "as_needed": bool(AS_NEEDED.search(low)),
        "unparsed": (not slots) and (not AS_NEEDED.search(low)),
        "inferred": inferred,
        "every_other": every_other,
        "weekly": weekly,
    }


def build_schedule(meds: list) -> dict:
    parsed = []
    for m in meds or []:
        if isinstance(m, dict):
            raw = str(m.get("raw") or m.get("name") or "")
            generic = m.get("generic")
            source = m.get("source") or ""
            override = m.get("slot")
        else:
            raw, generic, source, override = str(m), None, "", None
        if not raw.strip():
            continue
        item = parse_med(raw, generic)
        item["kind"] = classify_kind(item.get("name") or raw, source)
        if override == "prn":
            item.update({"slots": [], "as_needed": True, "unparsed": False, "freq_label": "按需（手动指定）"})
        elif override in SLOT_KEYS:
            item.update({"slots": [override], "as_needed": False, "unparsed": False, "freq_label": "手动指定"})
        parsed.append(item)

    by_slot: dict[str, list] = {k: [] for k in SLOT_KEYS}
    as_needed, unparsed = [], []
    for item in parsed:
        if item["as_needed"]:
            as_needed.append(item)
        elif item["unparsed"]:
            unparsed.append(item)
        else:
            for key in item["slots"]:
                by_slot.setdefault(key, []).append(dict(item))

    # 同名药在多处出现时提示重复
    counts: dict[str, int] = {}
    for item in parsed:
        counts[item["name"]] = counts.get(item["name"], 0) + 1
    for bucket in list(by_slot.values()) + [as_needed, unparsed]:
        for item in bucket:
            item["dup_count"] = counts.get(item["name"], 1)

    slots = []
    for spec in SLOTS:
        items = by_slot.get(spec["key"], [])
        slots.append({"key": spec["key"], "label": spec["label"], "time": spec["time"], "items": items})

    n_doses = sum(len(v) for v in by_slot.values())
    return {
        "slots": slots,
        "as_needed": as_needed,
        "unparsed": unparsed,
        "stats": {
            "n_meds": len(parsed),
            "n_doses_per_day": n_doses,
            "n_as_needed": len(as_needed),
            "n_unparsed": len(unparsed),
        },
    }
