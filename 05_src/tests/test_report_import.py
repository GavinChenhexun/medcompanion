# -*- coding: utf-8 -*-
from medsvc import report_import


def test_parse_chinese_lab_report():
    text = """体检日期：2026-12-05
    血钾 3.1 mmol/L
    血红蛋白 96 g/L
    血小板 118 ×10⁹/L
    血肌酐 200 μmol/L
    空腹血糖 7.5 mmol/L
    """
    out = report_import.parse_report(text)
    assert out["date"] == "2026-12-05"
    assert out["values"]["K"] == 3.1
    assert out["values"]["HB"] == 96.0
    assert out["values"]["SCR"] == 200.0
    assert out["count"] >= 4


def test_parse_abbreviated_lab_codes():
    text = "2026/12/05\nK 3.1 mmol/L\nHB 96 g/L\nSCR 200 umol/L\n"
    out = report_import.parse_report(text)
    assert out["date"] == "2026-12-05"
    assert out["values"]["K"] == 3.1
    assert out["values"]["HB"] == 96.0
    assert out["values"]["SCR"] == 200.0


def test_report_without_numbers_is_empty():
    out = report_import.parse_report("这是一份没有数值的报告")
    assert out["count"] == 0
