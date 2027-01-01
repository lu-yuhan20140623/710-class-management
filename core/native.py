"""C++ 核心（timetable_core.dll）的 Python 绑定。

Windows 端所有业务逻辑都在 C++ 核心里，Python 只做界面与调用：
    from core import native
    cfg = native.call("store.schedule.config")

约定：
    - 动作名 "域.动作"，参数与返回值均为 JSON 可序列化对象
    - 失败抛 native.NativeError（带 code），需要 (ok, msg) 风格时用 native.try_call
"""
from __future__ import annotations

import ctypes
import datetime
import json
import os
import sys
import threading
from pathlib import Path

DLL_NAME = "timetable_core.dll"

_lock = threading.RLock()
_lib = None
_root = None


class NativeError(RuntimeError):
    """核心返回的业务错误。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _candidate_paths() -> list[Path]:
    """按优先级给出 DLL 位置：程序目录 → app 上层 → 仓库 native/build。"""
    here = Path(__file__).resolve()
    app_dir = here.parents[1]                    # 开发态：仓库根；打包后：<安装目录>
    out = [app_dir / DLL_NAME, app_dir / "native" / "build" / DLL_NAME]
    if getattr(sys, "frozen", False):
        out.insert(0, Path(sys.executable).resolve().parent / DLL_NAME)
    out.append(here.parent / DLL_NAME)
    seen, unique = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    return unique


def _data_root() -> str:
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve().parent)
    return str(Path(__file__).resolve().parents[1])


def library() -> ctypes.CDLL:
    """惰性加载并初始化 DLL（多进程各自初始化，幂等）。"""
    global _lib, _root
    with _lock:
        if _lib is not None:
            return _lib
        last_error = None
        for path in _candidate_paths():
            if not path.is_file():
                continue
            try:
                lib = ctypes.CDLL(str(path))
            except OSError as exc:            # 位数不匹配 / 依赖缺失
                last_error = exc
                continue
            lib.tt_init.argtypes = [ctypes.c_char_p]
            lib.tt_init.restype = ctypes.c_int
            lib.tt_call.argtypes = [ctypes.c_char_p]
            lib.tt_call.restype = ctypes.c_void_p
            lib.tt_free.argtypes = [ctypes.c_void_p]
            lib.tt_free.restype = None
            lib.tt_version.restype = ctypes.c_char_p
            lib.tt_actions.restype = ctypes.c_void_p
            root = _data_root()
            if lib.tt_init(root.encode("utf-8")) != 0:
                raise NativeError("init_failed", f"C++ 核心初始化失败：{path}")
            _lib = lib
            _root = root
            return lib
        raise NativeError(
            "library_missing",
            f"未找到 {DLL_NAME}，请先构建 C++ 核心（native/build）。已尝试："
            + ", ".join(str(p) for p in _candidate_paths())
            + (f"；最后一次加载错误：{last_error}" if last_error else ""),
        )


def version() -> str:
    return library().tt_version().decode("utf-8")


def actions() -> list[str]:
    lib = library()
    raw = lib.tt_actions()
    if not raw:
        return []
    try:
        return json.loads(ctypes.string_at(raw).decode("utf-8"))
    finally:
        lib.tt_free(raw)


def _json_default(obj):
    """参数里的日期/时间对象转成与核心一致的字符串格式，避免 json.dumps 崩溃。"""
    if isinstance(obj, datetime.datetime):
        return obj.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(obj, datetime.date):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, datetime.time):
        return obj.strftime("%H:%M")
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, (set, frozenset, tuple)):
        return list(obj)
    raise TypeError(f"无法序列化为 JSON：{type(obj).__name__}")


def call(action: str, args: dict | None = None):
    """调用核心动作，返回其 data 部分；失败抛 NativeError。"""
    lib = library()
    payload = json.dumps({"action": action, "args": args or {}},
                         ensure_ascii=False, default=_json_default)
    raw = lib.tt_call(payload.encode("utf-8"))
    if not raw:
        raise NativeError("no_response", f"核心无响应：{action}")
    try:
        reply = json.loads(ctypes.string_at(raw).decode("utf-8"))
    finally:
        lib.tt_free(raw)
    if not reply.get("ok"):
        err = reply.get("error") or {}
        raise NativeError(err.get("code", "unknown"), err.get("message") or f"{action} 调用失败")
    return reply.get("data")


def try_call(action: str, args: dict | None = None):
    """(ok, data_or_message) 风格，便于沿用旧的布尔返回约定。"""
    try:
        return True, call(action, args)
    except NativeError as exc:
        return False, str(exc)


def data_root() -> str:
    library()
    return _root or ""
