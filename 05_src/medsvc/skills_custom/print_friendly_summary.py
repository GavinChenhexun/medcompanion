# -*- coding: utf-8 -*-
"""生成一段可直接发给家属/医生的纯文本摘要（适合复制到微信）。"""


def register(skill):
    @skill("print_friendly_summary", "把本次审查结果整理成一段可直接复制到微信的纯文本摘要",
           {"type": "object", "properties": {"findings": {"type": "array"}, "proposals": {"type": "array"}},
            "required": []})
    def _run(args: dict) -> dict:
        findings = args.get("findings") or []
        props = args.get("proposals") or []
        highs = [f for f in findings if f.get("level") == "high"]
        lines = ["【本次用药核查摘要】", f"共发现 {len(findings)} 条风险，其中需要尽快处理 {len(highs)} 条。"]
        for f in highs[:3]:
            lines.append("· " + str(f.get("title")) + "：" + str(f.get("detail") or "")[:60])
        if props:
            lines.append("【可以和医生讨论】")
            for p in props[:3]:
                lines.append("· " + str(p.get("drug") or "") + "：" + str(p.get("action") or "")[:60])
        lines.append("以上由药相安按公开标准核查，具体以医生/药师意见为准。")
        text = "\n".join(lines)
        return {"ok": True, "text": text, "summary": f"已生成 {len(text)} 字摘要，可复制发送"}
    return ["print_friendly_summary"]
