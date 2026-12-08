# -*- coding: utf-8 -*-
"""过敏录入理解（Agent 技能）：把老人/家属口述的过敏内容判成
「药名 / 药物类别 / 过敏表现（症状）/ 无法判断」，并给出主动追问与可能致敏药物类别。

设计要点
- 真的调模型：提示词里给角色、任务、判定规则、忠实度约束与 6 个 few-shot 例子，
  要求只输出 JSON；解析失败自动回退到内置规则表。
- 任何异常都返回 dict，不抛给上层；llm_calls 记录真实调用次数。
- 结构化返回便于前端做「你是不是想输入 X？」「你描述的是皮疹，可能是…」
"""
from __future__ import annotations

import json
import re

from medsvc import llm

NAME = "allergy_intake"

_SYS_PROMPT = """你是一名老年用药安全药师，负责把家属或老人对「过敏」的口述，整理成结构化过敏史。

输入可能是：药品名、药品类别、过敏表现（症状）、错别字、繁体字、粤语/方言口语、或者与过敏无关的内容。

判定规则（必须严格遵守）：
1. kind 只能是 drug / class / symptom / unknown 四选一：
   - drug：明确的药品通用名或商品名（如 阿司匹林、洛赛克、来得时）
   - class：药物类别或过敏原类别（如 青霉素类、磺胺、头孢、造影剂、NSAIDs）
   - symptom：描述的是过敏表现，而不是药物（如 皮疹、起疹子、全身痒、嘴唇肿、呼吸困难、拉肚子、休克）
   - unknown：与过敏无关或无法判断（如 没有、不清楚、随便）
2. standard：kind=drug 或 class 时给简体中文标准名；kind=symptom 时填空字符串。
3. symptom：kind=symptom 时给规范症状名（皮疹/瘙痒/荨麻疹/血管性水肿/呼吸困难/喘息/腹泻/过敏性休克/发热），否则空字符串。
4. related_classes：kind=symptom 时，列出常见可引起该表现的药物类别（简体，最多 5 个，如 青霉素类、头孢菌素类、磺胺类、NSAIDs、造影剂）；其它 kind 填空数组。
5. followups：给家属的追问短句（最多 3 条，每条 ≤ 20 字），例如「大概多久出现」「停药后是否消退」「当时是否同时吃了别的药」。
6. 忠实度：绝不编造输入里没有的药名；不确定时 standard 填空、confidence ≤ 0.4。
7. 只输出 JSON，不要任何解释、不要 Markdown。

输出格式：
{"kind":"drug|class|symptom|unknown","standard":"简体标准名或空","symptom":"规范症状名或空",
 "related_classes":["..."],"confidence":0.0,"reason":"≤30字依据","followups":["..."]}
"""

_FEWSHOT = [
    ("四環四", {"kind": "class", "standard": "四环素类", "symptom": "", "related_classes": [],
               "confidence": 0.86, "reason": "繁体错字，指四环素类", "followups": ["当时吃了多久？"]}),
    ("阿士匹靈", {"kind": "drug", "standard": "阿司匹林", "symptom": "", "related_classes": [],
                "confidence": 0.95, "reason": "粤语药名", "followups": []}),
    ("起紅疹", {"kind": "symptom", "standard": "", "symptom": "皮疹", "related_classes":
              ["青霉素类", "头孢菌素类", "磺胺类", "NSAIDs"],
              "confidence": 0.9, "reason": "描述为过敏表现", "followups": ["多久出现？", "停药后消退吗？"]}),
    ("嘴唇肿了", {"kind": "symptom", "standard": "", "symptom": "血管性水肿", "related_classes":
               ["ACEI（普利类）", "青霉素类", "NSAIDs"],
               "confidence": 0.88, "reason": "血管性水肿表现", "followups": ["有没有呼吸困难？"]}),
    ("拉肚子", {"kind": "symptom", "standard": "", "symptom": "腹泻", "related_classes":
              ["抗生素（青霉素类/头孢）", "二甲双胍", "PPI"],
              "confidence": 0.7, "reason": "可能是药物不良反应而非过敏", "followups": ["是否伴皮疹或发热？"]}),
    ("没有过敏", {"kind": "unknown", "standard": "", "symptom": "", "related_classes": [],
                "confidence": 0.95, "reason": "表示无过敏", "followups": []}),
]

# 无模型时的内置兜底（症状 → 常见致敏类别）
_SYMPTOM_RULES = [
    (r"疹|荨麻疹|痒|红点|红斑|皮肤", "皮疹", ["青霉素类", "头孢菌素类", "磺胺类", "NSAIDs"]),
    (r"肿|嘴唇|眼皮|喉头", "血管性水肿", ["ACEI（普利类）", "青霉素类", "NSAIDs"]),
    (r"呼吸|喘|气短|憋", "呼吸困难", ["青霉素类", "NSAIDs", "造影剂"]),
    (r"休克|晕倒|血压低", "过敏性休克", ["青霉素类", "造影剂", "头孢菌素类"]),
    (r"拉肚|腹泻|肚子", "腹泻", ["抗生素（青霉素类/头孢）", "二甲双胍"]),
    (r"发热|发烧", "发热", ["抗生素", "别嘌醇", "抗癫痫药"]),
]
_NONE_WORDS = re.compile(r"^(没有|无|没|不清楚|不知道|无过敏史|none|no)$")
_CLASS_SUFFIX = re.compile(r"(类|族|类药|类药物)$")


