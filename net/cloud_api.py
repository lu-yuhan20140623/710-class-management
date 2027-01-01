"""官网后端云同步的 Python 入口。

实现已迁至 C++ 核心（native/src/net_cloud.cpp），此处只做转发：
HTTPS 请求、主域/兜底切换、注册、加密上传与指令轮询全在 C++ 里。

动作名见 net.cloud.*（11 个），与原 Python 函数一一对应。
"""

from core import native
from net import cloud_relay

try:
    from core.version import VERSION
except Exception:                                    # pragma: no cover
    VERSION = ""

BASE_PRIMARY = "https://20261120-class-management.top"
# 旧站点降级为兜底：主域不可达或返回 5xx 时自动切过来
BASE_FALLBACK = "https://710-class-management.pages.dev"
BASE_DEFAULT = BASE_PRIMARY
# 老配置里的历史站点：启动时一次性迁到新主域
LEGACY_BASES = {"https://classmanagement.de5.net",
                "https://710-class-management.pages.dev"}
SETTINGS_FILE = cloud_relay.SETTINGS_FILE
STATUS_FILE = cloud_relay.APP_DIR / "cloud_status.json"

TICK = 2.0
# 手机 -> 电脑的指令轮询：8 秒一次足够，降低后端请求量
ACTIONS_POLL_GAP = 8.0
# 已绑定手机列表 30 秒刷新一次即可
PHONES_REFRESH_GAP = 30.0
PUBLISH_MIN_GAP = 10.0
RELAY_FALLBACK_AFTER = 20.0
# 已切到兜底域后，每隔这么久重新试一次主域
PRIMARY_RETRY_GAP = 300.0

UA = f"ClassSchedulePC/{VERSION or '2.2.2'}"


# ===================== 配置 =====================
def config() -> dict:
    return native.call("net.cloud.config")


def save_config(**kwargs):
    native.call("net.cloud.save_config", kwargs)


# ===================== 由电脑端发起绑定 =====================
def _pc_device() -> dict:
    return native.call("net.cloud._pc_device")


def bind_phone(phone_id: str, replace: bool = False) -> dict:
    """电脑端输入手机设备 ID 发起绑定；手机确认后才生效。"""
    return native.call("net.cloud.bind_phone",
                       {"phone_id": phone_id, "replace": bool(replace)})


def bind_status(phone_id: str, request_id: str) -> dict:
    """查这次绑定手机有没有确认（pending / approved / denied / expired）。"""
    return native.call("net.cloud.bind_status",
                       {"phone_id": phone_id, "request_id": request_id})


# ===================== 同步服务 =====================
def start(log=print):
    # log 只为兼容旧签名：C++ 不接受 Python 回调，日志写到 logs/native.log
    native.call("net.cloud.start")


def stop():
    native.call("net.cloud.stop")


def status() -> dict:
    return native.call("net.cloud.status")


def forget_binding():
    """重新注册设备：只清设备凭据，保留密钥对。"""
    native.call("net.cloud.forget_binding")


# ===================== 设置界面用 =====================
def list_phones() -> list:
    """读当前已绑定手机（主界面进程直接调后端，后台不在也能看）。"""
    return native.call("net.cloud.list_phones")


def revoke_phone(phone_id: str):
    native.call("net.cloud.revoke_phone", {"phone_id": phone_id})
