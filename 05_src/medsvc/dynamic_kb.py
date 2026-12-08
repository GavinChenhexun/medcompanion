# -*- coding: utf-8 -*-
"""动态知识库：按问题实时检索 PubMed 最新文献，给 Agent 当外部证据。

只做三件事：检索、缓存、把摘要整理成可追溯的中文材料。
不在这里下诊断、不改药；所有结论都带 PMID 链接。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

CACHE_DIR = Path.home() / ".anxin" / "kb_cache"
BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
UA = "MedCompanion/2.1 (dynamic knowledge base; contact: local)"

# 中文口语 → PubMed 主题词。命中多个时取最具体的几个，避免检索式过宽。
TERMS = {
    "血压": '"hypertension"[tiab] OR "blood pressure"[tiab]',
    "高血压": '"hypertension"[tiab] OR "blood pressure"[tiab]',
    "血糖": '"diabetes mellitus, type 2"[tiab] OR "glycemic control"[tiab] OR "blood glucose"[tiab]',
    "糖尿病": '"diabetes mellitus, type 2"[tiab] OR "diabetes"[tiab]',
    "血钾": '"potassium"[tiab] OR "hypokalemia"[tiab]',
    "肌酐": '"renal insufficiency, chronic"[tiab] OR "creatinine"[tiab]',
    "肾": '"renal insufficiency, chronic"[tiab] OR "chronic kidney disease"[tiab]',
    "阿司匹林": '"aspirin"[tiab]',
    "氯吡格雷": '"clopidogrel"[tiab]',
    "波立维": '"clopidogrel"[tiab]',
    "华法林": '"warfarin"[tiab]',
    "他汀": '"hydroxymethylglutaryl-CoA reductase inhibitors"[tiab] OR "statin"[tiab]',
    "二甲双胍": '"metformin"[tiab]',
    "格华止": '"metformin"[tiab]',
    "睡眠": '"sleep"[tiab] OR "sleep initiation and maintenance disorders"[tiab]',
    "失眠": '"sleep initiation and maintenance disorders"[tiab] OR "insomnia"[tiab]',
    "跌倒": '"accidental falls"[tiab] OR "falls"[tiab]',
    "痴呆": '"dementia"[tiab] OR "cognitive dysfunction"[tiab]',
    "心衰": '"heart failure"[tiab]',
    "房颤": '"atrial fibrillation"[tiab]',
    "多重用药": '"polypharmacy"[tiab] OR "inappropriate prescribing"[tiab]',
    "用药": '"drug therapy"[tiab] OR "prescribing"[tiab]',
    "饮食": '"diet"[tiab] OR "nutrition"[tiab]',
    "运动": '"exercise"[tiab] OR "physical activity"[tiab]',
    "老年": '"aged"[MeSH Terms] OR "elderly"[tiab]',
}


def _query(question: str) -> str:
    q = str(question or "")
    picked = []
    for key, term in TERMS.items():
        if key in q:
            picked.append(term)
    # 去重，最多 3 组，避免 OR 太散
    seen = []
    for term in picked:
        if term not in seen:
            seen.append(term)
    topic = " OR ".join(f"({t})" for t in seen[:3]) if seen else '("aged"[MeSH Terms] OR "elderly"[tiab])'
    return (f"({topic}) AND (aged[MeSH Terms] OR elderly[tiab] OR older[tiab]) "
            f"AND hasabstract[text] AND english[lang] AND (\"2019\"[dp] : \"2026\"[dp])")


def _get(url: str, params: dict, timeout: int = 18) -> bytes:
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={"User-Agent": UA, "Accept": "application/json,application/xml"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _cache_path(key: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / (key + ".json")


def _load_cache(key: str, ttl: float = 86400) -> list[dict] | None:
    p = _cache_path(key)
    try:
        if time.time() - p.stat().st_mtime > ttl:
            return None
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_cache(key: str, rows: list[dict]) -> None:
    try:
        _cache_path(key).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def search(question: str, limit: int = 4) -> list[dict]:
    """检索 PubMed，返回带摘要与链接的文献；失败返回空列表，不抛给对话。"""
    query = _query(question)
    key = hashlib.sha1((query + str(limit)).encode("utf-8")).hexdigest()[:20]
    cached = _load_cache(key)
    if cached is not None:
        return cached[:limit]
    try:
        es = json.loads(_get(f"{BASE}/esearch.fcgi", {
            "db": "pubmed", "term": query, "retmax": max(limit * 2, 6),
            "retmode": "json", "sort": "relevance",
        }))
        ids = [str(x) for x in (es.get("esearchresult", {}).get("idlist") or [])]
        if not ids:
            return []
        xml = _get(f"{BASE}/efetch.fcgi", {
            "db": "pubmed", "id": ",".join(ids), "retmode": "xml",
        })
    except Exception:
        return []
    rows = []
    try:
        root = ET.fromstring(xml)
        for art in root.findall(".//PubmedArticle"):
            pmid = art.findtext(".//PMID") or ""
            title = "".join(art.find(".//ArticleTitle").itertext()).strip() if art.find(".//ArticleTitle") is not None else ""
            journal = art.findtext(".//Journal/Title") or art.findtext(".//MedlineTA") or ""
            year = art.findtext(".//JournalIssue/PubDate/Year") or ""
            if not year:
                year = (art.findtext(".//JournalIssue/PubDate/MedlineDate") or "")[:4]
            abstract = " ".join("".join(x.itertext()) for x in art.findall(".//Abstract/AbstractText")).strip()
            doi = ""
            for aid in art.findall(".//ArticleId"):
                if (aid.get("IdType") or "").lower() == "doi":
                    doi = (aid.text or "").strip()
                    break
            pubtypes = [("".join(x.itertext()) or "").strip() for x in art.findall(".//PublicationType")]
            evidence = "指南/共识" if any("Guideline" in x or "Consensus" in x for x in pubtypes) else \
                       "系统综述/Meta" if any("Meta-Analysis" in x or "Systematic Review" in x for x in pubtypes) else \
                       "随机对照" if any("Randomized Controlled Trial" in x for x in pubtypes) else "研究"
            rows.append({
                "pmid": pmid, "title": title, "journal": journal, "year": year,
                "doi": doi, "abstract": abstract[:1200], "evidence": evidence,
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
            })
    except Exception:
        return []
    # 近三年、指南/综述优先
    def score(r: dict) -> float:
        try:
            age = 2026 - int(r.get("year") or 0)
        except Exception:
            age = 9
        s = max(0.0, 1.0 - age * 0.12)
        s += 0.35 if "指南" in r.get("evidence", "") else 0.2 if "综述" in r.get("evidence", "") else 0
        return s
    rows.sort(key=score, reverse=True)
    rows = rows[:limit]
    _save_cache(key, rows)
    return rows


def brief(question: str, limit: int = 3, explain: bool = False) -> str:
    """把检索结果压成一段可直接给用户看的中文材料。

    explain=True 时让模型在“只许用这几条摘要”的约束下写成中文解释；
    失败了就退回英文摘要清单，不编造。
    """
    rows = search(question, limit=limit)
    if not rows:
        return ""
    src = []
    for i, r in enumerate(rows, 1):
        ab = re.sub(r"\s+", " ", r.get("abstract") or "")[:900]
        src.append(f"[{i}] PMID {r['pmid']} | {r['title']} | {r['journal']} {r['year']} | {r['evidence']}\n{ab}")
    if explain:
        try:
            from . import llm
            prompt = ("【用户问题】" + str(question) + "\n\n【PubMed 摘要】\n" + "\n\n".join(src) +
                      "\n\n请用中文解释这些文献和问题有什么关系：先给一句结论，再讲 2-3 条要点，"
                      "每条后面用 [PMID:xxxx] 标注来源；最后一句提醒这是公开文献、不是处方。"
                      "只能使用上面的摘要，不得补充没有出现的数据、药名或剂量；不诊断、不改药。"
                      "总字数 220-320，分 2-3 段，不要用 markdown 列表。")
            out = llm.chat([{"role": "user", "content": prompt}],
                           system="你是药相安的文献研究员，只根据给定摘要作答，严禁编造。",
                           max_tokens=700, timeout=40, tag="kb_explain")
            text = str(out or "").strip()
            if len(text) >= 80 and "```" not in text:
                return text + "\n\n来源：\n" + "\n".join(
                    f"[{i}] {r['title']}（{r['journal']}，{r['year']}）{r['url']}"
                    for i, r in enumerate(rows, 1))
        except Exception:
            pass
    lines = ["我查了 PubMed 最近的公开文献，下面这几条和这次问题最相关（不是处方，具体用药仍按医生和药盒）："]
    for i, r in enumerate(rows, 1):
        ab = re.sub(r"\s+", " ", r.get("abstract") or "")
        ab = ab[:220] + ("…" if len(ab) > 220 else "")
        lines.append(f"{i}. {r['title']}（{r['journal']}，{r['year']}，{r['evidence']}）"
                     f"\n   {ab}\n   {r['url']}")
    return "\n".join(lines)
