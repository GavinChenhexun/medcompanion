# -*- coding: utf-8 -*-
"""企业微信群机器人：把生成的 PDF 报告作为「文件」发出去。

为什么要单独一层：reminders.py 只会发纯文本（吃药提醒够用），但报告是 PDF 附件，
企业微信规定文件必须走两步——先 upload_media 拿 media_id，再用 send 把 media_id 发出去。
两步各有各的失败法，所以这里把「失败在第几步」逐步写进 detail，调用方不必猜。

为什么手写 multipart：这个模块要进交付包，不能因为目标机器上少装一个 requests 就发不出报告，
只用 urllib/json/uuid/pathlib 这些标准库，拷过去就能跑。

为什么全都返回 (False, ...) 而不抛异常：发报告是「顺手做」的一步，网络断、群机器人被删、
企业微信限流都算常态，不该让一次发送失败把整个请求打成 500。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

API_HOST = "qyapi.weixin.qq.com"
SEND_URL = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send"
UPLOAD_URL = "https://qyapi.weixin.qq.com/cgi-bin/webhook/upload_media"

# 企业微信文件上限 20 MB，超了服务端直接拒，本地先拦掉省一个来回
MAX_BYTES = 20 * 1024 * 1024
# 文件名太长企业微信会静默截断，家人那边看到的是一串乱码，不如在本地就说清楚
FILENAME_MAX = 120
TIMEOUT = 8

_BAD_URL = ("webhook 地址不对：应形如 "
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxxxxxx")

_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
}


# ---------------------------------------------------------------- 小工具
def extract_key(webhook: str) -> str:
    """从 webhook 里取 key。域名不对或者没带 key 就是空串，让调用方直接判定无效。"""
    try:
        u = urllib.parse.urlparse(str(webhook or "").strip())
    except Exception:
        return ""
    if (u.hostname or "").lower() != API_HOST:
        return ""
    if u.scheme not in ("http", "https"):
        return ""
    try:
        qs = urllib.parse.parse_qs(u.query or "")
    except Exception:
        return ""
    return str((qs.get("key") or [""])[0]).strip()


def _json_of(raw: str) -> dict:
    try:
        data = json.loads(raw or "{}")
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _short(data) -> str:
    if isinstance(data, bytes):
        return data[:160].decode("utf-8", "replace")
    return str(data or "")[:160]


def _safe_filename(name: str) -> str:
    """双引号、换行会提前结束 multipart 的头，必须在拼包前抹掉。"""
    out = "".join(ch if (ch.isprintable() and ch not in '"\\') else "_" for ch in str(name or ""))
    return out.strip() or "report.pdf"


def _content_type(name: str) -> str:
    return _CONTENT_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


def _post_json(url: str, payload: dict) -> tuple[bool, str]:
    """POST 一个 JSON，把 errcode/errmsg 摊成人话。所有网络异常都收成返回值。

    Request 的构造也放在 try 里面：URL 万一被拼坏，ValueError 也该变成 (False, ...)，
    而不是往上冒——发通知失败不该让调用方的请求整个 500。
    """
    try:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"})
    except Exception as e:
        return False, f"请求构造失败：{type(e).__name__}: {e}"
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}：{_short(e.read())}"
    except urllib.error.URLError as e:
        return False, f"网络不通：{e.reason}"
    except TimeoutError:
        return False, f"请求超时（{TIMEOUT} 秒）"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    data = _json_of(raw)
    if not data:
        return False, f"返回内容看不懂：{_short(raw)}"
    code = data.get("errcode", 0)
    if code != 0:
        return False, f"企业微信返回 errcode {code}：{data.get('errmsg') or _short(raw)}"
    return True, "已发送"


# ---------------------------------------------------------------- 上传
def _multipart(path: Path, size: int) -> tuple[bytes, str]:
    """手拼 multipart/form-data：企业微信要的字段名是 media，并且要带 filename。

    这里用 filelength 冗余标一次大小，是照企业微信文档的样例来写的；
    服务端其实以实际字节为准，写上只是让抓包时好核对。
    """
    boundary = "----MedCompanion" + uuid.uuid4().hex
    fname = _safe_filename(path.name)
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="media"; filename="{fname}"; filelength={size}\r\n'
        f"Content-Type: {_content_type(fname)}\r\n"
        f"\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return head + path.read_bytes() + tail, f"multipart/form-data; boundary={boundary}"


def upload_media(webhook: str, file_path: str) -> tuple[bool, str, str]:
    """上传文件换 media_id。返回 (ok, media_id, detail)，失败时 media_id 是空串。"""
    key = extract_key(webhook)
    if not key:
        return False, "", _BAD_URL

    path = Path(str(file_path or "").strip())
    fname = path.name
    # 先查字符串再碰磁盘：文件名这一关不依赖文件在不在，早拦早说清楚
    if len(fname) > FILENAME_MAX:
        return False, "", f"文件名太长（{len(fname)} 字，上限 {FILENAME_MAX}），先改短再发"
    if not fname:
        return False, "", "file_path 是空的"
    if not path.is_file():
        return False, "", f"文件不存在：{path}"
    try:
        size = path.stat().st_size
    except OSError as e:
        return False, "", f"读不到文件大小：{e}"
    if size > MAX_BYTES:
        return False, "", (f"文件 {size / 1048576:.1f} MB，超过企业微信 20 MB 上限，"
                           f"没有上传（先压缩，或者只发摘要）")

    try:
        body, ctype = _multipart(path, size)
        url = f"{UPLOAD_URL}?key={urllib.parse.quote(key)}&type=file"
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": ctype, "Content-Length": str(len(body))})
    except OSError as e:
        return False, "", f"读文件失败：{e}"
    except Exception as e:
        return False, "", f"拼 multipart 失败：{type(e).__name__}: {e}"

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return False, "", f"上传 HTTP {e.code}：{_short(e.read())}"
    except urllib.error.URLError as e:
        return False, "", f"上传时网络不通：{e.reason}"
    except TimeoutError:
        return False, "", f"上传超时（{TIMEOUT} 秒），文件 {size / 1024:.0f} KB"
    except Exception as e:
        return False, "", f"上传失败：{type(e).__name__}: {e}"

    data = _json_of(raw)
    if not data:
        return False, "", f"上传返回看不懂：{_short(raw)}"
    code = data.get("errcode", 0)
    if code != 0:
        return False, "", f"上传被拒：errcode {code} {data.get('errmsg') or ''}".strip()
    media_id = str(data.get("media_id") or "")
    if not media_id:
        return False, "", f"上传没有返回 media_id：{_short(raw)}"
    return True, media_id, f"已上传 {fname}（{size / 1024:.1f} KB）"


def send_file(webhook: str, file_path: str) -> tuple[bool, str]:
    """发文件消息。send 的 URL 用 key 重新拼，不信任调用方传进来的整串地址。"""
    ok, media_id, detail = upload_media(webhook, file_path)
    if not ok:
        return False, f"上传这一步就失败了：{detail}"
    payload = {"msgtype": "file", "file": {"media_id": media_id}}
    sent, sd = _post_json(f"{SEND_URL}?key={urllib.parse.quote(extract_key(webhook))}", payload)
    if not sent:
        return False, f"{detail}；发消息失败：{sd}"
    return True, f"{detail}；文件已发到企业微信群"


# ---------------------------------------------------------------- 文本
def send_text(webhook: str, text: str) -> tuple[bool, str]:
    """纯文本消息。正文截 1800 字，是照企业微信 markdown/text 的长度限制留的余量。"""
    key = extract_key(webhook)
    if not key:
        return False, _BAD_URL
    body = str(text or "").strip()
    if not body:
        return False, "文本是空的，没有发送"
    cut = len(body) > 1800
    ok, detail = _post_json(f"{SEND_URL}?key={urllib.parse.quote(key)}",
                            {"msgtype": "text", "text": {"content": body[:1800]}})
    if ok and cut:
        detail = "已发送（正文超过 1800 字，末尾已截断）"
    return ok, detail


# ---------------------------------------------------------------- 组合
def _steps_text(steps: list) -> str:
    out = []
    for label, ok, detail in steps:
        out.append(f"{label}{'成功' if ok else '失败：' + (detail or '原因未知')}")
    return "；".join(out)


def send_report(webhook: str, pdf_path: str, caption: str = "") -> tuple[bool, str]:
    """先发一句说明，再发 PDF。

    文件发不出去就降级成文本，把 PDF 在本机的完整路径写进去——家人至少知道报告生成了、
    在哪儿能找到它。ok 只代表「PDF 是否送到」，降级成功也算 False，
    因为对远在外地的家人来说一条本机路径不算收到报告；detail 里会写明降级和那条文本的发送结果。
    """
    key = extract_key(webhook)
    if not key:
        return False, _BAD_URL
    path = Path(str(pdf_path or "").strip()).expanduser()
    if not path.is_file():
        return False, f"PDF 不存在，没发：{path}"

    steps: list = []
    cap = str(caption or "").strip()
    if cap:
        cap_ok, cap_detail = send_text(webhook, cap)
        steps.append(("第 1 步（说明文字）", cap_ok, cap_detail))
    file_ok, file_detail = send_file(webhook, str(path))
    steps.append(("第 %d 步（发 PDF）" % (2 if cap else 1), file_ok, file_detail))
    if file_ok:
        return True, _steps_text(steps)

    # 降级：把路径塞进文本，比什么都不发强
    try:
        full = str(path.resolve())
    except Exception:
        full = str(path)
    note = ("【药相安】今天的健康报告已生成，但 PDF 没能发到企业微信。\n"
            f"文件在这台电脑上：{full}\n"
            "在电脑上打开就能看，也能直接打印。")
    fb_ok, fb_detail = send_text(webhook, note)
    steps.append(("第 %d 步（降级文本）" % (3 if cap else 2), fb_ok, fb_detail))
    tail = ("已降级为文本，文本发出去了（里面只有本机路径）" if fb_ok
            else "已降级为文本，但文本也没发出去，这次等于没送达")
    return False, _steps_text(steps) + "；" + tail
