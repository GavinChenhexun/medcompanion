# -*- coding: utf-8 -*-
"""桌宠小安：一个能一直待在桌面角落的陪伴窗口。

为什么用 Tk 而不是网页：
网页得开着浏览器、还得切回那个标签页；老人不会为了"说句话"去切标签。
桌宠始终在最上层，点一下就说话，关掉也不影响主程序。

形象是启动时用 Pillow 现画的：渐变、内阴影、眼睛高光都在离屏画布里做，
Tk 只负责贴图与位移——用骨架线画出来的圆脸，放大了会显得廉价。
"""
from __future__ import annotations

import json
import math
import queue
import random
import sys
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import font as tkfont

try:  # Pillow 是 pystray 的依赖，正常都在；万一没有，就退回纯 Tk 画的圆脸
    from PIL import Image, ImageDraw, ImageFilter
    _HAS_PIL = True
except Exception:
    _HAS_PIL = False

CHROMA = "#010203"          # 抠掉的颜色，别和角色用色撞
INK = "#12232B"
TEAL_DARK = (14, 90, 82, 255)
TEAL = (23, 148, 132, 255)
TEAL_LIGHT = (86, 205, 184, 255)
CREAM = (250, 253, 251, 255)
CREAM_2 = (231, 245, 240, 255)

TIPS = [
    "坐久了，起来走两步吧",
    "该喝水了，杯子就在手边",
    "今天心情怎么样？点我说说",
    "记得看看今天的药盒",
    "眼睛累了就看看窗外",
    "想吃点什么？我陪你想想",
]


def _post(port: int, path: str, payload: dict, timeout: int = 60) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


# ---------------------------------------------------------------- 形象绘制
def _vgrad(size, top, bottom):
    base = Image.new("RGBA", (1, size))
    for y in range(size):
        k = y / max(1, size - 1)
        base.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(4)))
    return base.resize((size, size), Image.BILINEAR)


def _grad_ellipse(img, box, top, bottom, outline=None, width=0, ss=4):
    x1, y1, x2, y2 = [int(v * ss) for v in box]
    w, h = max(1, x2 - x1), max(1, y2 - y1)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    g = _vgrad(max(w, h), top, bottom).resize((w, h), Image.BILINEAR)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, w - 1, h - 1], fill=255)
    layer.paste(g, (0, 0), mask)
    img.alpha_composite(layer, (x1, y1))
    if outline:
        ImageDraw.Draw(img).ellipse([x1, y1, x2, y2], outline=outline, width=width or 2 * ss)


def _soft(img, box, color, blur=8, ss=4):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse([v * ss for v in box], fill=color)
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(blur * ss / 4)))


