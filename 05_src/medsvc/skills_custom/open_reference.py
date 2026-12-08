# -*- coding: utf-8 -*-
"""系统工具技能：调起浏览器打开权威药品/指南页面（域名白名单）。

用途：家属追问「这个药到底干什么用的」，Agent 直接打开药监局或权威用药说明页面，
而不是让模型凭记忆编一段。
"""
from __future__ import annotations

import webbrowser

WHITELIST = {
    "nmpa.gov.cn": "国家药监局（查批号、说明书）",
    "dayi.org.cn": "用药助手（药品说明书）",
    "msdmanuals.cn": "默沙东诊疗手册（面向家属的通俗版）",
    "drugs.dxy.cn": "丁香园用药参考",
    "nhc.gov.cn": "国家卫健委（政策与指南）",
}

TARGETS = {
    "说明书": "https://www.dayi.org.cn/",
    "药监局": "https://www.nmpa.gov.cn/",
    "默沙东": "https://www.msdmanuals.cn/",
    "指南": "https://www.nhc.gov.cn/",
}


def register(skill):
    @skill("open_reference",
           "打开权威药品/指南网页（国家药监局、用药助手、默沙东诊疗手册、卫健委）",
           {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]})
    def _run(args: dict) -> dict:
        key = str(args.get("target") or "").strip()
        url = TARGETS.get(key)
        if url is None and key.startswith("https://"):
            host = key.split("/")[2].lower()
            if any(host.endswith(w) for w in WHITELIST):
                url = key
        if not url:
            return {"ok": False,
                    "summary": "只能打开：" + "、".join(TARGETS.keys()) + "（或白名单域名链接）"}
        try:
            webbrowser.open(url)
        except Exception as exc:
            return {"ok": False, "summary": f"打不开浏览器：{exc}"}
        return {"ok": True, "url": url, "summary": f"已在浏览器打开：{key}（{url}）"}
    return ["open_reference"]
