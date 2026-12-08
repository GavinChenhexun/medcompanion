# 药相安 MedCompanion · AI 家庭健康顾问团

对话式的家庭健康顾问团：六位 AI 顾问（健康顾问 / 药师 / 营养师 / 康复师 / 慢病管理 / 陪伴）加按药单临时组建的专科顾问，
对同一个问题各自判断、投票，由主持收成一段老人能听懂的话；档案与长期记忆跨会话保留，
每日报告生成一页 A4 PDF，可发到企业微信群给子女。

药事判断仍由确定性规则引擎给出：**重复用药 / 相互作用 / 老年人不适宜用药 / 肾功能剂量 / 过敏联动 / 主成分重复 / 给药途径**，
再由技能调度补充红旗信号、跌倒风险、减药候选与家属沟通材料。

入口：
- `/` 顾问团对话（v2.0 首页）
- `/classic` 旧的规则审查台（药单录入、排班、风险三层卡片、Agent 轨迹）

> 复旦大学「未来智造」智能体大赛 · 初赛参赛作品
> 技术栈：Python 3.10+ / FastAPI / uvicorn；单页原生 JS 前端（无构建依赖）；大模型可选（DeepSeek），不配 Key 也能完整演示。

> 版本迭代记录见项目根目录 **06_更新日志.md**。

---

## 1. 运行依赖

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | 3.10+（开发用 3.12） | 后端运行时 |
| fastapi | ≥0.110 | Web 接口 |
| uvicorn | ≥0.27 | ASGI 服务器 |
| pypinyin | ≥0.50 | 药名拼音/谐音模糊匹配 |
| pystray + Pillow | 仅桌面打包用 | `desktop.py` 托盘（可选） |

```bash
pip install -r requirements.txt
# 桌面后端打包另需：
pip install -r requirements-desktop.txt   # 若无此文件，pystray/Pillow 可跳过
```

大模型（可选，不配也能跑规则模式）：

```bash
set DEEPSEEK_API_KEY=sk-xxxxxxxx      # Windows CMD
# 或在界面右上角「模型」中填写；配置保存在 ~/.anxin/llm.json
```

---

## 2. 安装与运行

### 2.1 最快：双击一键启动（交付包）

1. 解压整包到 `C:\` 或 `D:\`（如 `C:\MedCompanion`），**不要放桌面/下载**
2. 双击 `一键启动.bat` → 起内置后端 → 等健康检查通过 → 自动开浏览器 `http://127.0.0.1:8017/`
3. 停止：双击 `重启服务.bat`，或任务管理器结束 `MedCompanionBackend.exe`

### 2.2 源码运行

```bash
cd 04_src
pip install -r requirements.txt
python -m uvicorn medsvc.app:app --host 127.0.0.1 --port 8017
```

浏览器打开 <http://127.0.0.1:8017>。Windows 也可直接双击 `run_demo.bat` / `一键启动.bat`（自动装依赖 + 起服务 + 开浏览器）。

局域网/手机访问：把 `--host` 改成 `0.0.0.0`，用 `ipconfig` 查本机 IPv4 后访问 `http://<IP>:8017`（首次需允许防火墙）。

### 2.3 打包成 exe（可选）

```bash
cd 04_src
python -m PyInstaller --noconfirm --clean --onedir --noconsole --name MedCompanionBackend ^
  --icon assets/MedCompanion.ico --add-data "medsvc;medsvc" --add-data "assets;assets" ^
  --hidden-import pypinyin --hidden-import pypinyin.pinyin_dict desktop.py
```

产物在 `dist/MedCompanionBackend/`，配合 `一键启动.bat` 即可分发。

---

## 3. 目录结构

```
04_src/
├── 一键启动.bat / run_demo.bat   # 一键启动（源码方式）
├── desktop.py                    # 桌面后端入口（--no-window / --quiet / --port）
├── requirements.txt              # 运行依赖
├── assets/                       # logo / 图标
├── medsvc/
│   ├── app.py                    # 路由：health/diag/analyze/agent/chat/schedule/allergy_suggest/fuzzy_terms
│   ├── engine.py                 # 规则引擎（重复/DDI/PIM/肾功能/过敏/检验）
│   ├── normalize.py              # 药名归一（繁体/粤语/错别字/谐音/拼音）
│   ├── schedule.py               # 七时段时间表 + 频次解析 + 剂型
│   ├── agent.py / planner.py     # Agent 循环（LLM 规划 + 技能调度 + 观察）
│   ├── kb/                       # 知识库：429 药 / 31 规则 / 53 DDI / 方言别名 / 化验
│   ├── skills_custom/            # 技能实现（过敏伞、主成分、剂型、安全网…）
│   └── web/index.html            # 单页界面（原生 JS）
├── tests/                        # 73 项自动化测试（pytest / unittest）
└── tools/                        # 诊断、KB 维护、模糊矩阵、批量生成
```

---

## 4. 测试与验证

```bash
cd 04_src
python -m pytest tests -q                    # 全量测试
python tools/fuzzy_agent_matrix.py           # 模糊识别 Agent 矩阵（需后端已启动）
python tools/diagnose.py                     # 运维自检（端口/后端/日志/模型）
```

模糊识别矩阵覆盖：繁体药名、粤语/港台口语、错别字/谐音、商品名、复方药、过敏类别、过敏症状描述；
**药名与过敏条目批量走 `/api/agent`**（真实 LLM 规划与技能调用），症状走 `/api/allergy_suggest`。

---

## 5. 主要接口

| 接口 | 说明 |
|---|---|
| `GET /api/health` | 健康检查：药数/规则数/模型状态 |
| `GET /api/diag` | 运维自检：uptime、KB、技能数、模型调用次数与耗时、最近错误 |
| `POST /api/agent` | Agent 审查：技能调度 + 过敏/主成分/剂型联动，返回 `llm_calls_total` |
| `POST /api/chat` | 问一问：同步当前药单、过敏史、基础病、上次审查结论 |
| `POST /api/schedule` | 七时段排班 + 给药途径（注射/吸入/外用/口服） |
| `POST /api/allergy_suggest` | 过敏口述理解（药名/类别/症状）+ 主动追问 |
| `POST /api/fuzzy_terms` | 繁体/粤语/错别字药名 → 通用名候选 |
| `POST /api/ocr` | 药盒/体检单图片识别（需模型 Key） |

---

## 6. 常见问题

| 现象 | 处理 |
|---|---|
| 双击 bat 没反应 / 浏览器没弹 | 手动访问 <http://127.0.0.1:8017/>；或跑 `诊断.bat` 看报告 |
| 8017 被占用 | 双击 `重启服务.bat`；仍不行结束旧 `MedCompanionBackend.exe` |
| 杀毒报毒 | PyInstaller 常见误报，加信任/白名单 |
| 解压后缺 backend | 重新完整解压，不要只拖出单个文件 |
| 模型不工作 | 检查 Key；不配 Key 时自动走规则模式（功能仍完整） |
| 想改端口 | `desktop.py --port 8020`；bat 里改 `--port` 后重启 |

---

## 7. 声明

本工具为用药安全辅助工具，**不构成诊断或处方**。任何停药、换药、调整剂量都必须由医生或药师决定。
