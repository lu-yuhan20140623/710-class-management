"""晚辅结束后展示当天作业的全屏窗口。

由 backend_service.py 在晚辅结束后拉起，数据来自 homework.py。
- 只读展示，不提供布置入口（作业只能由手机端 / 网页端布置）
- 图片用 Pillow 缩放，Tk 只负责显示
"""

import sys
import tkinter as tk
from datetime import datetime

import homework
from ui import enable_high_dpi, dpi_scale, work_area

BG = "#1a1a2e"
BG_CARD = "#16213e"
FG_TITLE = "#7ab8ff"
FG_TEXT = "#e8eaf1"
FG_DIM = "#888899"
FONT = "Microsoft YaHei UI"


class HomeworkWindow:
    def __init__(self):
        enable_high_dpi()
        self.root = tk.Tk()
        enable_high_dpi(self.root)
        self.root.title("今日作业")
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", True)

        k = dpi_scale(self.root)
        wl, wt, wr, wb = work_area(self.root)
        self.screen_w = max(int((wr - wl) * 0.92), 480)
        self.screen_h = max(int((wb - wt) * 0.88), 360)
        self.root.geometry(f"{self.screen_w}x{self.screen_h}+{wl}+{wt}")
        self.root.bind("<Escape>", lambda e: self._close())
        self.root.protocol("WM_DELETE_WINDOW", self._close)

        self._images = []      # 保持 PhotoImage 引用，避免被回收
        self._build(k)

        if not homework.today_items():
            self.root.after(100, self._close)
            return
        self._fill()

        self.root.mainloop()

    # ---------- 界面 ----------
    def _build(self, k: float):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill=tk.X, padx=int(28 * k), pady=(int(18 * k), int(6 * k)))

        tk.Label(header, text="今日作业", font=(FONT, int(26 * k), "bold"),
                 bg=BG, fg=FG_TITLE).pack(side=tk.LEFT)
        self.subtitle = tk.Label(header, text="", font=(FONT, int(12 * k)),
                                 bg=BG, fg=FG_DIM)
        self.subtitle.pack(side=tk.LEFT, padx=(int(14 * k), 0), pady=(int(8 * k), 0))
        tk.Button(header, text="关闭", command=self._close, font=(FONT, int(11 * k)),
                  bg=BG_CARD, fg=FG_TEXT, relief=tk.FLAT, padx=int(16 * k),
                  pady=int(4 * k), cursor="hand2").pack(side=tk.RIGHT)

        # 可滚动区域
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill=tk.BOTH, expand=True, padx=int(20 * k), pady=(0, int(16 * k)))
        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        scroll = tk.Scrollbar(body, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.inner = tk.Frame(self.canvas, bg=BG)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _on_inner(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)

    def _on_wheel(self, event):
        try:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass

    # ---------- 内容 ----------
    def _fill(self):
        items = homework.today_items()
        self.subtitle.config(
            text=f"{datetime.now().strftime('%Y-%m-%d')} · 共 {len(items)} 项")
        k = dpi_scale(self.root)
        for item in items:
            card = tk.Frame(self.inner, bg=BG_CARD)
            card.pack(fill=tk.X, padx=int(8 * k), pady=int(6 * k))
            tk.Label(card, text=str(item.get("subject") or "作业"),
                     font=(FONT, int(15 * k), "bold"), bg=BG_CARD, fg=FG_TITLE,
                     anchor="w").pack(fill=tk.X, padx=int(16 * k),
                                      pady=(int(10 * k), int(2 * k)))
            content = str(item.get("content") or "").strip()
            if content:
                tk.Label(card, text=content, font=(FONT, int(13 * k)),
                         bg=BG_CARD, fg=FG_TEXT, justify=tk.LEFT, anchor="w",
                         wraplength=max(self.screen_w - int(120 * k), 320)).pack(
                    fill=tk.X, padx=int(16 * k), pady=(0, int(8 * k)))
            images = item.get("images") or []
            if images:
                row = tk.Frame(card, bg=BG_CARD)
                row.pack(fill=tk.X, padx=int(16 * k), pady=(0, int(12 * k)))
                for rel in images[:4]:
                    photo = self._load_photo(rel, int(300 * k))
                    if photo is not None:
                        tk.Label(row, image=photo, bg=BG_CARD).pack(
                            side=tk.LEFT, padx=(0, int(10 * k)))

    def _load_photo(self, rel: str, max_w: int):
        path = homework.image_path(rel)
        if path is None:
            return None
        try:
            from PIL import Image, ImageTk
            img = Image.open(path)
            img.thumbnail((max_w, max_w))
            photo = ImageTk.PhotoImage(img)
            self._images.append(photo)
            return photo
        except Exception:
            return None

    def _close(self):
        try:
            self.root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        HomeworkWindow()
    except KeyboardInterrupt:
        sys.exit(0)
