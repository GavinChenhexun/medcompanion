# -*- coding: utf-8 -*-
"""MedCompanion 运维自检 / 诊断报告生成器。

用法（在 04_src 目录下）：
    python tools/diagnose.py
    python tools/diagnose.py --port 8017
    python tools/diagnose.py --out "D:\\诊断报告.txt"
    python tools/diagnose.py --quiet          # 只写报告，不打印摘要

设计原则：
  * 只用 Python 标准库，不需要 pip 装任何第三方包；
  * 任何一步失败都只标记 [FAIL] 并继续，绝不抛异常中断，保证一定产出报告；
  * 报告为 UTF-8（带 BOM，Windows 记事本可直接打开，不乱码）。

检查项：
  1) 后端端口 8017~8057 监听情况
  2) /api/health 是否 200
  3) /api/diag（版本 / uptime / KB 统计 / 技能数 / 模型状态 / 最近错误 / 端口）
  4) 知识库 drugs/rules/ddi 数量
  5) WebView2 Runtime 是否安装（注册表 + 安装目录双查）
  6) 交付包 exe/DLL 是否齐全
  7) 磁盘剩余空间
  8) 日志文件大小与末尾内容
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPORT_NAME = "诊断报告.txt"
SCAN_START, SCAN_END = 8017, 8057
HTTP_TIMEOUT = 8.0
PORT_TIMEOUT = 0.25
WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

# (显示名, 相对路径, 是否必需, 说明)
KEY_FILES = [
    ("启动器", "MedCompanion.exe", True, "双击入口，C# WebView2 外壳"),
    ("后端", "backend/MedCompanionBackend.exe", True, "FastAPI 内置服务"),
    ("WebView2 核心", "Microsoft.Web.WebView2.Core.dll", True, "缺了打不开窗口"),
    ("WebView2 WinForms", "Microsoft.Web.WebView2.WinForms.dll", False, "界面控件"),
    ("WebView2 Loader", "WebView2Loader.dll", True, "WebView2 引导 DLL"),
]

# 老 Electron 版布局，识别到就走另一套判断
ELECTRON_MARK = "resources/app.asar"


# ---------------------------------------------------------------- 输出小工具
def cprint(text: str = "") -> None:
    """打印到控制台，编码不支持时降级替换，绝不让打印把程序搞崩。"""
    try:
        print(text)
    except Exception:
        try:
            enc = sys.stdout.encoding or "utf-8"
            print(str(text).encode(enc, "replace").decode(enc, "replace"))
        except Exception:
            pass


def human(n) -> str:
    try:
        n = float(n)
    except Exception:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0:
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0
    return "%.1f PB" % n


def dur(sec) -> str:
    try:
        sec = int(float(sec))
    except Exception:
        return "?"
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return "%d 天 %d 小时 %d 分" % (d, h, m)
    if h:
        return "%d 小时 %d 分 %d 秒" % (h, m, s)
    if m:
        return "%d 分 %d 秒" % (m, s)
    return "%d 秒" % s


# ---------------------------------------------------------------- 收集器
class Report:
    """把每一项检查结果收进来，最后统一排版。"""

    def __init__(self) -> None:
        self.blocks = []          # ("sec", 标题) / ("item", 状态, 项目, 详情) / ("raw", 文本)
        self.count = {"OK": 0, "WARN": 0, "FAIL": 0, "SKIP": 0}
        self.problems = []        # (状态, 项目, 详情)

    def section(self, title: str) -> None:
        self.blocks.append(("sec", title))

    def add(self, status: str, item: str, detail: str = "") -> str:
        status = status if status in self.count else "WARN"
        self.count[status] += 1
        self.blocks.append(("item", status, item, detail))
        if status in ("WARN", "FAIL"):
            self.problems.append((status, item, detail))
        return status

    def raw(self, text: str) -> None:
        self.blocks.append(("raw", text.rstrip("\n")))

    def guard(self, item: str, fn, *args) -> str:
        """跑一项检查：fn 返回 (status, detail)；任何异常都变成 FAIL 而不是崩掉。"""
        try:
            status, detail = fn(*args)
        except Exception as e:  # noqa: BLE001 - 诊断脚本必须吞掉所有异常
            status, detail = "FAIL", "检查本身抛异常：%s: %s" % (type(e).__name__, e)
        return self.add(status, item, detail)

    def render(self, meta: dict) -> str:
        out = []
        bar = "=" * 60
        out.append(bar)
        out.append(" MedCompanion 诊断报告")
        out.append(" 生成时间：%s" % meta.get("time", ""))
        out.append(" 报告来源：%s" % meta.get("source", ""))
        out.append(bar)

        n = 0
        for b in self.blocks:
            if b[0] == "sec":
                n += 1
                out.append("")
                out.append("【%s、%s】" % (_cn_num(n), b[1]))
            elif b[0] == "item":
                _, status, item, detail = b
                line = "  [%s] %s" % (status, item)
                if detail:
                    line += "：%s" % detail
                out.append(line)
            else:
                for ln in b[1].splitlines():
                    out.append("      " + ln if ln.strip() else "")

        # ---------------- 结论
        out.append("")
        c = self.count
        total = sum(c.values())
        out.append("【%s、结论】" % _cn_num(n + 1))
        out.append("  共检查 %d 项：OK %d / WARN %d / FAIL %d / SKIP %d"
                   % (total, c["OK"], c["WARN"], c["FAIL"], c["SKIP"]))
        if c["FAIL"]:
            out.append("  结论：发现 %d 项致命问题，需要按下面的建议处理后再交付。" % c["FAIL"])
        elif c["WARN"]:
            out.append("  结论：基本可用，有 %d 项需要留意（不影响主体功能）。" % c["WARN"])
        else:
            out.append("  结论：环境正常，没有发现问题。")

        if self.problems:
            out.append("")
            out.append("  ---- 问题清单与处置建议 ----")
            for status, item, detail in self.problems:
                out.append("  [%s] %s：%s" % (status, item, detail))
                hint = _hint_for(item, detail)
                if hint:
                    out.append("      -> %s" % hint)

        out.append("")
        out.append("  提示：本报告由 tools/diagnose.py 生成，可重复运行；")
        out.append("        报告文件名固定为 %s，每次运行会覆盖。" % REPORT_NAME)
        out.append(bar)
        return "\r\n".join(out) + "\r\n"


def _cn_num(n: int) -> str:
    cn = "零一二三四五六七八九十"
    if 1 <= n <= 10:
        return cn[n]
    if n < 20:
        return "十" + cn[n % 10]
    return str(n)


def _hint_for(item: str, detail: str) -> str:
    """按检查项给出对应的处置建议。"""
    text = item + " " + str(detail)
    if "WebView2" in text:
        return ("装微软 WebView2 Evergreen Runtime（常青版）后重开；"
                "或换一台已装 Edge 的机器。离线安装包与 Evergreen 下载页见《运维说明》第 6 节。")
    if "端口" in text and ("无监听" in str(detail) or "未监听" in str(detail)):
        return ("后端没起来。先看 MedCompanion.log / startup.log 报什么；"
                "再运行《重启服务.bat》；仍不行就换端口：backend\\MedCompanionBackend.exe --no-window --port 8020")
    if "端口" in text and "占用" in str(detail):
        return "netstat -ano | findstr :8017 找到 PID，taskkill /PID <pid> /F，或直接跑《重启服务.bat》。"
    if "/api/health" in text:
        return "服务进程在但不健康：多半是知识库文件或依赖缺失，看 startup.log 末尾的异常栈。"
    if "知识库" in text or "drugs" in text:
        return "知识库数量为 0 说明 kb/*.json 没被读到（解压不全或被删），重新解压整包。"
    if "文件" in text or "exe" in text or "DLL" in text or "启动器" in text:
        return "交付包不完整：重新解压整个 zip；若杀毒软件隔离过，先在杀软里还原并加白名单。"
    if "磁盘" in text:
        return "清理磁盘（临时目录 %TEMP%、%LOCALAPPDATA%\\MedCompanion 下的旧日志）后再启动。"
    if "模型" in text or "llm" in text.lower() or "LLM" in text:
        return "在界面右上「模型」里填 Base URL / 模型名 / API Key 后点「测试连接」；或设 ANXIN_LLM_EAGER=0 走本地规则。"
    return ""


# ---------------------------------------------------------------- 基础探测
def port_open(port: int, timeout: float = PORT_TIMEOUT) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def http_get(url: str, timeout: float = HTTP_TIMEOUT):
    """返回 (状态码 or None, bytes or 错误文本)。不抛异常。"""
    req = urllib.request.Request(url, headers={"User-Agent": "MedCompanion-diagnose/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.getcode(), r.read()
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        except Exception:
            body = b""
        return e.code, body
    except Exception as e:  # noqa: BLE001
        return None, ("%s: %s" % (type(e).__name__, e)).encode("utf-8")


def http_json(url: str, timeout: float = HTTP_TIMEOUT):
    code, body = http_get(url, timeout)
    if code != 200:
        return code, None, body
    try:
        return code, json.loads(body.decode("utf-8", "replace")), body
    except Exception as e:  # noqa: BLE001
        return code, None, ("JSON 解析失败：%s" % e).encode("utf-8")


# ---------------------------------------------------------------- 环境探测
def webview2_install():
    """返回 (版本, 来源)；查不到返回 (None, None)。"""
    try:
        import winreg
    except Exception:
        return None, None

    sub = r"Microsoft\EdgeUpdate\Clients\%s" % WEBVIEW2_GUID
    for hive, prefix, label in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\\" + sub, "HKLM(WOW6432Node)"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\\" + sub, "HKLM"),
        (winreg.HKEY_CURRENT_USER, r"Software\\" + sub, "HKCU"),
    ):
        try:
            with winreg.OpenKey(hive, prefix) as k:
                pv, _ = winreg.QueryValueEx(k, "pv")
                if pv:
                    return str(pv), "注册表 " + label
        except Exception:
            continue

    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if not base:
            continue
        d = Path(base) / "Microsoft" / "EdgeWebView" / "Application"
        try:
            if not d.is_dir():
                continue
            vers = [x.name for x in d.iterdir() if x.is_dir() and x.name[:1].isdigit()]
        except Exception:
            continue
        if vers:
            return sorted(vers)[-1], "安装目录 %s" % d
    return None, None


def list_procs(image: str):
    """用 tasklist 查同名进程，返回 [(pid, 内存)] ；非 Windows 返回 []。"""
    if os.name != "nt":
        return []
    try:
        r = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq " + image, "/FO", "CSV", "/NH"],
            capture_output=True, timeout=15,
        )
        text = r.stdout.decode("utf-8", "replace")
    except Exception:
        return []
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith('"'):
            continue
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 5 and parts[0].lower() == image.lower():
            rows.append((parts[1], parts[4]))
    return rows


def find_package_root(extra_dirs=None):
    """找交付包根目录（含 MedCompanion.exe 的目录）。找不到返回 None。

    只在「脚本自身所在目录 / 当前目录」及其上两层的范围内找，
    不去猜 %LOCALAPPDATA% 或 C:\\ 下的安装副本 —— 否则在源码环境里
    会把别人装好的包误当成"当前交付包"来检查。
    """
    seeds = []
    for d in (extra_dirs or []):
        if d:
            seeds.append(Path(d))
    seeds.append(PATH_TOOLS_DIR)
    seeds.append(Path.cwd())

    cands = []
    for s in seeds:
        try:
            s = s.resolve()
        except Exception:
            continue
        cands.extend([s, s.parent, s.parent.parent])

    seen = set()
    for c in cands:
        try:
            key = str(c).lower()
            if key in seen:
                continue
            seen.add(key)
            if (c / "MedCompanion.exe").is_file():
                return c
        except Exception:
            continue
    return None


def log_candidates(root):
    """列出所有可能的日志/pid 文件。"""
    out = []

    def add(p):
        try:
            p = Path(p)
        except Exception:
            return
        if all(str(p).lower() != str(x).lower() for x in out):
            out.append(p)

    if root:
        add(root / "MedCompanion.log")                      # C# 启动器日志
        add(root / "startup.log")                            # 源码/旧版
        add(root / "backend" / "startup.log")
        add(root / "backend" / "_internal" / "startup.log")  # frozen onedir 后端日志
        add(root / "backend" / "_internal" / "startup.log.1")
        add(root / "backend" / "startup.log.1")
    la = os.environ.get("LOCALAPPDATA")
    if la:
        add(Path(la) / "MedCompanion" / "MedCompanion.log")
        add(Path(la) / "MedCompanion" / "electron.log")       # 老 Electron 版
        add(Path(la) / "MedCompanion" / "startup.log")
        add(Path(la) / "MedCompanion" / "startup.log.1")
    tmp = os.environ.get("TEMP") or os.environ.get("TMP")
    if tmp:
        add(Path(tmp) / "MedCompanion.log")
        add(Path(tmp) / "MedCompanion-startup.log")
        add(Path(tmp) / "MedCompanion-backend.pid")
    # 包目录下的滚动副本
    if root:
        try:
            for p in sorted(root.glob("MedCompanion.log.*")):
                add(p)
        except Exception:
            pass
    return out


def _log_label(p: Path, root) -> str:
    """日志路径的显示名：包内用相对路径，系统目录用 %LOCALAPPDATA%/%TEMP% 缩写。"""
    try:
        if root:
            try:
                return str(p.relative_to(root))
            except ValueError:
                pass
        for env, tag in (("LOCALAPPDATA", "%LOCALAPPDATA%\\"),
                         ("TEMP", "%TEMP%\\"),
                         ("TMP", "%TMP%\\")):
            base = os.environ.get(env)
            if not base:
                continue
            try:
                return tag + str(p.relative_to(base))
            except ValueError:
                continue
    except Exception:
        pass
    return str(p)


def tail_text(path: Path, lines: int = 15):
    """读文件末尾若干行，失败返回 None。"""
    try:
        if not path.is_file():
            return None
        size = path.stat().st_size
        with path.open("rb") as f:
            back = min(size, 64 * 1024)
            f.seek(size - back)
            data = f.read()
        text = data.decode("utf-8", "replace")
        rows = [r for r in text.splitlines() if r.strip()]
        return rows[-lines:]
    except Exception as e:  # noqa: BLE001
        return ["<读取失败：%s>" % e]


def disk_usage(path):
    u = shutil.disk_usage(str(path))
    return u.total, u.free


# ---------------------------------------------------------------- 主流程
PATH_TOOLS_DIR = Path(__file__).resolve().parent
PATH_SRC = PATH_TOOLS_DIR.parent


def collect(rep: Report, args) -> dict:
    meta = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "source": "tools/diagnose.py",
    }
    state = {"port": None, "diag": None, "health": None, "root": None}

    # ---------------- 一、基本信息
    rep.section("基本信息")
    rep.guard("主机名", lambda: ("OK", socket.gethostname()))
    rep.guard("操作系统", lambda: (
        "OK", "%s %s" % (os.name, getattr(__import__("platform"), "platform")())
    ))
    rep.guard("Python", lambda: ("OK", "%s (%s)" % (sys.version.split()[0], sys.executable)))
    rep.guard("运行模式", lambda: (
        "OK", "源码环境（04_src/tools）" if (PATH_SRC / "medsvc").is_dir() else "非源码目录"
    ))
    rep.guard("当前工作目录", lambda: ("OK", str(Path.cwd())))
    eager_env = os.environ.get("ANXIN_LLM_EAGER")
    rep.guard("ANXIN_LLM_EAGER（本进程）", lambda: (
        "OK" if eager_env is None else "OK",
        ("未设置（后端默认 1＝每条都调模型）" if eager_env is None
         else "%s（%s）" % (eager_env, "0＝省 token 本地优先" if eager_env == "0" else "1＝每条都调模型"))
    ))

    # ---------------- 二、后端端口与服务
    rep.section("后端服务")
    listening = []
    try:
        for p in range(SCAN_START, SCAN_END + 1):
            if port_open(p):
                listening.append(p)
    except Exception as e:  # noqa: BLE001
        rep.add("FAIL", "端口扫描", "扫描过程异常：%s" % e)

    if args.port:
        probe_ports = [args.port] + [p for p in listening if p != args.port]
    else:
        probe_ports = list(listening)

    if listening:
        rep.add("OK", "端口 %d~%d" % (SCAN_START, SCAN_END),
                "监听中：%s" % ", ".join(str(p) for p in listening))
    else:
        rep.add("FAIL", "端口 %d~%d" % (SCAN_START, SCAN_END),
                "无监听 —— 后端没有启动")

    # 逐个候选端口的 /api/health
    health_ok_port = None
    for p in probe_ports:
        code, data, raw = http_json("http://127.0.0.1:%d/api/health" % p)
        if code == 200 and isinstance(data, dict):
            health_ok_port = p
            rep.add("OK", "/api/health（端口 %d）" % p, "HTTP 200")
            state["health"] = data
            break
        if code is None:
            rep.add("FAIL", "/api/health（端口 %d）" % p, "连接失败：%s"
                    % raw.decode("utf-8", "replace")[:120])
        else:
            rep.add("FAIL", "/api/health（端口 %d）" % p, "HTTP %s（应为 200）" % code)
    if not probe_ports:
        rep.add("SKIP", "/api/health", "没有监听端口，跳过")

    # ---------------- 三、/api/diag
    rep.section("/api/diag 运行状态")
    diag_port = health_ok_port or (probe_ports[0] if probe_ports else None)
    if diag_port is None:
        rep.add("SKIP", "/api/diag", "后端未启动，无法读取")
    else:
        state["port"] = diag_port
        code, data, raw = http_json("http://127.0.0.1:%d/api/diag" % diag_port)
        if code == 200 and isinstance(data, dict):
            state["diag"] = data
            rep.add("OK", "GET /api/diag", "HTTP 200，端口 %d" % diag_port)
            rep.guard("版本", lambda: ("OK", "%s（KB %s）" % (
                data.get("version", "?"), data.get("kb_version", "?"))))
            rep.guard("后端 PID", lambda: ("OK", str(data.get("pid", "?"))))
            rep.guard("已运行", lambda: ("OK", dur(data.get("uptime_sec"))))
            rep.guard("服务端口", lambda: ("OK", str(diag_port)))
            eager = data.get("eager_llm")
            rep.guard("eager_llm（后端实际）", lambda: (
                "OK",
                ("1＝每条都调模型" if eager else "0＝省 token 本地优先")
                + "（重启后端才生效）"
            ))
            llm = data.get("llm") or {}
            rep.guard("模型", lambda: (
                "OK" if llm.get("available") else "WARN",
                "%s / %s，可用=%s" % (llm.get("provider") or "-",
                                      llm.get("model") or "-",
                                      "是" if llm.get("available") else "否")
            ))
            rep.guard("模型连通性", lambda: (
                "OK" if llm.get("ping_ok") else "WARN",
                "ping_ok=%s，最近一次 %s ms" % (
                    llm.get("ping_ok"),
                    llm.get("ping_ms") if llm.get("ping_ms") is not None else "无")
            ))
            stats = data.get("llm_stats") or {}
            cnt = data.get("counters") or {}
            if stats:
                # 新版后端提供 llm_stats（真实模型调用明细）；counters.llm_* 是旧字段
                calls = stats.get("calls", 0)
                fails = stats.get("errors", 0)
                ms_total = stats.get("ms_total") or 0.0
                ms_last = stats.get("ms_last")
                ms_avg = stats.get("ms_avg")

                def _f(v, fmt="%.0f"):
                    return (fmt % v) if isinstance(v, (int, float)) else "无"

                rep.guard("LLM 调用统计", lambda: (
                    "OK" if not fails else "WARN",
                    "累计 %s 次 / 失败 %s 次 / 平均 %s ms / 最近一次 %s ms / 总耗时 %.1f s" % (
                        calls, fails, _f(ms_avg, "%.1f"), _f(ms_last), ms_total / 1000.0)
                ))
                if stats.get("last_error"):
                    rep.guard("最近一次模型错误", lambda: (
                        "WARN", str(stats.get("last_error"))[:200]))
                else:
                    rep.guard("最近一次模型错误", lambda: ("OK", "无"))
            else:
                rep.guard("LLM 调用统计", lambda: (
                    "OK",
                    "累计 %s 次 / 总耗时 %.1f ms / 最近一次 %s ms" % (
                        cnt.get("llm_calls", 0),
                        round(float(cnt.get("llm_ms_total") or 0.0), 1),
                        (("%.0f" % cnt["llm_ms_last"])
                         if isinstance(cnt.get("llm_ms_last"), (int, float)) else "无"))
                ))
            rep.guard("请求计数", lambda: (
                "OK", "requests=%s，errors=%s" % (
                    cnt.get("requests", 0), cnt.get("errors", 0))))
            errs = data.get("recent_errors") or []
            if errs:
                rep.guard("最近错误", lambda: (
                    "WARN", "共 %d 条（明细见附录 A）" % len(errs)))
            else:
                rep.guard("最近错误", lambda: ("OK", "无"))
        elif code == 404:
            rep.add("WARN", "GET /api/diag", "HTTP 404 —— 该后端版本较旧，没有 /api/diag 接口，"
                                            "请用最新交付包")
        elif code is None:
            rep.add("FAIL", "GET /api/diag", "连接失败：%s" % raw.decode("utf-8", "replace")[:120])
        else:
            rep.add("FAIL", "GET /api/diag", "HTTP %s" % code)

    # ---------------- 四、知识库与技能
    rep.section("知识库与技能")
    kb = (state.get("diag") or {}).get("kb") or {}
    health = state.get("health") or {}
    drugs = kb.get("drugs", health.get("n_drugs"))
    rules = kb.get("rules", health.get("n_rules"))
    ddi = kb.get("ddi", health.get("n_ddi"))

    if drugs is None:
        rep.add("SKIP", "药品 / 规则 / 互斥", "后端未启动，无法读取")
    else:
        rep.guard("药品数 drugs", lambda: (
            "OK" if int(drugs or 0) > 0 else "FAIL", str(drugs)))
        rep.guard("规则数 rules", lambda: (
            "OK" if int(rules or 0) > 0 else "FAIL", str(rules)))
        rep.guard("DDI 数", lambda: ("OK", str(ddi)))
        if kb:
            rep.guard("注射剂 / 含成分药", lambda: (
                "OK", "注射 %s / 含成分 %s" % (
                    kb.get("injection", "?"), kb.get("with_ingredients", "?"))))

    skills = (state.get("diag") or {}).get("skills") or {}
    if skills:
        rep.guard("技能数", lambda: (
            "OK", "共 %s 个，停用 %s 个" % (skills.get("total", "?"), skills.get("disabled", "?"))))
    else:
        rep.add("SKIP", "技能数", "后端未启动或无该字段")

    # ---------------- 五、运行环境（WebView2 / 进程 / 包完整性）
    rep.section("运行环境")

    def check_webview2():
        ver, src = webview2_install()
        if ver:
            return "OK", "已安装 %s（%s）" % (ver, src)
        return "FAIL", "未检测到 WebView2 Runtime —— 程序会打不开窗口"

    rep.guard("WebView2 Runtime", check_webview2)

    def check_proc_launcher():
        rows = list_procs("MedCompanion.exe")
        if rows:
            return "OK", "运行中 %d 个（PID %s）" % (
                len(rows), ", ".join(r[0] for r in rows))
        return "WARN", "未运行"

    def check_proc_backend():
        rows = list_procs("MedCompanionBackend.exe")
        if rows:
            return "OK", "运行中 %d 个（PID %s）" % (
                len(rows), ", ".join(r[0] for r in rows))
        if listening:
            return "WARN", ("未运行；但端口 %s 有服务在监听 —— 可能是开发态 python 后端"
                            "或上次没退干净的残留进程" % ", ".join(str(p) for p in listening))
        return "WARN", "未运行"

    rep.guard("进程 MedCompanion.exe", check_proc_launcher)
    rep.guard("进程 MedCompanionBackend.exe", check_proc_backend)

    if args.root:
        try:
            root = Path(args.root).expanduser().resolve()
        except Exception:
            root = None
        if root is not None and not (root / "MedCompanion.exe").is_file():
            rep.add("WARN", "交付包目录", "%s 里没有 MedCompanion.exe，仍按该目录检查" % root)
    else:
        root = find_package_root([PATH_TOOLS_DIR, Path.cwd()])
    state["root"] = root
    if root:
        rep.add("OK", "交付包目录", str(root))
    else:
        rep.add("SKIP", "交付包目录", "当前不在交付包里（源码/开发环境），跳过 exe/DLL 检查")

    if root:
        if (root / ELECTRON_MARK).is_file():
            rep.add("WARN", "包类型", "识别到老 Electron 版布局（resources/app.asar），"
                                     "本套检查按原生版编写")
        missing = 0
        for name, rel, required, note in KEY_FILES:
            p = root / rel
            try:
                exists = p.is_file()
                size = p.stat().st_size if exists else 0
            except Exception:
                exists, size = False, 0
            if exists and size > 0:
                rep.add("OK", name, "%s（%s）" % (rel, human(size)))
            elif required:
                missing += 1
                rep.add("FAIL", name, "缺失：%s —— %s" % (rel, note))
            else:
                rep.add("WARN", name, "缺失（非必需）：%s" % rel)
        if missing == 0:
            rep.add("OK", "包完整性", "关键文件齐全")
        else:
            rep.add("FAIL", "包完整性", "缺 %d 个关键文件，重新解压整包" % missing)

        # 非关键但影响观感/图标的资源目录
        try:
            assets = root / "assets"
            if assets.is_dir():
                n = len([x for x in assets.iterdir() if x.is_file()])
                rep.add("OK", "资源目录 assets", "%d 个文件" % n)
            else:
                rep.add("WARN", "资源目录 assets", "缺失（图标/logo 可能显示不出来）")
        except Exception:
            rep.add("WARN", "资源目录 assets", "读取失败")

    # ---------------- 六、磁盘
    rep.section("磁盘空间")
    targets = []
    if root:
        targets.append(("交付包所在盘", root))
    targets.append(("当前目录所在盘", Path.cwd()))
    la = os.environ.get("LOCALAPPDATA")
    if la and Path(la).exists():
        targets.append(("%LOCALAPPDATA%", Path(la)))
    seen_drive = set()
    for label, p in targets:
        try:
            drive = Path(p).anchor or str(p)
            if drive.lower() in seen_drive:
                continue
            seen_drive.add(drive.lower())
            total, free = disk_usage(p)
        except Exception as e:  # noqa: BLE001
            rep.add("FAIL", "磁盘 %s" % label, "读取失败：%s" % e)
            continue
        free_gb = free / (1024.0 ** 3)
        if free_gb < 0.5:
            st = "FAIL"
        elif free_gb < 2:
            st = "WARN"
        else:
            st = "OK"
        rep.add(st, "磁盘 %s %s" % (label, drive),
                "剩余 %s / 共 %s" % (human(free), human(total)))

    # ---------------- 七、日志
    rep.section("日志文件")
    logs = log_candidates(root)
    missing = []
    tail_sources = []
    found = 0
    for p in logs:
        try:
            exists = p.is_file()
        except Exception:
            exists = False
        if not exists:
            missing.append(_log_label(p, root))
            continue
        try:
            st = p.stat()
            size = st.st_size
            mt = time.strftime("%m-%d %H:%M:%S", time.localtime(st.st_mtime))
        except Exception as e:  # noqa: BLE001
            rep.add("WARN", _log_label(p, root), "读属性失败：%s" % e)
            continue
        found += 1
        if size > 20 * 1024 * 1024:
            status = "WARN"           # 超过 20MB 说明轮转没生效
        elif size > 0:
            status = "OK"
        else:
            status = "WARN"           # 空日志通常意味着启动失败
        rep.add(status, _log_label(p, root), "%s，修改于 %s" % (human(size), mt))
        if size > 0 and p.suffix == ".log":
            tail_sources.append(p)

    if missing:
        rep.raw("  未找到（属正常，多数机器只有其中 2~3 个）：")
        for name in missing:
            rep.raw("    - %s" % name)
    if not found:
        rep.add("WARN", "日志", "一个日志文件都没有 —— 可能从未启动过，或日志被清掉了")

    # ---------------- 八、附录
    rep.section("附录 A：/api/diag 原始返回")
    if state.get("diag"):
        rep.raw(json.dumps(state["diag"], ensure_ascii=False, indent=2))
    else:
        rep.raw("（无）")

    rep.section("附录 B：/api/health 原始返回")
    if state.get("health"):
        rep.raw(json.dumps(state["health"], ensure_ascii=False, indent=2))
    else:
        rep.raw("（无）")

    rep.section("附录 C：日志末尾")
    if not tail_sources:
        rep.raw("（无可用日志）")
    for p in tail_sources:
        rep.raw("")
        rep.raw("----- %s -----" % p)
        rows = tail_text(p, 15) or []
        for r in rows:
            rep.raw(r)

    return {"meta": meta, "state": state, "report": rep}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="MedCompanion 运维自检，生成诊断报告.txt")
    ap.add_argument("--port", type=int, default=None,
                    help="指定后端端口（默认自动扫描 8017~8057）")
    ap.add_argument("--root", default=None,
                    help="指定交付包根目录（默认在脚本所在目录/当前目录附近自动探测）")
    ap.add_argument("--out", default=None,
                    help="报告输出路径（默认写到交付包目录或当前目录）")
    ap.add_argument("--quiet", action="store_true", help="只写报告，不打印摘要")
    args = ap.parse_args(argv)

    started = time.time()
    rep = Report()
    result = collect(rep, args)
    meta = result["meta"]
    root = result["state"]["root"]

    # 报告落盘位置：优先交付包目录（exe 同目录），否则当前目录
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = Path.cwd() / out_path
    elif root:
        out_path = root / REPORT_NAME
    else:
        out_path = Path.cwd() / REPORT_NAME

    text = rep.render(meta)
    written = None
    for cand in (out_path, Path.cwd() / REPORT_NAME, Path(os.environ.get("TEMP") or ".") / REPORT_NAME):
        try:
            cand.parent.mkdir(parents=True, exist_ok=True)
            with cand.open("w", encoding="utf-8-sig", newline="") as f:
                f.write(text)
            written = cand
            break
        except Exception:
            continue

    c = rep.count
    if not args.quiet:
        cprint("")
        cprint("=" * 60)
        cprint(" MedCompanion 诊断完成（%.1f 秒）" % (time.time() - started))
        cprint("=" * 60)
        cprint("  OK %d / WARN %d / FAIL %d / SKIP %d"
               % (c["OK"], c["WARN"], c["FAIL"], c["SKIP"]))
        if root:
            cprint("  交付包：%s" % root)
        if result["state"]["port"]:
            cprint("  后端端口：%s" % result["state"]["port"])
        for status, item, detail in rep.problems:
            cprint("  [%s] %s：%s" % (status, item, detail))
        if c["FAIL"]:
            cprint("")
            cprint("  结论：有 %d 项致命问题，详见报告。" % c["FAIL"])
        elif c["WARN"]:
            cprint("")
            cprint("  结论：基本可用，%d 项需留意。" % c["WARN"])
        else:
            cprint("")
            cprint("  结论：环境正常。")
        cprint("")
        if written:
            cprint("  报告已写入：%s" % written)
        else:
            cprint("  [FAIL] 报告写入失败（路径都不可写），请把上面输出截图发回。")

    # 退出码：有 FAIL 返回 1，方便 bat 判断；但不影响报告生成
    return 1 if c["FAIL"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001 - 最后一道保险，保证有报告/有输出
        import traceback
        cprint("[FAIL] 诊断脚本自身异常：")
        cprint(traceback.format_exc())
        sys.exit(2)
