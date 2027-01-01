"""局域网直连服务：把课表、积分、卫生数据实时发给手机端。

实现已迁至 C++ 核心（native/src/net_lan.cpp），此处只做转发：
动作名 = "net.lan." + 原函数名，HTTP 服务端、SSE 推送、设备配对与家长端全部在核心里。
"""

from __future__ import annotations

from core import native

# ===================== 启停 =====================
def start(port: int | None = None, host: str = "0.0.0.0") -> tuple[bool, str, str]:
    """启动 HTTP 服务。返回 (本进程是否已成功提供服务, 提示, 访问地址)。"""
    ok, message, url = native.call("net.lan.start", {"port": port, "host": host})
    return bool(ok), str(message), str(url)


def stop():
    """停止服务（主要用于开发调试）。"""
    native.call("net.lan.stop")


def status() -> dict:
    return native.call("net.lan.status")


def snapshot() -> dict:
    """完整数据快照（课表 + 状态 + 积分 + 卫生 + 作业）。"""
    return native.call("net.lan.snapshot")


# ===================== 家长端 =====================
def set_parent_context(class_id: str, class_name: str, accounts: list):
    """云同步把班级 ID 与家长账号哈希推给局域网服务；有变化才写盘。"""
    native.call("net.lan.set_parent_context",
                {"class_id": class_id, "class_name": class_name, "accounts": accounts})


def parent_class_info() -> dict:
    return native.call("net.lan.parent_class_info")


def class_name() -> str:
    return native.call("net.lan.class_name")


def roster_rows() -> list:
    """当前班级名单（学号 / 姓名 / 小组），云同步注册班级时上传。"""
    return native.call("net.lan.roster_rows")


def parent_students(class_id: str) -> list:
    return native.call("net.lan.parent_students", {"class_id": class_id})


def parent_login(class_id: str, sid: str, key: str) -> dict:
    """校验班级 ID + 学生 + 密钥；成功返回一次性 token。"""
    return native.call("net.lan.parent_login",
                       {"class_id": class_id, "sid": sid, "key": key})


def parent_token_info(token: str) -> dict | None:
    return native.call("net.lan.parent_token_info", {"token": token})


def parent_snapshot(sid: str) -> dict:
    """家长只看：自己孩子 + 所属小组的积分、卫生、排名，以及班级课程表。"""
    return native.call("net.lan.parent_snapshot", {"sid": sid})


# ===================== 局域网设备授权 =====================
def lan_pc_id() -> str:
    """给手机输入的“电脑 ID”：优先用云同步设备 ID，没有则用主机名。"""
    return native.call("net.lan.lan_pc_id")


def authorized_devices() -> list:
    return native.call("net.lan.authorized_devices")


def is_authorized(device_id: str) -> bool:
    return native.call("net.lan.is_authorized", {"device_id": device_id})


def touch_device(device_id: str):
    native.call("net.lan.touch_device", {"device_id": device_id})


def authorize_device(device_id: str, name: str = "", ip: str = "") -> dict:
    return native.call("net.lan.authorize_device",
                       {"device_id": device_id, "name": name, "ip": ip})


def remove_device(device_id: str) -> bool:
    return native.call("net.lan.remove_device", {"device_id": device_id})


def submit_pair(device_id: str, name: str, ip: str) -> dict:
    """登记一次配对请求；同一设备已有待确认请求时复用。"""
    return native.call("net.lan.submit_pair",
                       {"device_id": device_id, "name": name, "ip": ip})


def pending_pairs() -> list:
    return native.call("net.lan.pending_pairs")


def pair_status(rid: str) -> dict:
    return native.call("net.lan.pair_status", {"rid": rid})


def decide_pair(rid: str, approve: bool) -> bool:
    return native.call("net.lan.decide_pair", {"rid": rid, "approve": bool(approve)})


# ===================== 手机端确认（重置密钥授权） =====================
def submit_approval(kind: str, title: str, detail: str = "") -> dict:
    return native.call("net.lan.submit_approval",
                       {"kind": kind, "title": title, "detail": detail})


def pending_approvals() -> list:
    return native.call("net.lan.pending_approvals")


def decide_approval(rid: str, approve: bool) -> bool:
    return native.call("net.lan.decide_approval", {"rid": rid, "approve": bool(approve)})


def approval_status(rid: str) -> str:
    return native.call("net.lan.approval_status", {"rid": rid})


# ===================== 地址 =====================
def configured_port() -> int:
    """端口可在 settings.json 里用 lan_port 覆盖。"""
    return native.call("net.lan.configured_port")


def lan_ip() -> str:
    """本机在局域网中的 IPv4 地址。"""
    return native.call("net.lan.lan_ip")


def base_url() -> str:
    return native.call("net.lan.base_url")


if __name__ == "__main__":
    import time

    ok, message, url = start()
    print(message, url, flush=True)
    print("接口：/api/snapshot  /api/state  /api/events", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop()
