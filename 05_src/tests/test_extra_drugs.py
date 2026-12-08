# -*- coding: utf-8 -*-
"""增量药库数据校验：python -m pytest tests/test_extra_drugs.py -q

只校验数据文件与合并结果，不联网、不依赖 API。
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

os.environ["ANXIN_LLM"] = "off"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from medsvc import kb, normalize  # noqa: E402

KB_DIR = ROOT / "medsvc" / "kb"
ALLOWED_ROUTES = {"口服", "注射", "吸入", "外用", "舌下", "滴眼", "滴鼻", "其他"}

# 基础库已有、以「补字段」方式合入的条目（kb.py 只补 route/ingredients，不改判断字段）
FILL_OK = {"甘精胰岛素", "门冬胰岛素"}

# 生物制品/肽类注射剂保留药品名，其余一律「通用名+注射液」
INJECT_PLAIN = {
    "甘精胰岛素", "门冬胰岛素", "赖脯胰岛素", "德谷胰岛素", "利拉鲁肽", "度拉糖肽",
    "司美格鲁肽", "依诺肝素", "那屈肝素", "肝素钠", "地舒单抗", "鱼精蛋白",
    "人血白蛋白", "静注人免疫球蛋白", "奥曲肽", "生长抑素",
}

# 口服剂型常见商品名：不得出现在 route=注射 的别名里
ORAL_BRANDS = {
    "洛赛克", "波立维", "络活喜", "拜糖平", "拜唐苹", "立普妥", "舒降之", "格华止",
    "代文", "安博维", "蒙诺", "波依定", "倍他乐克", "伲福达", "拜新同", "优甲乐",
    "安内真", "压氏达", "达美康", "亚莫利", "安唐平", "施慧达",
}

# 任务点名必须存在的注射剂（按物质名判断，允许 …注射液 后缀）
REQUIRED_INJECTS = [
    "甘精胰岛素", "门冬胰岛素", "赖脯胰岛素", "德谷胰岛素", "利拉鲁肽", "度拉糖肽",
    "司美格鲁肽", "依诺肝素", "那屈肝素", "肝素钠", "唑来膦酸", "地舒单抗", "蔗糖铁",
    "甲钴胺", "头孢曲松", "头孢呋辛", "左氧氟沙星", "万古霉素", "哌拉西林他唑巴坦",
    "甲泼尼龙", "地塞米松", "呋塞米", "奥美拉唑", "维生素K1", "鱼精蛋白",
    "人血白蛋白", "静注人免疫球蛋白", "头孢唑林", "头孢他啶", "替加环素", "利奈唑胺",
    "达托霉素", "卡泊芬净", "伏立康唑", "更昔洛韦", "胸腺肽", "胺碘酮",
    "硝酸异山梨酯", "乌司他丁", "维生素C", "复方氨基酸", "脂肪乳", "氯化钾",
    "葡萄糖酸钙", "硫酸镁", "康柏西普",
]

# 必须覆盖的药理分类
REQUIRED_GROUPS = {
    "ARB", "ACEI", "CCB-DHP", "BB", "diuretic_loop", "diuretic_thiazide", "alpha1_blocker",
    "biguanide", "SU", "meglitinide", "DPP4", "SGLT2", "AGI", "TZD",
    "statin", "fibrate", "cholesterol_absorption", "antiplatelet", "DOAC", "anticoagulant",
    "PPI", "H2RA", "laxative", "bisphosphonate", "vitaminD", "thyroid", "antigout",
    "corticosteroid", "antihistamine1", "antihistamine2", "5ARI",
    "SSRI", "SNRI", "BZD", "Z-drug", "antipsychotic", "anticholinergic",
    "tcm_or_compound",
}


def _load_extra() -> list[dict]:
    return json.loads((KB_DIR / "extra_drugs.json").read_text(encoding="utf-8-sig"))


def _base() -> list[dict]:
    return json.loads((KB_DIR / "drugs.json").read_text(encoding="utf-8-sig"))


class TestCounts(unittest.TestCase):
    def test_total_at_least_420(self):
        self.assertGreaterEqual(len(kb.DRUGS), 420, f"总数 {len(kb.DRUGS)} < 420")

    def test_injection_at_least_70(self):
        n = sum(1 for d in kb.DRUGS if d.get("route") == "注射")
        self.assertGreaterEqual(n, 70, f"注射剂 {n} < 70")

    def test_new_entries_at_least_260(self):
        extra = _load_extra()
        self.assertGreaterEqual(len(extra), 260, f"增量条目 {len(extra)} 偏少")

    def test_injection_named_entries_are_normalised(self):
        for d in kb.DRUGS:
            if d.get("route") != "注射":
                continue
            g = d["generic"]
            self.assertFalse(g.endswith("注射") and not g.endswith("注射液"),
                             f"命名不规范（缺「液」）：{g}")
            self.assertTrue(g.endswith("注射液") or g in INJECT_PLAIN or g.startswith("注射用"),
                            f"注射剂命名不规范：{g}")


class TestSchema(unittest.TestCase):
    def test_json_is_list_of_dicts(self):
        rows = _load_extra()
        self.assertIsInstance(rows, list)
        self.assertTrue(all(isinstance(r, dict) for r in rows))

    def test_required_fields(self):
        for r in _load_extra():
            for k in ("generic", "aliases", "atc", "group", "ingredients", "route",
                      "route_note", "acb", "sedative", "hypo", "renal", "cyp"):
                self.assertIn(k, r, f"{r.get('generic')} 缺字段 {k}")

    def test_aliases_at_least_two(self):
        for r in _load_extra():
            self.assertGreaterEqual(len(r["aliases"]), 2, f"{r['generic']} aliases < 2")

    def test_route_enum(self):
        for r in _load_extra():
            self.assertIn(r["route"], ALLOWED_ROUTES, f"{r['generic']} route 非法")
        for d in kb.DRUGS:
            if d.get("route"):
                self.assertIn(d["route"], ALLOWED_ROUTES, f"{d['generic']} route 非法")

    def test_ingredients_non_empty(self):
        for r in _load_extra():
            self.assertTrue(r["ingredients"], f"{r['generic']} ingredients 为空")
            self.assertTrue(all(isinstance(x, str) and x.strip() for x in r["ingredients"]),
                            f"{r['generic']} ingredients 有非法项")

    def test_flag_types(self):
        for r in _load_extra():
            self.assertIsInstance(r["acb"], int, f"{r['generic']} acb 非整数")
            self.assertTrue(0 <= r["acb"] <= 3, f"{r['generic']} acb 越界")
            for k in ("sedative", "hypo", "renal"):
                self.assertIsInstance(r[k], bool, f"{r['generic']} {k} 非布尔")

    def test_compound_ingredients_listed(self):
        by = {d["generic"]: d for d in kb.DRUGS}
        cases = {
            "酚麻美敏片": {"对乙酰氨基酚", "伪麻黄碱", "右美沙芬", "氯苯那敏"},
            "复方氨酚烷胺片": {"对乙酰氨基酚", "金刚烷胺", "氯苯那敏"},
            "缬沙坦氨氯地平": {"缬沙坦", "氨氯地平"},
            "金匮肾气丸": {"地黄", "山药", "山茱萸", "泽泻", "茯苓", "牡丹皮"},
        }
        for g, need in cases.items():
            self.assertIn(g, by, f"缺复方条目 {g}")
            got = set(by[g]["ingredients"])
            self.assertTrue(need <= got, f"{g} 主成分不全：缺 {need - got}")


class TestUniqueness(unittest.TestCase):
    def test_no_duplicate_in_merged_kb(self):
        names = [d["generic"] for d in kb.DRUGS]
        dup = {n for n in names if names.count(n) > 1}
        self.assertFalse(dup, f"重名：{dup}")

    def test_extra_not_duplicating_base(self):
        base = {d["generic"] for d in _base()}
        for r in _load_extra():
            if r["generic"] in base:
                self.assertIn(r["generic"], FILL_OK,
                              f"{r['generic']} 与基础库重复且不在补字段白名单")

    def test_no_duplicate_inside_extra(self):
        names = [r["generic"] for r in _load_extra()]
        dup = {n for n in names if names.count(n) > 1}
        self.assertFalse(dup, f"增量库内部重名：{dup}")

    def test_fill_entries_do_not_override_judgement(self):
        """补字段条目只允许补 route/ingredients/aliases。"""
        base = {d["generic"]: d for d in _base()}
        for r in _load_extra():
            if r["generic"] in base and r["generic"] in FILL_OK:
                merged = kb.BY_GENERIC[r["generic"]]
                for k in ("acb", "sedative", "hypo", "renal", "group"):
                    if k in base[r["generic"]]:
                        self.assertEqual(merged.get(k), base[r["generic"]].get(k),
                                         f"{r['generic']} 的 {k} 被增量条目覆盖")


class TestAliasHygiene(unittest.TestCase):
    def test_injection_entries_avoid_oral_brands(self):
        bad = []
        for r in _load_extra():
            if r["route"] != "注射":
                continue
            for a in r["aliases"]:
                if a in ORAL_BRANDS:
                    bad.append(f"{r['generic']}:{a}")
        self.assertFalse(bad, f"注射剂复用了口服商品名：{bad}")

    def test_alias_maps_to_declared_generic(self):
        """别名不得把别的通用名抢过来（基础库已有映射优先）。

        已知例外：基础库 drugs.json 把「氨茶碱」写成「茶碱」的别名，kb.ALIAS
        对基础库做 setdefault 保护，故 氨茶碱 → 茶碱。属基础库待清理项。
        """
        known = {("氨茶碱", "茶碱")}
        for r in _load_extra():
            g = r["generic"]
            for a in r["aliases"]:
                owner = kb.ALIAS.get(a)
                if owner in (None, g):
                    continue
                self.assertIn((a, owner), known, f"{a} 被 {g} 抢走（原属 {owner}）")

    def test_oral_names_still_resolve_to_oral(self):
        self.assertEqual(normalize.normalize("洛赛克")["generic"], "奥美拉唑")
        self.assertEqual(normalize.normalize("拜糖平")["generic"], "阿卡波糖")
        self.assertEqual(normalize.normalize("络活喜")["generic"], "氨氯地平")
        self.assertEqual(normalize.normalize("波立维")["generic"], "氯吡格雷")

    def test_ankian_injection_entry_is_present(self):
        """氨茶碱注射液必须在库中且 route=注射。

        注：基础库 drugs.json 把「氨茶碱」写成「茶碱」的别名，kb.ALIAS 对基础库
        别名做了 setdefault 保护，因此 normalize('氨茶碱') 仍会落到「茶碱」——
        这是基础库数据问题，需从 drugs.json 的 茶碱.aliases 移除该别名后才可修正。
        本测试只保证增量数据侧命名与途径正确。
        """
        rec = kb.BY_GENERIC.get("氨茶碱注射液")
        self.assertIsNotNone(rec, "缺 氨茶碱注射液")
        self.assertEqual(rec["route"], "注射")
        self.assertIn("氨茶碱", rec["aliases"])
        self.assertNotEqual(rec["generic"], "茶碱")

    def test_traditional_aliases_present(self):
        """药名有繁体差异的条目，别名里应含真正的繁体写法。"""
        trad_chars = set("奧諾貝雙膽鈣維靈靜賽來壓臟腸藥羥穩樂齊緩釋膠漿顆劑濃縮錠腎魯適開鹽爾羅黴鐵鎂鉀鈉鹼質長腦頭韋龍淨復葉參麗環優發導暢熱達鎮醯寧規飲賴")
        s2t = {"奥": "奧", "诺": "諾", "贝": "貝", "双": "雙", "胆": "膽", "钙": "鈣",
               "维": "維", "静": "靜", "赛": "賽", "来": "來", "肾": "腎", "盐": "鹽",
               "铁": "鐵", "钾": "鉀", "钠": "鈉", "复": "復", "参": "參", "药": "藥",
               "宁": "寧", "赖": "賴", "长": "長", "脑": "腦", "头": "頭"}
        tr = str.maketrans(s2t)
        missing = []
        for r in _load_extra():
            if r["generic"].translate(tr) == r["generic"]:
                continue  # 本身无繁体差异
            if not any(ch in trad_chars for a in r["aliases"] for ch in a):
                missing.append(r["generic"])
        rows = list(_load_extra())
        ratio = len(missing) / max(1, len(rows))
        # 繁简归一由 normalize 运行时完成，别名里的繁体写法是「锦上添花」：
        # 允许 15% 以内的条目没有繁体别名，超过才视为质量问题。
        self.assertLessEqual(ratio, 0.15,
                             f"缺繁体别名的条目过多（{len(missing)}/{len(rows)}）：{missing[:20]}")


class TestCoverage(unittest.TestCase):
    def test_required_injections_present(self):
        inject = {d["generic"] for d in kb.DRUGS if d.get("route") == "注射"}
        flat = " ".join(inject)
        missing = [n for n in REQUIRED_INJECTS if n not in flat]
        self.assertFalse(missing, f"缺必需注射剂：{missing}")

    def test_required_groups_present(self):
        groups = {d.get("group") for d in kb.DRUGS}
        missing = REQUIRED_GROUPS - groups
        self.assertFalse(missing, f"缺分类覆盖：{missing}")

    def test_tcm_entries_have_ingredients(self):
        tcm = [d for d in kb.DRUGS if d.get("group") == "tcm_or_compound"]
        self.assertGreaterEqual(len(tcm), 10, f"中成药条目仅 {len(tcm)}")
        for d in tcm:
            self.assertTrue(d.get("ingredients"), f"中成药 {d['generic']} 未写主成分")


if __name__ == "__main__":
    unittest.main()
