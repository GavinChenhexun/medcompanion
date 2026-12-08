# -*- coding: utf-8 -*-
"""术语库回归：python -m pytest tests/test_terminology.py -q

只测数据文件与 pure function：不联网、不调模型、不读用户档案。
断言分三类：
① 覆盖：任务点名的药名、诊断、检验、缩写、红旗词都必须查得到；
② 边界：参考区间上下限含在区间内（「刚好 3.5」不算偏低），未知输入返回空而不抛错；
③ 数据卫生：每条带 source、UTF-8 无 BOM、缩写不被拆错、复方不被单方抢走。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from medsvc import terminology as term  # noqa: E402

DATA = ROOT / "medsvc" / "data"
FILES = ["terms_drugs.json", "terms_icd.json", "terms_labs.json",
         "terms_redflags.json", "terms_abbrev.json"]

# 任务点名必须覆盖的 12 个商品名/俗名
REQUIRED_DRUGS = [
    ("络活喜", "氨氯地平"),
    ("拜阿司匹灵", "阿司匹林"),
    ("波立维", "氯吡格雷"),
    ("格华止", "二甲双胍"),
    ("呋塞米", "呋塞米"),
    ("艾司唑仑", "艾司唑仑"),
    ("立普妥", "阿托伐他汀"),
    ("倍他乐克", "美托洛尔"),
    ("蒙诺", "福辛普利"),
    ("代文", "缬沙坦"),
    ("拜糖平", "阿卡波糖"),
    ("泰诺", "对乙酰氨基酚"),
]

REQUIRED_ICD = [
    ("高血压", "I10"),
    ("2型糖尿病", "E11"),
    ("慢性肾脏病", "N18"),
    ("冠心病", "I25"),
    ("脑梗", "I63"),
    ("心衰", "I50"),
    ("COPD", "J44"),
    ("骨质疏松", "M81"),
    ("骨关节炎", "M17"),
    ("高脂血症", "E78"),
]

REQUIRED_LABS = [
    ("K", 3.5, 5.3, "mmol/L"),
    ("NA", 137, 147, "mmol/L"),
    ("HB", 130, 175, "g/L"),
    ("PLT", 125, 350, "×10⁹/L"),
    ("ALB", 40, 55, "g/L"),
    ("SCR", 59, 104, "μmol/L"),
    ("ALT", 9, 50, "U/L"),
    ("GLU", 3.9, 6.1, "mmol/L"),
    ("HBA1C", 4.0, 6.0, "%"),
    ("WBC", 3.5, 9.5, "×10⁹/L"),
]

REQUIRED_ABBREV = [
    ("SBP 160", "收缩压"),
    ("DBP 90", "舒张压"),
    ("SCR 132", "血肌酐"),
    ("eGFR 45", "估算肾小球滤过率"),
    ("HbA1c 7.8", "糖化血红蛋白"),
    ("COPD 稳定期", "慢性阻塞性肺疾病"),
    ("ACS 发作", "急性冠脉综合征"),
]

# 任务点名必须覆盖的 8 类红旗（term 里含关键词即可）
REQUIRED_FLAGS = ["黑便", "呕血", "意识不清", "胸痛", "呼吸困难", "跌倒撞头", "卒中", "急腹症"]

# 与本仓 guard.RED_FLAGS 对齐的标签；不 import guard，避免测试被别处改动牵连
GUARD_LABELS = {"黑便", "呕血", "意识不清", "胸痛", "呼吸困难", "跌倒撞头",
                "疑似卒中", "剧烈腹痛"}

UNKNOWN = ["不存在的药ZZZ", "灵芝孢子粉", "xyz 药", "!!!"]


# ---------------------------------------------------------------- 数据文件


@pytest.mark.parametrize("filename", FILES)
def test_data_file_is_utf8_json_with_entries(filename: str) -> None:
    raw = (DATA / filename).read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"{filename} 带 BOM，Windows 工具会读歪"
    payload = json.loads(raw.decode("utf-8"))
    assert isinstance(payload, dict)
    assert payload.get("version") == term.VERSION
    entries = payload.get("entries")
    assert isinstance(entries, list) and entries, f"{filename} 没有 entries"
    assert len(payload.get("schema") or {}) >= 4, f"{filename} 字段说明太薄"


def test_every_entry_has_source_and_required_fields() -> None:
    for filename, rows, need in (
        ("terms_drugs.json", term.DRUGS, ("alias", "generic", "alias_type")),
        ("terms_icd.json", term.ICD, ("query", "icd10", "cn_name")),
        ("terms_labs.json", term.LABS, ("code", "name", "unit", "low", "high")),
        ("terms_redflags.json", term.RED_FLAGS, ("term", "synonyms", "level", "action")),
        ("terms_abbrev.json", term.ABBREV, ("abbrev", "expand")),
    ):
        assert rows, f"{filename} 没读进来"
        for row in rows:
            assert str(row.get("source") or "").strip(), f"{filename} 有条目缺 source：{row}"
            for field in need:
                assert field in row, f"{filename} 条目缺字段 {field}：{row}"
                if field == "unit" and row.get("code") == "INR":
                    # INR 是比值，无量纲，单位就该是空串，别为了通过检查硬填一个
                    assert row["unit"] == ""
                    continue
                assert row.get(field) not in (None, "", []), f"{filename} 条目缺 {field}：{row}"


def test_coverage_counts() -> None:
    counts = term.source_note()["counts"]
    assert counts["drugs"] >= 50
    assert counts["icd"] >= 30
    assert counts["labs"] >= 15
    assert counts["red_flags"] >= 12
    assert counts["abbrev"] >= 30
    assert counts["total"] >= 150


def test_drug_aliases_are_unique() -> None:
    seen: dict[str, str] = {}
    for row in term.DRUGS:
        key = str(row["alias"]).strip().lower()
        assert key not in seen, f"别名重复：{row['alias']}（{seen.get(key)} 与 {row['generic']}）"
        seen[key] = str(row["generic"])


# ---------------------------------------------------------------- 药名归一


@pytest.mark.parametrize("raw,generic", REQUIRED_DRUGS)
def test_required_brand_names(raw: str, generic: str) -> None:
    hit = term.normalize_drug(raw)
    assert hit, f"{raw} 没认出来"
    assert hit["generic"] == generic
    assert hit["confidence"] >= 0.9
    assert hit["source"], "归一结果要能回溯出处"


@pytest.mark.parametrize("raw,generic", [
    ("拜唐苹", "阿卡波糖"),      # 说明书用字，与误写「拜糖平」同归一
    ("卡博平", "阿卡波糖"),
    ("泰诺林", "对乙酰氨基酚"),
    ("必理通", "对乙酰氨基酚"),
    ("扑热息痛", "对乙酰氨基酚"),
    ("拜新同", "硝苯地平"),
    ("波依定", "非洛地平"),
    ("施慧达", "左旋氨氯地平"),
    ("安博维", "厄贝沙坦"),
    ("洛赛克", "奥美拉唑"),
    ("优甲乐", "左甲状腺素"),
    ("舒乐安定", "艾司唑仑"),    # 不是地西泮
    ("速尿", "呋塞米"),
    ("Norvasc", "氨氯地平"),     # 大小写与英文商品名
])
def test_more_brand_names(raw: str, generic: str) -> None:
    assert term.drug_generic(raw) == generic


@pytest.mark.parametrize("name", ["氨氯地平", "阿卡波糖", "氯吡格雷", "对乙酰氨基酚", "呋塞米"])
def test_generic_name_passes_through(name: str) -> None:
    hit = term.normalize_drug(name)
    assert hit["generic"] == name
    # 通用名也可能以「通用名全称」登记（如 呋塞米 这条本身就说明了剂型与俗名）
    assert hit["alias_type"].startswith("通用名")


def test_compound_is_not_swallowed_by_the_single_ingredient() -> None:
    """泰诺感冒片是复方（酚麻美敏），不能被单方「泰诺」抢走——这是会吃错药的那类错。"""
    assert term.drug_generic("泰诺") == "对乙酰氨基酚"
    assert term.drug_generic("泰诺感冒片") == "酚麻美敏"
    assert term.drug_generic("泰诺感冒片") != term.drug_generic("泰诺")


@pytest.mark.parametrize("raw,generic", [
    ("络活喜5mg", "氨氯地平"),
    ("络活喜 5 mg 每日一次", "氨氯地平"),
    ("拜阿司匹灵肠溶片", "阿司匹林"),
    ("拜阿司匹灵肠溶片100mg", "阿司匹林"),
    ("格华止（盐酸二甲双胍片）", "二甲双胍"),
    ("泰诺林缓释片", "对乙酰氨基酚"),
    ("苯磺酸氨氯地平片", "氨氯地平"),
])
def test_dose_and_dosage_form_are_stripped(raw: str, generic: str) -> None:
    assert term.drug_generic(raw) == generic


def test_drug_result_fields() -> None:
    hit = term.normalize_drug("络活喜")
    for field in ("raw", "generic", "matched", "alias_type", "class", "note", "source",
                  "confidence", "why"):
        assert field in hit
    assert hit["raw"] == "络活喜"
    assert hit["matched"] == "络活喜"
    assert hit["alias_type"] == "商品名"
    assert hit["class"] == "CCB-DHP"


@pytest.mark.parametrize("raw", UNKNOWN)
def test_unknown_drug_returns_empty_without_raising(raw: str) -> None:
    assert term.normalize_drug(raw) == {}
    assert term.drug_generic(raw) == ""


@pytest.mark.parametrize("raw", ["", "   ", None, 0])
def test_empty_drug_input_returns_empty(raw) -> None:
    assert term.normalize_drug(raw) == {}
    assert term.drug_generic(raw) == ""


# ---------------------------------------------------------------- ICD-10


@pytest.mark.parametrize("name,code", REQUIRED_ICD)
def test_required_icd_lookups(name: str, code: str) -> None:
    hit = term.icd_lookup(name)
    assert hit, f"{name} 没查到"
    assert hit["icd10"] == code
    assert hit["cn_name"]
    assert hit["source"]


@pytest.mark.parametrize("name,code", [
    ("高血压病", "I10"),
    ("原发性高血压", "I10"),
    ("慢阻肺", "J44"),
    ("慢性阻塞性肺疾病", "J44"),
    ("心衰", "I50"),
    ("心力衰竭", "I50"),
    ("脑梗死", "I63"),
    ("缺血性脑卒中", "I63"),
    ("高血脂", "E78"),
    ("血脂异常", "E78"),
    ("CKD", "N18"),
    ("慢性肾功能不全", "N18"),
    ("骨质疏松症", "M81"),
    ("退行性关节炎", "M17"),
    ("T2DM", "E11"),
])
def test_icd_aliases_and_abbreviations(name: str, code: str) -> None:
    assert term.icd_lookup(name)["icd10"] == code


@pytest.mark.parametrize("code", ["I10", "i10", "I10.9", "E11", "N18", "J44"])
def test_icd_lookup_by_code(code: str) -> None:
    hit = term.icd_lookup(code)
    assert hit
    assert hit["icd10"] == code[:3].upper()
    assert hit["why"] == "编码精确匹配"


def test_icd_code_with_subcode_is_flagged() -> None:
    """本库只到三位类目：给亚目码时要说明，不能假装有亚目。"""
    hit = term.icd_lookup("I10.9")
    assert "三位类目" in hit["note"]


def test_icd_longest_name_wins() -> None:
    """「高血压性心脏病」不能落回 I10。"""
    assert term.icd_lookup("高血压性心脏病")["icd10"] == "I11"
    assert term.icd_lookup("高血压")["icd10"] == "I10"
    assert term.icd_lookup("2型糖尿病")["icd10"] == "E11"
    assert term.icd_lookup("糖尿病")["icd10"] == "E14"


@pytest.mark.parametrize("name", ["不存在的病", "高血糖", "", None])
def test_unknown_icd_returns_empty(name) -> None:
    assert term.icd_lookup(name) == {}


# ---------------------------------------------------------------- 参考区间


@pytest.mark.parametrize("code,low,high,unit", REQUIRED_LABS)
def test_required_lab_intervals(code: str, low: float, high: float, unit: str) -> None:
    ref = term.lab_ref(code)
    assert ref, f"{code} 没查到"
    assert ref["low"] == low
    assert ref["high"] == high
    assert ref["unit"] == unit
    assert ref["name"]
    assert ref["source"]


def _inside(ref: dict, value: float) -> bool:
    """区间含上下限：3.5 的钾算正常，不算偏低。"""
    return ref["low"] <= value <= ref["high"]


@pytest.mark.parametrize("code", [c for c, *_ in REQUIRED_LABS])
def test_lab_boundaries_are_inclusive(code: str) -> None:
    ref = term.lab_ref(code)
    low, high = ref["low"], ref["high"]
    step = 0.1 if high < 10 else 1
    assert low < high
    assert _inside(ref, low), f"{code} 下限 {low} 应算在区间内"
    assert _inside(ref, high), f"{code} 上限 {high} 应算在区间内"
    assert not _inside(ref, low - step), f"{code} 略低于下限应判偏低"
    assert not _inside(ref, high + step), f"{code} 略高于上限应判偏高"


def test_lab_ref_text_matches_numbers() -> None:
    ref = term.lab_ref("K")
    assert ref["ref_text"] == "3.5-5.3"
    assert term.lab_ref("NA")["ref_text"] == "137-147"
    assert term.lab_ref("HBA1C")["ref_text"] == "4-6"


@pytest.mark.parametrize("name,code", [
    ("血钾", "K"), ("钾", "K"), ("血钠", "NA"), ("血红蛋白", "HB"),
    ("血小板", "PLT"), ("白蛋白", "ALB"), ("肌酐", "SCR"), ("Scr", "SCR"),
    ("HbA1c", "HBA1C"), ("糖化血红蛋白", "HBA1C"), ("谷丙转氨酶", "ALT"),
    ("空腹血糖", "GLU"), ("白细胞", "WBC"),
])
def test_lab_lookup_by_chinese_name(name: str, code: str) -> None:
    assert term.lab_ref(name)["code"] == code


def test_lab_code_is_case_insensitive() -> None:
    assert term.lab_ref("k")["code"] == "K"
    assert term.lab_ref("hba1c")["code"] == "HBA1C"


def test_lab_sex_specific_bounds_present() -> None:
    assert term.lab_ref("SCR")["sex_high"] == {"F": 84}
    assert term.lab_ref("HB")["sex_low"] == {"F": 115}


def test_lab_critical_values_present() -> None:
    assert term.lab_ref("K")["critical_low"] == 3.0
    assert term.lab_ref("K")["critical_high"] == 6.0
    assert term.lab_ref("PLT")["critical_low"] == 30
    assert term.lab_ref("INR")["high_therapeutic"] == 3.0


@pytest.mark.parametrize("name", ["不存在", "XYZ", "", None])
def test_unknown_lab_returns_empty(name) -> None:
    assert term.lab_ref(name) == {}


# ---------------------------------------------------------------- 缩写展开


@pytest.mark.parametrize("text,expect", REQUIRED_ABBREV)
def test_required_abbrev_expansions(text: str, expect: str) -> None:
    out = term.expand_abbrev(text)
    assert expect in out
    assert text.split()[0] not in out, "默认不该把英文缩写留在句子里"


def test_multiple_abbrev_in_one_sentence() -> None:
    out = term.expand_abbrev("SBP 160/DBP 90，SCR 132，eGFR 45")
    assert out == "收缩压 160/舒张压 90，血肌酐 132，估算肾小球滤过率 45"


def test_abbrev_is_not_split_mid_word() -> None:
    """BPH 不能被拆成「血压H」，HbA1c 不能变成「血红蛋白A1c」，eGFR 不能先中 GFR。"""
    assert term.expand_abbrev("BPH 患者") == "良性前列腺增生 患者"
    assert term.expand_abbrev("HbA1c 7.8") == "糖化血红蛋白 7.8"
    assert term.expand_abbrev("eGFR 45") == "估算肾小球滤过率 45"
    assert term.expand_abbrev("CRP 12，Cr 132") == "C 反应蛋白 12，血肌酐 132"


def test_abbrev_keep_original() -> None:
    out = term.expand_abbrev("SBP 160", keep=True)
    assert out == "收缩压（SBP） 160"


def test_abbrev_leaves_plain_chinese_alone() -> None:
    text = "今天胃口一般，夜里起了两次，问他哪里不舒服说不上来。"
    assert term.expand_abbrev(text) == text


@pytest.mark.parametrize("text", ["", None, "   "])
def test_abbrev_empty_input(text) -> None:
    """空输入原样返回，不抛错；纯空白里没有缩写，自然也不该被改动。"""
    assert term.expand_abbrev(text or "") == (text or "")


# ---------------------------------------------------------------- 红旗词


def test_red_flag_terms_cover_required() -> None:
    terms = [r["term"] for r in term.red_flag_terms()]
    joined = " ".join(terms)
    for want in REQUIRED_FLAGS:
        assert want in joined, f"红旗词缺：{want}"
    assert len(terms) >= 12


def test_red_flag_terms_have_action_and_level() -> None:
    for row in term.red_flag_terms():
        assert row["level"] in {"急诊", "尽快就医", "门诊面诊"}
        assert len(row["action"]) >= 8, f"{row['term']} 的处置口径太短，念给家属听不够用"
        assert row["source"]
        assert len(row["synonyms"]) >= 2, f"{row['term']} 缺口语同义说法"


def test_red_flag_guard_labels_are_known() -> None:
    labels = {r["guard_label"] for r in term.red_flag_terms() if r["guard_label"]}
    assert labels <= GUARD_LABELS
    assert {"黑便", "呕血", "意识不清", "胸痛", "呼吸困难", "跌倒撞头"} <= labels


@pytest.mark.parametrize("text,expect", [
    ("我妈今天拉黑屎", "黑便"),
    ("大便发黑两天了", "黑便"),
    ("早上呕吐物是咖啡色的", "呕血"),
    ("叫不醒，喊了半天没反应", "意识不清"),
    ("说胸口疼，出了汗", "胸痛"),
    ("走两步就喘不上气", "呼吸困难"),
    ("昨天摔了一跤，磕到头", "跌倒撞头"),
    ("一边手脚没劲，说话含糊", "卒中样表现"),
    ("肚子疼得打滚", "急腹症（剧烈腹痛）"),
])
def test_find_red_flags_from_colloquial(text: str, expect: str) -> None:
    hits = term.find_red_flags(text)
    assert expect in [h["term"] for h in hits], f"{text} 应命中 {expect}，实际 {hits}"


def test_find_red_flags_none_found() -> None:
    assert term.find_red_flags("今天胃口不错，睡得也好") == []


@pytest.mark.parametrize("text", ["", None, "   "])
def test_find_red_flags_empty(text) -> None:
    assert term.find_red_flags(text) == []


def test_red_flag_terms_returns_copy() -> None:
    """表会被多处读，改返回值不能污染模块状态。"""
    first = term.red_flag_terms()
    first[0]["term"] = "被改过"
    first[0]["synonyms"].append("被加过")
    second = term.red_flag_terms()
    assert second[0]["term"] == "黑便"
    assert "被加过" not in second[0]["synonyms"]


# ---------------------------------------------------------------- 来源说明


def test_source_note_shape() -> None:
    note = term.source_note()
    assert note["version"] == term.VERSION
    assert note["updated"] == term.UPDATED
    assert note["disclaimer"]
    counts = note["counts"]
    assert counts["drugs"] == len(term.DRUGS)
    assert counts["icd"] == len(term.ICD)
    assert counts["labs"] == len(term.LABS)
    assert counts["red_flags"] == len(term.RED_FLAGS)
    assert counts["abbrev"] == len(term.ABBREV)
    assert len(note["files"]) == len(FILES)


def test_source_note_lists_real_sources() -> None:
    names = " ".join(s["name"] for s in term.source_note()["sources"])
    urls = " ".join(s.get("url", "") for s in term.source_note()["sources"])
    assert "THUOCL" in names
    assert "ICD-10" in names
    assert "说明书" in names
    assert "github.com/thunlp/THUOCL" in urls
    for src in term.source_note()["sources"]:
        assert src["used_for"], "每个来源都要写清楚用来干什么"


# ---------------------------------------------------------------- 约束


def test_module_does_not_use_network_or_new_deps() -> None:
    """术语库是纯函数层：不联网、不引入第三方依赖。"""
    source = (ROOT / "medsvc" / "terminology.py").read_text(encoding="utf-8")
    banned = ("requests", "httpx", "aiohttp", "urllib", "socket", "openai", "pypinyin")
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            for name in banned:
                assert name not in stripped, f"terminology.py 引入了不该有的依赖：{stripped}"


def test_reload_terms_keeps_counts() -> None:
    before = term.source_note()["counts"]
    after = term.reload_terms()
    assert after["drugs"] == before["drugs"]
    assert after["labs"] == before["labs"]
    assert after["drugs"] > 0