def _leaf(img, box, angle, color, ss=4):
    w, h = int((box[2] - box[0]) * ss), int((box[3] - box[1]) * ss)
    layer = Image.new("RGBA", (max(2, w), max(2, h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse([0, 0, layer.width - 1, layer.height - 1], fill=color)
    d.line([layer.width * .32, layer.height * .72, layer.width * .76, layer.height * .26],
           fill=(255, 255, 255, 90), width=max(2, 2 * ss))
    layer = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(layer, (int(box[0] * ss - (layer.width - w) / 2),
                                int(box[1] * ss - (layer.height - h) / 2)))


def draw_sprite(path: Path, blink: bool = False, size: int = 280, ss: int = 4) -> bool:
    """画一只小安：渐变、虹膜高光、围巾、光环，都是离屏画好再缩回去。"""
    if not _HAS_PIL:
        return False
    S = 320
    W = S * ss
    TEAL_D = (9, 84, 78, 255)
    TEAL = (28, 158, 139, 255)
    TEAL_L = (120, 224, 201, 255)
    CREAM = (255, 255, 255, 255)
    CREAM_2 = (219, 240, 233, 255)
    AMBER = (242, 172, 108, 255)
    AMBER_D = (205, 127, 68, 255)
    INK = (18, 35, 43, 255)

    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    E = lambda box, **kw: d.ellipse([v * ss for v in box], **kw)

    _soft(img, (80, 296, 240, 318), (18, 48, 43, 100), blur=10, ss=ss)
    d.ellipse([116 * ss, 30 * ss, 204 * ss, 62 * ss], outline=(120, 226, 204, 150), width=3 * ss)

    _grad_ellipse(img, (106, 188, 214, 292), TEAL, TEAL_D, outline=(8, 66, 60, 225),
                  width=3 * ss, ss=ss)
    _grad_ellipse(img, (128, 204, 192, 282), CREAM, CREAM_2, ss=ss)
    d.arc([128 * ss, 204 * ss, 192 * ss, 282 * ss], 200, 340, fill=(255, 255, 255, 220),
          width=2 * ss)
    E([154, 226, 160, 232], fill=AMBER)
    E([164, 226, 170, 232], fill=AMBER)

    for box, left in (((84, 202, 116, 248), True), ((204, 202, 236, 248), False)):
        _grad_ellipse(img, box, TEAL_L, TEAL, outline=(8, 66, 60, 160), width=2 * ss, ss=ss)
        hx = box[0] + 1 if left else box[2] - 19
        E([hx - 1, 236, hx + 19, 258], fill=CREAM, outline=(16, 118, 106, 170), width=2 * ss)

    for fx in (134, 166):
        E([fx, 284, fx + 20, 300], fill=(8, 72, 66, 255))

    _grad_ellipse(img, (94, 62, 226, 194), CREAM, CREAM_2, outline=(16, 118, 106, 190),
                  width=3 * ss, ss=ss)
    d.arc([104 * ss, 70 * ss, 216 * ss, 168 * ss], 205, 325, fill=(255, 255, 255, 140),
          width=2 * ss)

    d.line([160 * ss, 64 * ss, 160 * ss, 34 * ss], fill=(12, 104, 94, 255), width=3 * ss)
    _leaf(img, (136, 22, 160, 42), -22, (46, 196, 156, 255), ss=ss)
    _leaf(img, (158, 16, 182, 38), 22, (86, 220, 182, 255), ss=ss)

    for cx in (137, 183):
        if blink:
            d.arc([(cx - 15) * ss, 118 * ss, (cx + 15) * ss, 148 * ss], 200, 340,
                  fill=INK, width=3 * ss)
            continue
        E([cx - 16, 112, cx + 16, 152], fill=(255, 255, 255, 255))
        x1, y1, x2, y2 = [(cx - 13) * ss, 116 * ss, (cx + 13) * ss, 148 * ss]
        iw, ih = x2 - x1, y2 - y1
        iris = _vgrad(max(iw, ih), (110, 222, 200, 255), (10, 98, 88, 255)).resize((iw, ih))
        mask = Image.new("L", (iw, ih), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, iw - 1, ih - 1], fill=255)
        layer = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
        layer.paste(iris, (0, 0), mask)
        img.alpha_composite(layer, (x1, y1))
        E([cx - 5, 124, cx + 5, 140], fill=(14, 32, 38, 255))
        E([cx - 10, 117, cx - 1, 127], fill=(255, 255, 255, 248))
        E([cx + 3, 134, cx + 9, 140], fill=(255, 255, 255, 175))
        d.arc([(cx - 17) * ss, 106 * ss, (cx + 17) * ss, 146 * ss], 198, 342,
              fill=(22, 44, 50, 255), width=3 * ss)

    _soft(img, (112, 148, 134, 162), (250, 148, 164, 115), blur=4, ss=ss)
    _soft(img, (186, 148, 208, 162), (250, 148, 164, 115), blur=4, ss=ss)
    d.arc([152 * ss, 146 * ss, 168 * ss, 162 * ss], 20, 160, fill=INK, width=max(2, 2 * ss))

    d.rounded_rectangle([120 * ss, 178 * ss, 200 * ss, 196 * ss], radius=9 * ss, fill=AMBER)
    d.rounded_rectangle([186 * ss, 186 * ss, 208 * ss, 206 * ss], radius=8 * ss, fill=AMBER)
    d.polygon([(196 * ss, 202 * ss), (200 * ss, 238 * ss), (214 * ss, 226 * ss)], fill=AMBER_D)
    d.arc([122 * ss, 180 * ss, 198 * ss, 194 * ss], 200, 340, fill=(255, 226, 190, 140),
          width=2 * ss)
    d.arc([100 * ss, 68 * ss, 220 * ss, 198 * ss], 200, 305, fill=(150, 240, 220, 160),
          width=2 * ss)

    out = img.resize((size, size), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path)
    return True


CHARACTER = Path(__file__).parent / "web" / "pet_character.png"
STATE_DIR = Path(__file__).parent / "web" / "pet_states"

STATE_TEXT = {
    "normal": None,                     # 用轮换提示语
    "wave": "哎，我在",
    "tablet": "我看看今天的药单",
    "sleep": "困了就眯一会儿",
    "confused": "有点没听明白，你再说说？",
    "shy": "这个问得我有点不好意思",
    "drink": "喝口水吧，别等渴了",
    "note": "我记下来了",
    "lie": "躺会儿也行，我陪着",
    "cat": "猫也在这儿",
    "cheer": "今天也可以的",
}
STATE_WEIGHTS = [("normal", 4), ("tablet", 2), ("drink", 2), ("cat", 2),
                 ("confused", 1), ("shy", 1), ("lie", 1), ("note", 1),
                 ("wave", 1), ("cheer", 1), ("sleep", 1)]


def character_file() -> Path | None:
    """立绘优先：有就用立绘，没有就退回现画的圆脸。"""
    return CHARACTER if CHARACTER.exists() else None


def ensure_sprites() -> tuple[Path, Path]:
    base = Path.home() / ".anxin" / "deskpet"
    a, b = base / "open.png", base / "blink.png"
    draw_sprite(a, blink=False)
    draw_sprite(b, blink=True)
    return a, b


class Pet:
    def __init__(self, port: int = 8017):
        self.port = port
        self.root = tk.Tk()
        self.root.title("小安")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-transparentcolor", CHROMA)
        except tk.TclError:
            pass
        self.root.configure(bg=CHROMA)
        self.w, self.h = 230, 312
        # 多显示器时 winfo_screenwidth 给的是虚拟桌面总宽，会把桌宠丢到最右边那块屏上；
        # 这里取主显示器的尺寸，保证它出现在用户正在看的那块屏右下角
        try:
            import ctypes
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
        except Exception:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{self.w}x{self.h}+{sw - self.w - 40}+{sh - self.h - 70}")

        self.canvas = tk.Canvas(self.root, width=self.w, height=self.h, bg=CHROMA,
                                highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        self.blink = 0
        self.quiet = False
        self.drag = {"x": 0, "y": 0, "moved": False}
        self.chat = None
        self.session = ""
        self.fairy: list[int] = []
        self.t0 = time.time()

        self.photo = None
        self.states: dict[str, tk.PhotoImage] = {}
        self.state = "normal"
        self.has_sprite = False
        if STATE_DIR.exists():
            for f in sorted(STATE_DIR.glob("*.png")):
                try:
                    self.states[f.stem] = tk.PhotoImage(file=str(f))
                except Exception:
                    pass
        if self.states:
            self.photo = self.states.get("normal") or next(iter(self.states.values()))
            self.has_sprite = True
        elif character_file():
            try:
                img = tk.PhotoImage(file=str(character_file()))
                if img.width() > 320:
                    img = img.subsample(max(1, round(img.width() / 300)))
                self.photo = img
                self.has_sprite = True
            except Exception:
                self.photo = None
        if not self.has_sprite:
            try:
                a, b = ensure_sprites()
                self.img_open = tk.PhotoImage(file=str(a))
                self.img_blink = tk.PhotoImage(file=str(b))
                self.has_sprite = True
            except Exception:
                self.has_sprite = False

        self._bind()
        if self.photo is not None:
            # 以脚底为锚，换姿势时人不会上下跳
            self.pet_item = self.canvas.create_image(self.w // 2, 300, anchor="s",
                                                     image=self.photo)
        elif self.has_sprite:
            self.pet_item = self.canvas.create_image(self.w // 2, 96, anchor="n",
                                                     image=self.img_open)
        else:
            self._fallback_draw()
        self._bubble("点我一下，说说话")
        self._animate()
        self._rotate_tips()
        self.root.after(6000, self._cycle_state)

    # ---------------------------------------------------------------- 事件
    def _bind(self):
        c = self.canvas
        c.bind("<Button-1>", self._press)
        c.bind("<B1-Motion>", self._move)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Button-3>", self._menu)
        c.bind("<Enter>", lambda e: c.config(cursor="hand2"))
        c.bind("<Leave>", lambda e: c.config(cursor=""))

    def _press(self, e):
        self.drag.update({"x": e.x_root, "y": e.y_root, "moved": False})

    def _move(self, e):
        dx, dy = e.x_root - self.drag["x"], e.y_root - self.drag["y"]
        if abs(dx) + abs(dy) > 3:
            self.drag["moved"] = True
        self.root.geometry(f"+{self.root.winfo_x() + dx}+{self.root.winfo_y() + dy}")
        self.drag["x"], self.drag["y"] = e.x_root, e.y_root

    def _release(self, e):
        if not self.drag["moved"]:
            self.say()

    def _menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="说说话", command=self.say)
        m.add_command(label="打开药相安", command=self.open_main)
        m.add_command(label="安静一会儿", command=self.toggle_quiet)
        m.add_separator()
        m.add_command(label="退出小安", command=self.root.destroy)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    # ---------------------------------------------------------------- 兜底形象
    def _fallback_draw(self):
        c = self.canvas
        c.create_oval(70, 250, 230, 290, fill="#E7EEEC", outline="")
        c.create_oval(70, 130, 230, 270, fill="#17948A", outline="")
        c.create_oval(90, 60, 210, 180, fill="#F8FDFB", outline="#0F766E", width=2)
        c.create_oval(115, 105, 133, 127, fill="#12232B", outline="")
        c.create_oval(167, 105, 185, 127, fill="#12232B", outline="")
        c.create_arc(140, 130, 170, 156, start=20, extent=140, style="arc", outline="#12232B", width=2)
        self.pet_item = c.create_oval(0, 0, 0, 0, state="hidden")

    # ---------------------------------------------------------------- 气泡
    def _bubble(self, text: str):
        c = self.canvas
        c.delete("bubble")
        if not text:
            return
        f = tkfont.Font(family="Microsoft YaHei", size=9)
        lines, cur = [], ""
        for ch in text:
            if f.measure(cur + ch) > 196:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        lines = lines[:3]
        w = max(f.measure(x) for x in lines) + 26
        h = 23 * len(lines) + 16
        x1, y1 = (self.w - w) / 2, 6
        self.canvas.create_oval(x1 + 3, y1 + 4, x1 + w + 3, y1 + h + 4,
                                fill="#DCE7E4", outline="", tags="bubble")
        self.canvas.create_rectangle(x1, y1, x1 + w, y1 + h, fill="#FFFFFF",
                                     outline="#D8E5E1", tags="bubble")
        self.canvas.create_polygon(x1 + w / 2 - 7, y1 + h, x1 + w / 2 + 7, y1 + h,
                                   x1 + w / 2, y1 + h + 9, fill="#FFFFFF", outline="", tags="bubble")
        for i, ln in enumerate(lines):
            c.create_text(x1 + w / 2, y1 + 19 + i * 23, text=ln, fill=INK, font=f, tags="bubble")

    # ---------------------------------------------------------------- 动画
    def _animate(self):
        t = time.time() - self.t0
        bob = math.sin(t * 1.5) * 3
        if self.photo is not None:
            # 立绘不能眨眼，就让它轻轻起伏、慢慢左右晃，像在呼吸
            sway = math.sin(t * 0.8) * 2.5
            self.canvas.coords(self.pet_item, self.w // 2 + sway, 300 + bob)
        elif self.has_sprite:
            self.canvas.coords(self.pet_item, self.w // 2, 96 + bob)
            img = self.img_blink if self.blink else self.img_open
            self.canvas.itemconfig(self.pet_item, image=img)
        # 飘起来的小心心
        if random.random() < 0.02:
            x = self.w / 2 + random.randint(-40, 40)
            item = self.canvas.create_oval(x, 210, x + 8, 218, fill="#F7A8B8", outline="")
            self.fairy.append(item)
        for item in list(self.fairy):
            self.canvas.move(item, 0, -1.1)
            coords = self.canvas.coords(item)
            if coords and coords[1] < 60:
                self.canvas.delete(item)
                self.fairy.remove(item)
        if self.blink:
            self.blink -= 1
        elif random.random() < 0.02:
            self.blink = 2
        self.root.after(60, self._animate)

    def _set_state(self, name: str, seconds: float = 0):
        if name not in self.states:
            return
        self.state = name
        self.canvas.itemconfig(self.pet_item, image=self.states[name])
        text = STATE_TEXT.get(name)
        self._bubble(text if text else random.choice(TIPS))
        if seconds:
            self.root.after(int(seconds * 1000), self._back_to_normal)

    def _back_to_normal(self):
        if self.state in ("wave", "cheer"):
            self._set_state("normal")

    def _cycle_state(self):
        """每 9 秒换个姿势：晚上偏向困，白天偏好看药单与喝水。"""
        hour = time.localtime().tm_hour
        pool = [(n, w) for n, w in STATE_WEIGHTS if n in self.states and n != self.state]
        if hour >= 22 or hour < 6:
            pool = [(n, w * (3 if n == "sleep" else 1)) for n, w in pool]
        if not pool:
            return
        names, weights = zip(*pool)
        nxt = random.choices(names, weights=weights, k=1)[0]
        self._set_state(nxt)
        self.root.after(9000, self._cycle_state)

    def _rotate_tips(self):
        if not self.quiet:
            self._bubble(random.choice(TIPS))
        self.root.after(26000, self._rotate_tips)

    # ---------------------------------------------------------------- 对话
    def say(self):
        """点开的是主界面里的「小安」对话，不再单开一个窗口。"""
        if self.states:
            self._set_state("wave", seconds=2.6)
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{self.port}/#xiaolan")
        self._bubble("我在呢，想说什么都行")

    def open_main(self):
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{self.port}/")

    def toggle_quiet(self):
        self.quiet = not self.quiet
        self._bubble("" if self.quiet else "我回来啦")

    def run(self):
        self.root.mainloop()


class ChatWindow:
    """小安的对话窗：不显示病史，不摆指标，只有一来一回。"""

    def __init__(self, master, port: int, pet: Pet):
        self.port = port
        self.pet = pet
        self.alive = True
        self.q: queue.Queue = queue.Queue()
        self.win = tk.Toplevel(master)
        self.win.title("和小安说说话")
        self.win.configure(bg="#FFF7F7")
        self.win.geometry("400x520")
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        head = tk.Frame(self.win, bg="#0F766E", height=56)
        head.pack(fill="x")
        tk.Label(head, text="小安", bg="#0F766E", fg="#FFFFFF",
                 font=("Microsoft YaHei", 13, "bold")).pack(side="left", padx=14, pady=12)
        tk.Label(head, text="陪着说说话，不给看病", bg="#0F766E", fg="#CFEDE5",
                 font=("Microsoft YaHei", 9)).pack(side="left")

        self.text = tk.Text(self.win, wrap="word", bg="#FFF7F7", fg="#1F2937", bd=0,
                            font=("Microsoft YaHei", 11), padx=12, pady=10, height=16)
        self.text.pack(fill="both", expand=True)
        self.text.tag_configure("me", justify="right", foreground="#0F766E", spacing1=6, spacing3=6)
        self.text.tag_configure("her", justify="left", foreground="#1F2937", spacing1=6, spacing3=6)
        self.text.configure(state="disabled")

        mood = tk.Frame(self.win, bg="#FFF7F7")
        mood.pack(fill="x", padx=10)
        tk.Label(mood, text="今天心情：", bg="#FFF7F7", fg="#6B7280",
                 font=("Microsoft YaHei", 9)).pack(side="left")
        for score, label in ((5, "挺好"), (4, "还行"), (3, "一般"), (2, "不太好"), (1, "很难受")):
            tk.Button(mood, text=label, relief="flat", bg="#FFFFFF", fg="#1F2937", bd=0,
                      font=("Microsoft YaHei", 9), padx=6,
                      command=lambda s=score: self.mood(s)).pack(side="left", padx=2, pady=6)

        bottom = tk.Frame(self.win, bg="#FFFFFF")
        bottom.pack(fill="x", side="bottom")
        self.entry = tk.Entry(bottom, bd=0, font=("Microsoft YaHei", 11), bg="#FFFFFF")
        self.entry.pack(side="left", fill="x", expand=True, padx=10, pady=10)
        self.entry.bind("<Return>", lambda e: self.send())
        tk.Button(bottom, text="说", command=self.send, bg="#0F766E", fg="#FFFFFF", bd=0,
                  font=("Microsoft YaHei", 11, "bold"), padx=16, pady=6).pack(side="right", padx=8, pady=6)

        self._append("我在呢。今天怎么样，随便说说。", "her")
        self._poll()

    def _append(self, text: str, tag: str):
        self.text.configure(state="normal")
        self.text.insert("end", text + "\n", tag)
        self.text.configure(state="disabled")
        self.text.see("end")

    def send(self):
        msg = self.entry.get().strip()
        if not msg:
            return
        self.entry.delete(0, "end")
        self._append(msg, "me")
        self._append("……", "her")
        threading.Thread(target=self._ask, args=(msg,), daemon=True).start()

    def _ask(self, msg: str):
        try:
            out = _post(self.port, "/api/companion/chat",
                        {"message": msg, "session_id": self.pet.session}, timeout=60)
            self.pet.session = out.get("session_id") or self.pet.session
            self.q.put((out.get("text") or "我在听。", out.get("alert")))
        except Exception:
            self.q.put(("我这边一时没连上，你再说一遍好吗？", False))

    def mood(self, score: int):
        try:
            _post(self.port, "/api/companion/mood", {"score": score, "note": ""}, timeout=8)
            self._append("记下了。心情不好的时候，随时叫我。", "her")
            self.pet._bubble("记下了，我在呢")
        except Exception:
            self._append("没记上，不过我在呢。", "her")

    def _poll(self):
        if not self.alive:
            return
        try:
            while True:
                text, alert = self.q.get_nowait()
                self.text.configure(state="normal")
                self.text.delete("end-2l", "end-1l")
                self.text.configure(state="disabled")
                self._append(text, "her")
                if alert:
                    self.pet._bubble("我在，别一个人扛")
        except queue.Empty:
            pass
        self.win.after(200, self._poll)

    def close(self):
        self.alive = False
        self.pet.chat = None
        self.win.destroy()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    port = 8017
    if "--port" in argv:
        try:
            port = int(argv[argv.index("--port") + 1])
        except Exception:
            pass
    try:
        Pet(port).run()
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
