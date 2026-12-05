"""作业数据层：手机端 / 网页端布置的作业，统一存到电脑端展示。

设计：
- 电脑端不再提供作业插件，只能由手机端（通过绑定后的云端通道）或网页端布置
- 数据存 homework_data.json，图片存 homework_images/
- 晚辅下课后由后台常驻进程拉起全屏作业窗口展示当天作业

一条作业：
    {
        "id": "...", "date": "2026-12-05", "class_name": "七年级10班",
        "subject": "数学", "content": "完成练习册 P12",
        "images": ["homework_images/xxx.jpg"],
        "source": "phone" | "web", "author": "", "created_at": "..."
    }
"""

import base64
import binascii
import json
import os
import secrets
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent.resolve()
else:
    APP_DIR = Path(__file__).parent.resolve()

DATA_FILE = APP_DIR / "homework_data.json"
IMAGE_DIR = APP_DIR / "homework_images"

MAX_CONTENT = 2000      # 文字上限
MAX_IMAGES = 4          # 每条作业最多图片数
MAX_IMAGE_BYTES = 5 * 1024 * 1024   # 单张图片上限 5MB
KEEP_DAYS = 30          # 只保留最近 30 天，自动清理旧数据

# 云端线程与网页请求可能同时写，读-改-写必须串行
_lock = threading.Lock()


# ===================== 存储 =====================
def _load_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json(path: Path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _class_name() -> str:
    classes = _load_json(APP_DIR / "class_data.txt", [])
    if isinstance(classes, list):
        for name in classes:
            if isinstance(name, str) and name.strip():
                return name.strip()
    return "七年级10班"


def load_items() -> list:
    data = _load_json(DATA_FILE, {})
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    return [it for it in items if isinstance(it, dict) and it.get("date")]


def _write_items(items: list):
    _save_json(DATA_FILE, {"items": items})


# ===================== 图片 =====================
def _guess_ext(raw: bytes) -> str:
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if raw[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    return ".png"


def _decode_image(token: str) -> bytes | None:
    """把 base64（可带 data:image/...;base64, 前缀）解成字节。"""
    text = str(token or "").strip()
    if not text:
        return None
    if text.startswith("data:") and "," in text:
        text = text.split(",", 1)[1]
    text = "".join(text.split())          # 去掉换行/空格
    try:
        raw = base64.b64decode(text, validate=False)
    except (binascii.Error, ValueError):
        return None
    return raw or None


def _save_images(item_id: str, images: list) -> list:
    """保存 base64 图片，返回相对路径列表。"""
    saved = []
    if not isinstance(images, list):
        return saved
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    for index, token in enumerate(images[:MAX_IMAGES]):
        raw = _decode_image(token)
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            continue
        name = f"{item_id}_{index}{_guess_ext(raw)}"
        try:
            (IMAGE_DIR / name).write_bytes(raw)
        except OSError:
            continue
        saved.append(f"homework_images/{name}")
    return saved


def image_path(rel: str) -> Path | None:
    """把相对路径转成绝对路径，防止目录穿越。"""
    name = os.path.basename(str(rel or ""))
    if not name:
        return None
    path = IMAGE_DIR / name
    return path if path.is_file() else None


# ===================== 清理 =====================
def _prune(items: list) -> list:
    """删除 KEEP_DAYS 天之前的作业，并清掉对应图片。"""
    cutoff = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    kept = []
    removed_images = []
    for item in items:
        day = str(item.get("date") or "")
        if day and day < cutoff:
            removed_images.extend(item.get("images") or [])
            continue
        kept.append(item)
    for rel in removed_images:
        path = image_path(rel)
        if path is not None:
            try:
                path.unlink()
            except OSError:
                pass
    return kept


# ===================== 对外接口 =====================
def add_homework(day: str, subject: str, content: str, images=None,
                 source: str = "", author: str = "") -> tuple[bool, str, dict | None]:
    """新增一条作业。图片为 base64 列表。返回 (成功, 提示, 作业)。"""
    day = str(day or "").strip() or date.today().isoformat()
    subject = str(subject or "").strip() or "其他"
    content = str(content or "").strip()
    if not content and not images:
        return False, "请填写作业内容或添加图片", None
    if len(content) > MAX_CONTENT:
        return False, f"作业内容不能超过 {MAX_CONTENT} 字", None

    item_id = f"{time.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"
    saved_images = _save_images(item_id, images or [])

    item = {
        "id": item_id,
        "date": day,
        "class_name": _class_name(),
        "subject": subject,
        "content": content,
        "images": saved_images,
        "source": str(source or ""),
        "author": str(author or ""),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _lock:
        items = _prune(load_items())
        items.append(item)
        items.sort(key=lambda it: (str(it.get("date") or ""), str(it.get("created_at") or "")))
        _write_items(items)
    return True, "已布置", item


def delete_homework(item_id: str) -> bool:
    with _lock:
        items = load_items()
        target = next((it for it in items if it.get("id") == item_id), None)
        if target is None:
            return False
        for rel in target.get("images") or []:
            path = image_path(rel)
            if path is not None:
                try:
                    path.unlink()
                except OSError:
                    pass
        _write_items([it for it in items if it.get("id") != item_id])
        return True


def items_for(day: str | None = None) -> list:
    day = day or date.today().isoformat()
    return [it for it in load_items() if str(it.get("date") or "") == day]


def today_items() -> list:
    return items_for(date.today().isoformat())


def recent_items(days: int = 7) -> list:
    cutoff = (date.today() - timedelta(days=max(1, days))).isoformat()
    items = [it for it in load_items() if str(it.get("date") or "") >= cutoff]
    items.sort(key=lambda it: (str(it.get("date") or ""), str(it.get("created_at") or "")),
               reverse=True)
    return items


def snapshot_view() -> dict:
    """给手机 / SSE 快照用的作业视图。"""
    return {
        "today": date.today().isoformat(),
        "today_items": today_items(),
        "recent": recent_items(7),
    }
