"""作业数据层：手机端 / 网页端布置的作业，统一存到电脑端展示。

实现已迁至 C++ 核心（native/src/store_homework.cpp），此处只做转发：
本文件不再读写文件、不解码图片，动作名 = "store.homework." + 原函数名。

一条作业：
    {
        "id": "...", "date": "2026-12-05", "class_name": "七年级10班",
        "subject": "数学", "content": "完成练习册 P12",
        "images": ["homework_images/xxx.jpg"],
        "source": "phone" | "web", "author": "", "created_at": "..."
    }
"""
from pathlib import Path

from core import native, paths

APP_DIR = paths.app_root()

DATA_FILE = APP_DIR / "homework_data.json"
IMAGE_DIR = APP_DIR / "homework_images"

MAX_CONTENT = 2000      # 文字上限
MAX_IMAGES = 4          # 每条作业最多图片数
MAX_IMAGE_BYTES = 5 * 1024 * 1024   # 单张图片上限 5MB
KEEP_DAYS = 30          # 只保留最近 30 天，自动清理旧数据


# ===================== 对外接口 =====================
def load_items() -> list:
    return native.call("store.homework.load_items")


def add_homework(day: str, subject: str, content: str, images=None,
                 source: str = "", author: str = "") -> tuple[bool, str, dict | None]:
    """新增一条作业。图片为 base64 列表。返回 (成功, 提示, 作业)。"""
    return tuple(native.call("store.homework.add_homework", {
        "day": day,
        "subject": subject,
        "content": content,
        "images": images or [],
        "source": source,
        "author": author,
    }))


def delete_homework(item_id: str) -> bool:
    return native.call("store.homework.delete_homework", {"item_id": item_id})


def items_for(day: str | None = None) -> list:
    return native.call("store.homework.items_for", {"day": day or ""})


def today_items() -> list:
    return native.call("store.homework.today_items")


def recent_items(days: int = 7) -> list:
    return native.call("store.homework.recent_items", {"days": days})


def snapshot_view() -> dict:
    """给手机 / SSE 快照用的作业视图。"""
    return native.call("store.homework.snapshot_view")


def image_path(rel: str) -> Path | None:
    """把相对路径转成绝对路径，防止目录穿越。"""
    path = native.call("store.homework.image_path", {"rel": rel})
    return Path(path) if path else None
