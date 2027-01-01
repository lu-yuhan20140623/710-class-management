"""身份与密钥存储：教师手机号、学生密钥、值日生任命。

实现已迁至 C++ 核心（native/src/core_roles.cpp），此处只做转发。
角色数据的读写、哈希与校验全部由 native.call("core.roles.*") 完成，
本文件仅保留常量与数据文件路径供界面引用。
"""

from __future__ import annotations

from core import native, paths

APP_DIR = paths.app_root()

ROLES_FILE = APP_DIR / "roles.json"

KIND_SCORE = "score"
KIND_HYGIENE = "hygiene"
KIND_LABELS = {KIND_SCORE: "积分管理", KIND_HYGIENE: "卫生管理"}


def _pair(action: str, args: dict | None = None) -> tuple[bool, str]:
    """把核心返回的 [ok, msg] 转回原来的 (ok, msg)。"""
    ok, value = native.try_call(action, args)
    if not ok or not isinstance(value, list) or len(value) < 2:
        return False, str(value)
    return bool(value[0]), str(value[1])


# ---------------- 教师手机号 ----------------
def get_phone() -> str:
    ok, value = native.try_call("core.roles.get_phone")
    return str(value or "") if ok else ""


def set_phone(phone: str) -> tuple[bool, str]:
    return _pair("core.roles.set_phone", {"phone": phone})


def verify_phone(phone: str) -> bool:
    ok, value = native.try_call("core.roles.verify_phone", {"phone": phone})
    return bool(value) if ok else False


# ---------------- 学生密钥 ----------------
def student_is_custom(sid: str) -> bool:
    ok, value = native.try_call("core.roles.student_is_custom", {"sid": sid})
    return bool(value) if ok else False


def student_verify(sid: str, key: str) -> bool:
    ok, value = native.try_call("core.roles.student_verify", {"sid": sid, "key": key or ""})
    return bool(value) if ok else False


def student_set_key(sid: str, new_key: str) -> tuple[bool, str]:
    return _pair("core.roles.student_set_key", {"sid": sid, "new_key": new_key})


def student_reset_with_phone(sid: str, phone: str, new_key: str) -> tuple[bool, str]:
    return _pair("core.roles.student_reset_with_phone",
                 {"sid": sid, "phone": phone, "new_key": new_key})


def rename_student(old_sid: str, new_sid: str) -> tuple[bool, str]:
    """学号变更时迁移自定义密钥与值日生任命，避免登录身份丢失。"""
    return _pair("core.roles.rename_student", {"old_sid": old_sid, "new_sid": new_sid})


# ---------------- 值日生任命 ----------------
def duties() -> list[dict]:
    ok, value = native.try_call("core.roles.duties")
    return list(value) if ok and isinstance(value, list) else []


def duties_for(sid: str) -> list[dict]:
    ok, value = native.try_call("core.roles.duties_for", {"sid": sid})
    return list(value) if ok and isinstance(value, list) else []


def add_duty(sid: str, name: str, role: str, kind: str,
             key: str = "") -> tuple[bool, str, dict | None]:
    ok, value = native.try_call("core.roles.add_duty",
                                {"sid": sid, "name": name, "role": role,
                                 "kind": kind, "key": key or ""})
    if not ok or not isinstance(value, list) or len(value) < 2:
        return False, str(value), None
    duty = value[2] if len(value) > 2 else None
    return bool(value[0]), str(value[1]), (duty if isinstance(duty, dict) else None)


def remove_duty(duty_id: str) -> tuple[bool, str]:
    return _pair("core.roles.remove_duty", {"duty_id": duty_id})


def find_duty(duty_id: str) -> dict | None:
    ok, value = native.try_call("core.roles.find_duty", {"duty_id": duty_id})
    return value if ok and isinstance(value, dict) else None


def duty_verify(duty: dict, key: str) -> bool:
    ok, value = native.try_call("core.roles.duty_verify",
                                {"duty": duty or {}, "key": key or ""})
    return bool(value) if ok else False


def duty_set_key(duty_id: str, new_key: str) -> tuple[bool, str]:
    return _pair("core.roles.duty_set_key", {"duty_id": duty_id, "new_key": new_key})


def duty_reset_with_phone(duty_id: str, phone: str, new_key: str) -> tuple[bool, str]:
    return _pair("core.roles.duty_reset_with_phone",
                 {"duty_id": duty_id, "phone": phone, "new_key": new_key})


def kind_label(kind: str) -> str:
    ok, value = native.try_call("core.roles.kind_label", {"kind": kind})
    return str(value) if ok and value else KIND_LABELS.get(kind, kind)
