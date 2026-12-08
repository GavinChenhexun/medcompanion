# -*- coding: utf-8 -*-
"""模型接入层：一个接口，四种后端。只用标准库。

支持（可在界面里切换，密钥只存本机 ~/.anxin/）：
  deepseek   DeepSeek（默认）        OpenAI 兼容
  openai     OpenAI / GPT            OpenAI 兼容
  anthropic  Claude                  Anthropic Messages
  ollama     Ollama 本地模型          OpenAI 兼容（http://127.0.0.1:11434/v1）
  custom     任意 OpenAI 兼容服务     自填 base_url

职责边界（重要）：大模型只做三件事——① 图片抽成结构化 JSON；② 把规则输出讲成人话；
③ 生成追问措辞。临床结论一律来自 engine.py 的确定性规则，模型不参与判断。

配置优先级：界面保存的 ~/.anxin/llm.json > 环境变量 > 旧版 ~/.anxin/config.json > 项目 .env
未配置密钥时所有调用抛 LLMUnavailable，业务层回落内置示例，界面显示「离线」。
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PROVIDERS: dict[str, dict] = {
    "deepseek": {"label": "DeepSeek", "kind": "openai",
                 "base_url": "https://api.deepseek.com",
                 "vision_model": "deepseek-flash", "text_model": "deepseek-chat",
                 "key_env": "DEEPSEEK_API_KEY", "needs_key": True},
    "openai": {"label": "OpenAI (GPT)", "kind": "openai",
               "base_url": "https://api.openai.com/v1",
               "vision_model": "gpt-4o-mini", "text_model": "gpt-4o-mini",
               "key_env": "OPENAI_API_KEY", "needs_key": True},
    "anthropic": {"label": "Claude", "kind": "anthropic",
                  "base_url": "https://api.anthropic.com",
                  "vision_model": "claude-sonnet-4-5", "text_model": "claude-sonnet-4-5",
                  "key_env": "ANTHROPIC_API_KEY", "needs_key": True},
    "ollama": {"label": "Ollama（本地，无需密钥）", "kind": "openai",
               "base_url": "http://127.0.0.1:11434/v1",
               "vision_model": "qwen2.5vl:7b", "text_model": "qwen2.5:7b",
               "key_env": "", "needs_key": False},
    "custom": {"label": "自定义（OpenAI 兼容）", "kind": "openai",
               "base_url": "", "vision_model": "", "text_model": "",
               "key_env": "", "needs_key": True},
}
DEFAULT_PROVIDER = "deepseek"
LLM_FILE = Path.home() / ".anxin" / "llm.json"


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    pass


def _read_llm_file() -> dict:
    try:
        data = json.loads(LLM_FILE.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_llm_file(data: dict) -> None:
    LLM_FILE.parent.mkdir(parents=True, exist_ok=True)
    LLM_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(LLM_FILE, 0o600)
    except Exception:
        pass


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    pass


def _from_env_file() -> dict[str, str]:
    out: dict[str, str] = {}
    for p in (Path.cwd() / ".env", Path.cwd().parent / ".env"):
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
        break
    return out


def _from_json_config() -> dict[str, str]:
    p = Path.home() / ".anxin" / "config.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        return {k: str(v) for k, v in data.items()}
    except Exception:
        return {}


def active_provider() -> str:
    env = (os.getenv("ANXIN_PROVIDER") or "").strip().lower()
    if env in PROVIDERS:
        return env
    name = str(_read_llm_file().get("active") or "").strip().lower()
    return name if name in PROVIDERS else DEFAULT_PROVIDER


def config() -> dict[str, Any]:
    name = active_provider()
    spec = PROVIDERS[name]
    saved = (_read_llm_file().get("providers") or {}).get(name) or {}
    legacy = {**_from_json_config(), **_from_env_file()}

    base = (os.getenv("ANXIN_BASE_URL") or saved.get("base_url")
            or (legacy.get("base_url") if name == "deepseek" else "")
            or spec["base_url"]).rstrip("/")
    vision = (os.getenv("ANXIN_VISION_MODEL") or saved.get("vision_model")
              or (legacy.get("vision_model") if name == "deepseek" else "")
              or spec["vision_model"])
    text = (os.getenv("ANXIN_TEXT_MODEL") or saved.get("text_model")
            or (legacy.get("text_model") if name == "deepseek" else "")
            or spec["text_model"])

    key = os.getenv("ANXIN_API_KEY") or saved.get("api_key") or ""
    if not key and spec["key_env"]:
        key = os.getenv(spec["key_env"]) or ""
    if not key and name == "deepseek":
        key = legacy.get("DEEPSEEK_API_KEY") or legacy.get("api_key") or ""

    if (os.getenv("ANXIN_LLM") or legacy.get("ANXIN_LLM") or "").strip().lower() in ("0", "off", "false", "no"):
        key = ""

    available = bool(key) or (name == "ollama")
    return {"provider": name, "label": spec["label"], "kind": spec["kind"],
            "api_key": key, "base_url": base,
            "vision_model": vision, "text_model": text, "available": available}


def status() -> dict[str, Any]:
    c = config()
    return {
        "available": c["available"],
        "provider": c["provider"],
        "label": c["label"],
        "kind": c["kind"],
        "base_url": c["base_url"],
        "vision_model": c["vision_model"],
        "text_model": c["text_model"],
        "mode": c["provider"] if c["available"] else "offline-fallback",
    }


def providers_catalog() -> list[dict]:
    """给设置面板用：每个提供方的默认值 + 是否已保存密钥（不回传密钥）。"""
    file_cfg = _read_llm_file()
    saved = file_cfg.get("providers") or {}
    active = active_provider()
    out = []
    for name, spec in PROVIDERS.items():
        cur = config() if name == active else {}
        mine = saved.get(name) or {}
        key_env = os.getenv(spec["key_env"]) if spec["key_env"] else ""
        out.append({
            "name": name, "label": spec["label"], "kind": spec["kind"],
            "needs_key": spec["needs_key"],
            "base_url": mine.get("base_url") or (cur.get("base_url") if cur else spec["base_url"]),
            "vision_model": mine.get("vision_model") or (cur.get("vision_model") if cur else spec["vision_model"]),
            "text_model": mine.get("text_model") or (cur.get("text_model") if cur else spec["text_model"]),
            "has_key": bool(mine.get("api_key") or key_env or (name == "deepseek" and _from_json_config().get("api_key"))),
            "active": name == active,
        })
    return out


def save_settings(provider: str | None = None, base_url: str | None = None,
                  vision_model: str | None = None, text_model: str | None = None,
                  api_key: str | None = None) -> dict:
    """保存到 ~/.anxin/llm.json（权限 600）。api_key 传空字符串表示不修改。"""
    data = _read_llm_file()
    data.setdefault("providers", {})
    if provider:
        provider = provider.strip().lower()
        if provider not in PROVIDERS:
            raise LLMError(f"不支持的模型提供方：{provider}")
        data["active"] = provider
    name = data.get("active") or DEFAULT_PROVIDER
    entry = data["providers"].setdefault(name, {})
    if base_url is not None and base_url.strip():
        entry["base_url"] = base_url.strip().rstrip("/")
    if vision_model is not None and vision_model.strip():
        entry["vision_model"] = vision_model.strip()
    if text_model is not None and text_model.strip():
        entry["text_model"] = text_model.strip()
    if api_key:
        entry["api_key"] = api_key.strip()
    _write_llm_file(data)
    return {"ok": True, "active": name, "status": status()}


def _http_json(url: str, body: dict, headers: dict, timeout: int, label: str) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read()[:400].decode("utf-8", "ignore")
        raise LLMError(f"{label} 返回 {e.code}：{detail}")
    except urllib.error.URLError as e:
        raise LLMError(f"连不上 {label}（{e.reason}）——本地模型请确认 Ollama 已启动")
    except TimeoutError:
        raise LLMError(f"{label} 响应超时")


def _to_anthropic(payload: dict) -> dict:
    """把 OpenAI 风格的 payload 转成 Anthropic Messages 格式。"""
    system_parts, msgs = [], []
    for m in payload.get("messages", []):
        role, content = m.get("role"), m.get("content")
        if role == "system":
            system_parts.append(content if isinstance(content, str) else str(content))
            continue
        blocks = []
        if isinstance(content, str):
            blocks.append({"type": "text", "text": content})
        else:
            for part in content:
                if part.get("type") == "text":
                    blocks.append({"type": "text", "text": part.get("text", "")})
                elif part.get("type") == "image_url":
                    url = (part.get("image_url") or {}).get("url", "")
                    if url.startswith("data:") and ";base64," in url:
                        head, b64 = url.split(";base64,", 1)
                        blocks.append({"type": "image", "source": {
                            "type": "base64", "media_type": head[5:] or "image/jpeg", "data": b64}})
        msgs.append({"role": role or "user", "content": blocks})
    out = {"model": payload.get("model"), "max_tokens": payload.get("max_tokens", 1200),
           "messages": msgs, "temperature": payload.get("temperature", 0.2)}
    if system_parts:
        out["system"] = "\n".join(system_parts)
    return out


import threading as _threading

_STATS = {
    "calls": 0, "errors": 0, "ms_total": 0.0, "ms_last": None, "last_error": None,
    "prompt_tokens": 0, "completion_tokens": 0, "cache_hit": 0, "cache_miss": 0,
    "last_prompt": 0, "last_completion": 0, "last_cache_hit": 0, "last_cache_miss": 0,
    "last_tag": "", "last_model": "",
}
_STATS_LOCK = _threading.Lock()
_TOKENS: dict[str, dict] = {}
_TOKENS_LOCK = _threading.Lock()


def _record_tokens(tag: str, resp: dict, ms: int = 0) -> None:
    try:
        u = resp.get("usage") or {}
        prompt = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
        completion = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
        hit = int(u.get("prompt_cache_hit_tokens")
                  or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        miss = int(u.get("prompt_cache_miss_tokens") or max(0, prompt - hit))
        if not prompt and not completion:
            return
        key = str(tag or "chat")
        with _TOKENS_LOCK:
            row = _TOKENS.setdefault(key, {"tag": key, "prompt": 0, "completion": 0,
                                           "cache_hit": 0, "cache_miss": 0, "calls": 0, "ms": 0})
            row["prompt"] += prompt
            row["completion"] += completion
            row["cache_hit"] += hit
            row["cache_miss"] += miss
            row["calls"] += 1
            row["ms"] += int(ms or 0)
        with _STATS_LOCK:
            _STATS["prompt_tokens"] += prompt
            _STATS["completion_tokens"] += completion
            _STATS["cache_hit"] += hit
            _STATS["cache_miss"] += miss
            _STATS["last_prompt"] = prompt
            _STATS["last_completion"] = completion
            _STATS["last_cache_hit"] = hit
            _STATS["last_cache_miss"] = miss
            _STATS["last_tag"] = key
            _STATS["last_model"] = str(resp.get("model") or "")
        try:
            import json as _json
            from pathlib import Path as _Path
            row = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "tag": key,
                   "model": str(resp.get("model") or ""),
                   "prompt": prompt, "completion": completion,
                   "hit": hit, "miss": miss, "ms": int(ms or 0)}
            p = _Path.home() / ".anxin" / "usage.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(_json.dumps(row, ensure_ascii=False) + "\n")
        except Exception:
            pass
    except Exception:
        pass


def token_stats() -> list[dict]:
    with _TOKENS_LOCK:
        rows = [dict(v) for v in _TOKENS.values()]
    for r in rows:
        r["total"] = r["prompt"] + r["completion"]
        base = r["cache_hit"] + r["cache_miss"]
        r["hit_rate"] = round(r["cache_hit"] / base, 3) if base else None
        r["ms"] = r.get("ms", 0)
    rows.sort(key=lambda r: -r["total"])
    return rows


def stats() -> dict:
    """模型调用统计（真实 HTTP 请求数，含失败与缓存命中）。"""
    with _STATS_LOCK:
        out = dict(_STATS)
    out["ms_avg"] = round(out["ms_total"] / out["calls"], 1) if out["calls"] else None
    out["ms_total"] = round(out["ms_total"], 1)
    out["total_tokens"] = out["prompt_tokens"] + out["completion_tokens"]
    base = out["cache_hit"] + out["cache_miss"]
    out["hit_rate"] = round(out["cache_hit"] / base, 3) if base else None
    return out

_RETRYABLE = ("timed out", "timeout", "transport", "connection", "reset", "broken pipe",
              "temporary failure", "name or service", "remote end closed", "502", "503", "504",
              "429", "rate limit", "temporarily")


def _post(payload: dict, timeout: int = 90) -> dict:
    """带重试的模型调用：网络抖动/超时/限流自动重试 2 次，仍失败才抛出。"""
    last = None
    for attempt in range(3):
        try:
            return _post_legacy(payload, timeout=timeout)
        except Exception as e:
            last = e
            msg = f"{type(e).__name__}: {e}".lower()
            if attempt >= 2 or not any(k in msg for k in _RETRYABLE):
                raise
            time.sleep(1.2 * (attempt + 1))
            continue
    raise last


def _post_legacy(payload: dict, timeout: int = 90) -> dict:
    t0 = time.time()
    try:
        out = _post_raw(payload, timeout=timeout)
    except Exception as e:
        with _STATS_LOCK:
            _STATS["calls"] += 1
            _STATS["errors"] += 1
            _STATS["ms_last"] = int((time.time() - t0) * 1000)
            _STATS["ms_total"] += _STATS["ms_last"]
            _STATS["last_error"] = f"{type(e).__name__}: {e}"[:200]
        raise
    ms = int((time.time() - t0) * 1000)
    with _STATS_LOCK:
        _STATS["calls"] += 1
        _STATS["ms_last"] = ms
        _STATS["ms_total"] += ms
    _record_tokens(str(payload.get("__tag") or "chat"), out, ms)
    return out


def _post_raw(payload: dict, timeout: int = 90) -> dict:
    payload = {k: v for k, v in payload.items() if k != "__tag"}
    c = config()
    if not c["available"]:
        raise LLMUnavailable(f"未配置 {c['label']} 的密钥，已回落至内置示例数据")
    label = c["label"]
    if c["kind"] == "anthropic":
        url = c["base_url"].rstrip("/") + "/v1/messages"
        headers = {"x-api-key": c["api_key"], "anthropic-version": "2023-06-01"}
        return _http_json(url, _to_anthropic(payload), headers, timeout, label)
    url = c["base_url"].rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {c['api_key']}"} if c["api_key"] else {}
    body = {k: v for k, v in payload.items() if v is not None}
    return _http_json(url, body, headers, timeout, label)


def _content(resp: dict) -> str:
    if isinstance(resp.get("content"), list):          # Anthropic
        parts = [b.get("text", "") for b in resp["content"] if b.get("type") == "text"]
        return "".join(parts)
    try:                                                # OpenAI 兼容
        return resp["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError(f"响应格式异常：{e}")


def _json_from(text: str) -> dict:
    """模型可能用 ```json 包裹，做一次兜底抽取。"""
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
        raise LLMError(f"模型未返回合法 JSON：{t[:200]}")


EXTRACT_PROMPT = """你是医疗文书的结构化抽取器。请从图片或文本中抽取结构化信息，只输出 JSON，不要解释。

输出格式：
{"labs":[{"code":"K","name":"血钾","value":3.1,"unit":"mmol/L"}],
 "allergies":["青霉素"],
 "adr_history":[{"drug":"培哚普利","reaction":"干咳"}],
 "diagnoses":["高血压"],
 "uncertain":["手写模糊无法识别的项目"]}

要求：
1. labs 中的 code 只能取这些值：K, NA, CA, SCR, BUN, UA, HB, WBC, PLT, ALB, ALT, AST, TBIL, GLU, HBA1C, LDL, TG, INR, CK, TSH；
2. 检验项目若不在 code 列表内，请放进 uncertain，不要编造；
3. value 只填数字，不要带单位；unit 填原始单位；
4. 仅抽取报告中真实出现的内容，缺失的字段给空数组，禁止推测。"""


MEDS_PROMPT = """你是处方与药盒的抽取器。请从图片中抽取「用药清单」，只输出 JSON，不要解释。

输出格式：
{"meds":[{"raw":"络活喜 5mg qd","duration_weeks":null,"indication":"高血压","source":"hospital"}],
 "uncertain":["手写模糊无法确认的条目"]}

要求：
1. raw 必须是「药名 + 剂量 + 频次」合并成的一个字符串，商品名照抄，不要改写成通用名；
2. 有多个药盒时每个药盒一条，不要合并同类；
3. duration_weeks 只在明确写了疗程时填数字（「8周」→ 8），否则 null；
4. indication 只在明确写了适应证时填，否则空字符串；
5. source 只能是 hospital / otc / tcm / supplement，判断不了就填 hospital；
6. 手写或照片模糊无法确认的条目放进 uncertain，禁止编造药名。"""


def _image_b64(path: str | Path) -> tuple[str, str]:
    data = Path(path).read_bytes()
    if data[:2] == b"\xff\xd8":
        mime = "image/jpeg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        mime = "image/png"
    elif data[:4] == b"RIFF":
        mime = "image/webp"
    else:
        mime = "image/jpeg"
    return base64.b64encode(data).decode("ascii"), mime


def _vision_content(prompt: str, path: str | Path) -> list[dict]:
    b64, mime = _image_b64(path)
    if config()["kind"] == "anthropic":
        return [{"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}},
                {"type": "text", "text": prompt}]
    return [{"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "high"}}]


def extract_from_image(path: str | Path) -> dict:
    """读体检单/药盒，输出结构化 JSON（后端由设置决定）。"""
    c = config()
    payload = {"model": c["vision_model"],
               "messages": [{"role": "user", "content": _vision_content(EXTRACT_PROMPT, path)}],
               "temperature": 0}
    if c["kind"] == "openai":
        payload["response_format"] = {"type": "json_object"}
    return _json_from(_content(_post(payload)))


def extract_meds_from_image(path: str | Path) -> dict:
    """读处方单/药盒照片，抽出用药清单。"""
    c = config()
    payload = {"model": c["vision_model"],
               "messages": [{"role": "user", "content": _vision_content(MEDS_PROMPT, path)}],
               "temperature": 0}
    if c["kind"] == "openai":
        payload["response_format"] = {"type": "json_object"}
    return _json_from(_content(_post(payload)))


def vision_text(path: str | Path, prompt: str = "", max_tokens: int = 900) -> str:
    """通用读图：用视觉模型把图里的健康相关信息说出来，不要求 JSON。"""
    c = config()
    q = prompt or ("用一两句话说明这张图里和健康有关的信息：药名、剂量、化验数值、症状或医嘱。"
                   "看不清就说看不清，不要猜，不要诊断。")
    payload = {"model": c["vision_model"],
               "messages": [{"role": "user", "content": _vision_content(q, path)}],
               "temperature": 0, "max_tokens": max_tokens}
    return str(_content(_post(payload)) or "").strip()


def extract_from_text(text: str) -> dict:
    c = config()
    payload = {
        "model": c["text_model"],
        "messages": [
            {"role": "system", "content": EXTRACT_PROMPT},
            {"role": "user", "content": text},
        ],
        "temperature": 0,
    }
    if config()["kind"] == "openai":
        payload["response_format"] = {"type": "json_object"}
    return _json_from(_content(_post(payload)))


def narrate(system: str, user: str, model: str | None = None, timeout: int = 60) -> str:
    """把结构化结论讲成人话（仅用于措辞，不产生临床判断）。"""
    c = config()
    payload = {
        "model": model or c["text_model"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.3,
    }
    return _content(_post(payload, timeout=timeout)).strip()


def chat(messages: list[dict], system: str | None = None, model: str | None = None,
         timeout: int = 90, max_tokens: int = 900, tag: str = "chat") -> str:
    """多轮对话（各后端通用）。messages 为 [{"role","content"}] 列表。"""
    c = config()
    msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
    payload = {"model": model or c["text_model"], "messages": msgs,
               "temperature": 0.3, "max_tokens": max_tokens, "__tag": tag}
    return _content(_post(payload, timeout=timeout)).strip()


def chat_raw(messages: list[dict], tools: list[dict] | None = None,
             system: str | None = None, model: str | None = None,
             timeout: int = 120, max_tokens: int = 1200,
             temperature: float = 0.2) -> dict:
    """原生 tool-calling：返回完整 assistant message（含 content / tool_calls）。

    仅对 OpenAI 兼容后端（DeepSeek 等）启用 tools；其他后端忽略工具，退化为普通对话。
    """
    c = config()
    msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
    payload: dict = {"model": model or c["text_model"], "messages": msgs,
                     "temperature": temperature, "max_tokens": max_tokens}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    resp = _post(payload, timeout=timeout)
    return _message(resp)


def _message(resp: dict) -> dict:
    """把各后端响应统一成 {"role","content","tool_calls"}。"""
    if isinstance(resp.get("content"), list):          # Anthropic
        text = "".join(b.get("text", "") for b in resp["content"] if b.get("type") == "text")
        calls = [b for b in resp["content"] if b.get("type") == "tool_use"]
        tool_calls = [{"id": b.get("id", ""), "type": "function",
                       "function": {"name": b.get("name", ""),
                                    "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)}}
                      for b in calls]
        return {"role": "assistant", "content": text, "tool_calls": tool_calls or None}
    try:
        msg = resp["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError(f"响应格式异常：{e}")
    return {"role": "assistant",
            "content": msg.get("content") or "",
            "tool_calls": msg.get("tool_calls") or None}


def ping() -> dict:
    """连通性自检：python -m medsvc.cli --check-llm"""
    st = status()
    if not st["available"]:
        return {**st, "ok": False, "message": "未配置密钥"}
    try:
        t0 = time.time()
        out = narrate("你只需回一句话。", "回答两个字：可用")
        return {**st, "ok": True, "message": out[:50], "ms": int((time.time() - t0) * 1000)}
    except LLMError as e:
        return {**st, "ok": False, "message": str(e)}
