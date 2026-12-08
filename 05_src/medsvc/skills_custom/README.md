# 自己添加技能

把一个 `.py` 文件放进这个目录（文件名不要以 `_` 开头），重启服务即自动加载。
文件里必须有一个 `register(skill)` 函数，用 `skill(...)` 装饰器声明技能：

```python
def register(skill):
    @skill("check_bp", "核对血压药与患者居家血压是否匹配",
           {"type": "object", "properties": {"systolic": {"type": "integer"}}, "required": ["systolic"]})
    def _run(args):
        sbp = int(args["systolic"])
        if sbp < 110:
            return {"ok": True, "summary": f"收缩压 {sbp}，降压药可能需要医生复核"}
        return {"ok": True, "summary": f"收缩压 {sbp}，暂无需处理"}
    return ["check_bp"]
```

约定：
- 技能只输出**事实与提示**，不要给出「停药/改剂量」这类结论；
- 返回必须带 `summary`（界面与轨迹里显示这一行）；
- 参数用 JSON Schema 描述，规划器会按它传参；
- 加载失败不会影响其他技能，控制台会打印原因。

添加完可在「知识库 → 技能」页签看到它，标注来源为「自定义」。
