# -*- coding: utf-8 -*-
"""生成《知识库编辑模板.xlsx》——用 Excel 维护知识库的入口。

用法：python tools/make_kb_template.py
产出：tools/知识库编辑模板.xlsx（含 4 个 sheet 与表头示例）
"""
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

OUT = Path(__file__).parent / "知识库编辑模板.xlsx"

SHEETS = {
 "药品": ["通用名*", "别名/商品名（用、分隔）", "ATC", "药理类别", "ACB分值(0-3)",
          "是否镇静(1/0)", "低血糖风险(1/0)", "主要肾排(1/0)", "CYP途径", "复方成分（用、分隔）", "备注"],
 "规则": ["规则ID*", "标题*", "匹配-药理组（用、分隔）", "匹配-药物（用、分隔）", "匹配-成分（用、分隔）",
          "触发-最小年龄", "触发-最短疗程(周)", "触发-eGFR小于", "触发-合并用药组（用、分隔）",
          "触发-共病包含（用、分隔）", "风险等级(high/medium/low)", "建议内容*", "出处*"],
 "相互作用": ["A*", "B*", "严重度(contraindicated/major/moderate/minor)*", "机制*", "处理建议*", "出处*"],
 "过敏": ["过敏名*", "显示标签", "匹配-药理组（用、分隔）", "匹配-药物（用、分隔）", "交叉说明", "严重度", "出处"],
}
SAMPLE = {
 "药品": [["依帕司他", "唐林", "A10XA01", "aldose_reductase", 0, 0, 0, 0, "", "", "示例行，可删除"]],
 "规则": [["CUSTOM-EXAMPLE-001", "示例：ACEI 与保钾利尿剂联用需查血钾", "ACEI", "", "",
          65, "", "", "MRA", "", "medium", "联用后 1-2 周复查血钾与肌酐", "药品说明书"]],
 "相互作用": [["依帕司他", "华法林", "moderate", "机制示例：需核对说明书", "监测 INR", "药品说明书"]],
 "过敏": [["磺胺类", "磺胺类过敏", "", "复方磺胺甲噁唑", "与噻嗪类交叉反应弱，需个体化", "contraindicated", "说明书"]],
}

wb = Workbook(); wb.remove(wb.active)
head_fill = PatternFill("solid", fgColor="0E9F7B")
for name, headers in SHEETS.items():
    ws = wb.create_sheet(name)
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = head_fill
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for row in SAMPLE.get(name, []):
        ws.append(row)
    widths = [16, 22, 14, 18, 12, 12, 14, 12, 12, 22, 26, 30, 30, 16]
    for i, w in enumerate(widths[:len(headers)], start=1):
        ws.column_dimensions[chr(64+i)].width = w
    ws.freeze_panes = "A2"
guide = wb.create_sheet("填写说明", 0)
for line in [
  ["知识库编辑模板 · 药相安 MedCompanion"],
  [""],
  ["1. 带 * 的列必填；其余可留空。"],
  ["2. 多值列用中文顿号「、」分隔，例如：BZD、Z-drug。"],
  ["3. 「规则」sheet 里的规则会写入 kb/custom_rules.json，不会覆盖内置的 29 条标准规则。"],
  ["4. 「药品」sheet 按通用名合并：同名更新，不存在则新增。"],
  ["5. 保存后运行： python tools/kb_import.py  → 自动校验并写入 kb/*.json，然后热重载。"],
  ["6. 也可以把这张表发给我，我按 schema 落库并跑回归（22 项测试 + 122 条陷阱召回）。"],
]:
    guide.append(line)
guide.column_dimensions["A"].width = 90
wb.save(OUT)
print("模板已生成:", OUT)
