"""个性化设置持久化（settings.json → personalization 字段）。

包含：
- theme:      follow_system（默认 True）+ mode（light 默认 / dark）
- schedule:   auto_fit（默认 True）+ cell_w / cell_h（固定科目显示大小 px）+ nav（paging 翻页 / slide 滑动）
- long_text:  mode（width 自适应宽度默认 / wrap 文字换行 + 自适应高度）

读写保持 settings.json 中的其他字段不变，任何非法值都会被钳制回默认值。
"""

from __future__ import annotations

import copy
import json
import threading

from core import paths

SETTINGS_FILE = paths.app_root() / "settings.json"
_LOCK = threading.RLock()
_CACHE = None
_CACHE_SIG = None

DEFAULT = {
    "theme": {"follow_system": True, "mode": "light"},
    "schedule": {
        "auto_fit": True,
        "cell_w": 120,
        "cell_h": 64,
        "nav": "paging",
    },
    "long_text": {"mode": "width"},
}

CELL_W_RANGE = (40, 480)
CELL_H_RANGE = (28, 320)


def _read_file() -> dict:
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        num = default
    return max(lo, min(hi, num))


def normalize(raw) -> dict:
    """把任意读入的数据规范成合法、完整的个性化配置。"""
    raw = raw if isinstance(raw, dict) else {}
    theme_raw = raw.get("theme") if isinstance(raw.get("theme"), dict) else {}
    sched_raw = raw.get("schedule") if isinstance(raw.get("schedule"), dict) else {}
    text_raw = raw.get("long_text") if isinstance(raw.get("long_text"), dict) else {}

    follow = bool(theme_raw.get("follow_system", DEFAULT["theme"]["follow_system"]))
    mode = str(theme_raw.get("mode", DEFAULT["theme"]["mode"]))
    if mode not in ("light", "dark"):
        mode = DEFAULT["theme"]["mode"]

    nav = str(sched_raw.get("nav", DEFAULT["schedule"]["nav"]))
    if nav not in ("paging", "slide"):
        nav = DEFAULT["schedule"]["nav"]

    text_mode = str(text_raw.get("mode", DEFAULT["long_text"]["mode"]))
    if text_mode not in ("width", "wrap"):
        text_mode = DEFAULT["long_text"]["mode"]

    return {
        "theme": {"follow_system": follow, "mode": mode},
        "schedule": {
            "auto_fit": bool(sched_raw.get("auto_fit", DEFAULT["schedule"]["auto_fit"])),
            "cell_w": _clamp_int(sched_raw.get("cell_w"), DEFAULT["schedule"]["cell_w"],
                                 *CELL_W_RANGE),
            "cell_h": _clamp_int(sched_raw.get("cell_h"), DEFAULT["schedule"]["cell_h"],
                                 *CELL_H_RANGE),
            "nav": nav,
        },
        "long_text": {"mode": text_mode},
    }


def load() -> dict:
    """读取并规范化个性化设置（返回副本；按文件 mtime 缓存，避免每秒渲染反复读盘）。"""
    global _CACHE, _CACHE_SIG
    with _LOCK:
        try:
            st = SETTINGS_FILE.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        if _CACHE is not None and sig == _CACHE_SIG:
            return copy.deepcopy(_CACHE)
        clean = normalize(_read_file().get("personalization"))
        _CACHE, _CACHE_SIG = clean, sig
        return copy.deepcopy(clean)


def save(data: dict) -> dict:
    """整体写入个性化设置，保留 settings.json 里其他键（上锁串行，避免覆盖其他模块写入）。"""
    global _CACHE, _CACHE_SIG
    with _LOCK:
        clean = normalize(data)
        content = _read_file()
        content["personalization"] = clean
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(content, f, ensure_ascii=False, indent=2)
            st = SETTINGS_FILE.stat()
            _CACHE_SIG = (st.st_mtime_ns, st.st_size)
        except OSError:
            _CACHE_SIG = None
        _CACHE = copy.deepcopy(clean)
        return copy.deepcopy(clean)


def update(patch: dict) -> dict:
    """按段落合并更新，返回最新完整配置。"""
    with _LOCK:
        data = load()
        patch = patch if isinstance(patch, dict) else {}
        for section in ("theme", "schedule", "long_text"):
            part = patch.get(section)
            if isinstance(part, dict):
                data.setdefault(section, {}).update(part)
        return save(data)


def schedule() -> dict:
    return load()["schedule"]


def long_text_mode() -> str:
    """返回长文本排版模式：'width'（自适应宽度，默认）或 'wrap'（换行 + 自适应高度）。"""
    return load()["long_text"]["mode"]
