"""密钥管理：SHA256 + 随机 salt，持久化到 password.json（默认密码 "710"）。

实现已迁至 C++ 核心（native/src/core_auth.cpp），此处只做转发。
校验密码、改密请求、锁定 password.json 等全部由 native.call("core.auth.*") 完成，
本文件仅保留数据文件路径等模块级常量供界面与后台进程引用。
"""
from __future__ import annotations

import os
from pathlib import Path

from core import native, paths

# 打包为 exe 后，数据文件放在 exe 同目录；源码运行则放在脚本目录
APP_DIR = paths.app_root()
PW_FILE = APP_DIR / "password.json"
PW_REQUEST = APP_DIR / ".pwd_request.json"
PW_RESPONSE = APP_DIR / ".pwd_response.json"
DEFAULT_PASSWORD = "710"
PW_CHANGE_TIMEOUT = 6.0


def _backup_dir() -> Path:
    """备份放在用户目录，避免与安装目录里的 password.json 一起被误删。"""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        return Path(base) / "ClassSchedule"
    return Path.home() / ".class_schedule"


# 密码文件的可恢复副本 + “曾经初始化过”的标记（都不含明文，只有 salt/hash）
BACKUP_FILE = _backup_dir() / "password.bak.json"
INIT_MARK = _backup_dir() / "initialized.marker"


class PasswordFileError(Exception):
    """密码文件损坏 / 被篡改。"""


def _pair(action: str, args: dict | None = None) -> tuple[bool, str]:
    """把核心返回的 [ok, msg] 转回原来的 (ok, msg)。"""
    ok, value = native.try_call(action, args)
    if not ok or not isinstance(value, list) or len(value) < 2:
        return False, str(value)
    return bool(value[0]), str(value[1])


# ---------------- 校验 ----------------
def verify(password: str) -> bool:
    """校验密码是否正确；文件损坏时一律不通过。"""
    ok, value = native.try_call("core.auth.verify", {"password": password or ""})
    return bool(value) if ok else False


def is_default() -> bool:
    """当前是否还是默认密码 '710'。"""
    ok, value = native.try_call("core.auth.is_default")
    return bool(value) if ok else False


# ---------------- 修改密钥（交给后台进程） ----------------
def change_password(old_password: str, new_password: str) -> tuple[bool, str]:
    """修改密码，返回 (成功, 消息)。"""
    return _pair("core.auth.change_password",
                 {"old_password": old_password, "new_password": new_password})


def reset_password_by_phone(phone: str, new_password: str) -> tuple[bool, str]:
    """忘记密钥：用教师绑定手机号验证后重置（无需验证码）。"""
    return _pair("core.auth.reset_password_by_phone",
                 {"phone": phone, "new_password": new_password})


# ---------------- 后台进程：锁定 / 处理请求 ----------------
def is_locked() -> bool:
    ok, value = native.try_call("core.auth.is_locked")
    return bool(value) if ok else False


def lock_password_file() -> tuple[bool, str]:
    """后台进程调用：锁住 password.json（他人可读，不可写/删/改名）。"""
    return _pair("core.auth.lock_password_file")


def unlock_password_file():
    native.try_call("core.auth.unlock_password_file")


def process_password_requests() -> bool:
    """后台进程调用：处理 GUI 提交的改密请求。返回是否处理了一条请求。"""
    ok, value = native.try_call("core.auth.process_password_requests")
    return bool(value) if ok else False