def _parse_json(text: str) -> dict | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    try:
        return json.loads(raw)
    except Exception:
        pass
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _normalize(data: dict, typed: str) -> dict:
    kind = str(data.get("kind") or "").strip().lower()
    if kind not in ("drug", "class", "symptom", "unknown"):
        kind = "unknown"
    standard = str(data.get("standard") or "").strip()
    symptom = str(data.get("symptom") or "").strip()
    if kind == "class" and standard and not _CLASS_SUFFIX.search(standard):
        standard = standard + "类" if len(standard) <= 8 else standard
    try:
        confidence = float(data.get("confidence") or 0)
    except Exception:
        confidence = 0.0
    related = [str(x).strip() for x in (data.get("related_classes") or []) if str(x).strip()][:5]
    followups = [str(x).strip() for x in (data.get("followups") or []) if str(x).strip()][:3]
    return {
        "typed": typed, "kind": kind, "standard": standard, "symptom": symptom,
        "related_classes": related, "confidence": round(min(max(confidence, 0.0), 1.0), 2),
        "reason": str(data.get("reason") or "")[:60], "followups": followups,
    }



_SYMPTOM_CANON = [
    (r"嘔|呕", "呕吐"),
    (r"頭暈|头晕|眩暈|眩晕|天旋地轉", "头晕"),
    (r"頭痛|头痛", "头痛"),
    (r"腹痛|肚子痛|肚子疼|胃痛", "腹痛"),
    (r"胸悶|胸闷|胸痛", "胸闷"),
    (r"心悸|心跳快|心慌", "心悸"),
    (r"腫|肿", "水肿"),
    (r"乏力|沒力|无力", "乏力"),
    (r"意識|意识|昏迷|昏倒", "意识改变"),
]

def _fallback(typed: str) -> dict:
    """无模型/解析失败时的本地判定（仍然能用）。"""
    text = str(typed or "").strip()
    if _NONE_WORDS.match(text):
        return _normalize({"kind": "unknown", "reason": "表示无过敏", "confidence": 0.9}, typed)
    for pattern, symptom, classes in _SYMPTOM_RULES:
        if re.search(pattern, text):
            return _normalize({"kind": "symptom", "symptom": symptom, "related_classes": classes,
                               "confidence": 0.7, "reason": "本地症状词表命中",
                               "followups": ["多久出现？", "停药后是否消退？"]}, typed)
    if _CLASS_SUFFIX.search(text) or text in ("青霉素", "头孢", "磺胺", "造影剂"):
        return _normalize({"kind": "class", "standard": text, "confidence": 0.6,
                           "reason": "按药物类别处理"}, typed)
    return _normalize({"kind": "unknown", "confidence": 0.3, "reason": "本地无法判断"}, typed)


def _ask_for(item: dict) -> str:
    kind = item["kind"]
    if kind == "drug":
        return f"你是不是想输入「{item['standard']}」？"
    if kind == "class":
        return f"你是不是想输入「{item['standard']}」？"
    if kind == "symptom":
        cls = "、".join(item["related_classes"][:3])
        tail = f"（常见于 {cls} 等药）" if cls else ""
        return f"你描述的是过敏表现「{item['symptom']}」{tail}，要记录为过敏史吗？"
    return ""


def register(skill):
    @skill(NAME,
           "把老人/家属口述的过敏内容判成药名/药物类别/过敏表现/无法判断，并给出追问建议（调用大模型，JSON 输出）",
           {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    def _run(args):
        counter = {"calls": 0}
        typed = str((args or {}).get("text") or "").strip()
        if not typed:
            return {"ok": True, "items": [], "llm_calls": 0, "summary": "未提供过敏描述"}

        item = None
        status = {}
        try:
            status = llm.status() or {}
        except Exception:
            status = {}
        if status.get("available"):
            examples = "\n".join(
                f"输入：{inp}\n输出：{json.dumps(out, ensure_ascii=False)}" for inp, out in _FEWSHOT
            )
            prompt = (f"请按规则判断下面这条过敏史口述。\n\n示例：\n{examples}\n\n"
                      f"待判断输入：{typed}\n输出：")
            try:
                text = llm.chat([{"role": "user", "content": prompt}],
                                system=_SYS_PROMPT, timeout=45, max_tokens=500)
                counter["calls"] += 1
                data = _parse_json(text)
                if isinstance(data, dict):
                    item = _normalize(data, typed)
            except Exception:
                item = None
        if item is None:
            item = _fallback(typed)

        # 症状类兜底：模型有时只给 kind 不给 symptom；再用本地词表补一次
        if item.get("kind") == "symptom" and not item.get("symptom"):
            raw = typed.replace("了", "").replace("的", "").strip()
            hit = None
            for pattern, canon in _SYMPTOM_CANON:
                if re.search(pattern, raw):
                    hit = canon
                    break
            item["symptom"] = hit or raw[:12]
            item["ask"] = _ask_for(item)
        item["ask"] = _ask_for(item)
        summary = {
            "drug": f"识别为药品：{item['standard']}",
            "class": f"识别为药物类别：{item['standard']}",
            "symptom": f"识别为过敏表现：{item['symptom']}",
            "unknown": "未能识别为具体过敏源",
        }[item["kind"]]
        if counter["calls"]:
            summary += f"；AI 调用 {counter['calls']} 次"
        return {"ok": True, "items": [item], "llm_calls": counter["calls"], "summary": summary}
