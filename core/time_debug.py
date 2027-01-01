"""
系统时间调试工具（临时使用）：检测管理员权限、修改/恢复 Windows 系统时间。

实现已迁至 C++ 核心（native/src/core_misc.cpp），此处只做转发：
改时间、取网络北京时间、残留标记全部由 native.call("core.time.*") 负责，
本文件仅保留 _MARKER 路径常量与管理员权限判断。
"""

import ctypes
from datetime import datetime

from core import native, paths

# 记录“系统时间被临时改过、还没恢复”：程序崩溃/断电后下次启动据此自动校正
_MARKER = paths.app_root() / "time_modified.marker"


def time_was_modified() -> bool:
    """上次改过系统时间却没能恢复（崩溃、断电、强杀进程）。"""
    ok, value = native.try_call("core.time.time_was_modified")
    return bool(value) if ok else False


def auto_restore_if_needed() -> str | None:
    """启动阶段调用：发现残留标记就恢复北京时间，返回提示（无需恢复时返回 None）。"""
    ok, value = native.try_call("core.time.auto_restore_if_needed")
    return str(value) if ok and value else None


def is_admin() -> bool:
    """当前进程是否拥有管理员权限（核心无对应动作，保留本地判断）。"""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def set_system_time(target: datetime) -> tuple[bool, str]:
    """把 Windows 系统时间设置为 target，返回 (成功, 消息)。"""
    ok, value = native.try_call("core.time.set_system_time",
                                {"target": target.strftime("%Y-%m-%d %H:%M:%S")})
    if not ok or not isinstance(value, list) or len(value) < 2:
        return False, str(value)
    return bool(value[0]), str(value[1])


def get_network_time() -> datetime | None:
    """从网络获取北京时间（UTC+8），失败返回 None。"""
    ok, value = native.try_call("core.time.get_network_time")
    if not ok or not value:
        return None
    try:
        return datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def restore_beijing_time() -> tuple[bool, str]:
    """恢复系统时间为北京时间（优先网络时间，失败则用本机时间）。"""
    ok, value = native.try_call("core.time.restore_beijing_time")
    if not ok or not isinstance(value, list) or len(value) < 2:
        return False, str(value)
    return bool(value[0]), str(value[1])
