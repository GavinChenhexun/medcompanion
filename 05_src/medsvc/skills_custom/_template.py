# -*- coding: utf-8 -*-
"""自定义技能模板（注意：要引用知识库请写 `from medsvc import kb`，不要用相对导入）：复制这个文件改名（不要以 _ 开头）就能被自动加载。

register(skill) 里用 skill 装饰器声明：名字、给规划器看的描述、JSON Schema 参数。
执行函数收到 args（dict），返回 dict；**必须**包含 "summary" 一行观察结果。
"""


def register(skill):
    @skill("my_skill", "一句话说明这个技能做什么（规划器会读这句话）",
           {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    def _run(args: dict) -> dict:
        text = str(args.get("text", ""))
        return {"ok": True, "summary": f"处理了 {len(text)} 个字"}
    return ["my_skill"]
