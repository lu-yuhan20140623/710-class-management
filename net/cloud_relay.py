"""Gitee 云端中继的 Python 入口。

实现已迁至 C++ 核心（native/src/net_cloud.cpp、crypto.cpp），此处只做转发：
Diffie-Hellman 协商、AES-256-GCM 加解密、发布/拉取循环全在 C++ 里。

二进制量（私钥、公钥、共享值、密钥）在 JSON 里用十六进制字符串传递。
"""

from core import native, paths

APP_DIR = paths.app_root()

SETTINGS_FILE = APP_DIR / "settings.json"
# 后台服务写、主界面读：两端是不同进程，界面的 status() 只能靠这个文件
STATUS_FILE = APP_DIR / "relay_status.json"

DEFAULT_OWNER = "lu-yuhan20140623"
DEFAULT_REPO = "710"
DEFAULT_BRANCH = "master"
# 令牌不入库：优先读 settings.json，其次读本地 relay_secret.json
SECRET_FILE = APP_DIR / "relay_secret.json"

PC_PUB_PATH = "relay/pc_pub.json"
PHONE_PUB_PATH = "relay/phone_pub.json"
STATE_PATH = "relay/state.enc"
ACTIONS_PATH = "relay/phone.enc"

PUBLISH_MIN_GAP = 10.0
PULL_ACTIONS_GAP = 4.0
PHONE_PUB_CHECK_GAP = 30.0
TICK = 2.0
AAD = b"class-schedule-relay-v1"

# RFC 3526 2048 位 MODP 群（group 14），g = 2
P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14"
    "374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406"
    "B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A1"
    "63BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356"
    "208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E"
    "462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2B"
    "CBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FF"
    "FFFFFFFFFFFFFF",
    16,
)
G = 2
_PRIV_BYTES = 32


# ===================== 配置 =====================
def config() -> dict:
    return native.call("net.relay.config")


def save_config(**kwargs):
    native.call("net.relay.save_config", kwargs)


# ===================== 模幂密钥协商 =====================
def _public_value(priv: int) -> int:
    return int(native.call("net.relay._public_value",
                           {"priv": format(int(priv), "x")}), 16)


def _shared_secret(priv: int, peer: int) -> int:
    return int(native.call("net.relay._shared_secret",
                           {"priv": format(int(priv), "x"),
                            "peer": format(int(peer), "x")}), 16)


def _aes_key(shared: int) -> bytes:
    return bytes.fromhex(
        native.call("net.relay._aes_key", {"shared": format(int(shared), "x")}))


def encrypt_text(key: bytes, text: str) -> str:
    return native.call("net.relay.encrypt_text",
                       {"key": bytes(key).hex(), "text": text})


def decrypt_text(key: bytes, token: str) -> str:
    return native.call("net.relay.decrypt_text",
                       {"key": bytes(key).hex(), "token": token})


def _stable_view(snap: dict) -> dict:
    return native.call("net.relay._stable_view", {"snap": snap})


def _digest(snap: dict) -> str:
    return native.call("net.relay._digest", {"snap": snap})


def _persistent_priv() -> int:
    """中继用的 DH 私钥由 C++ 持久化在 settings.json，重启不会换密钥。"""
    return int(native.call("net.relay._persistent_priv"), 16)


# ===================== 中继服务 =====================
def start(log=print):
    # log 只为兼容旧签名：C++ 不接受 Python 回调，日志写到 logs/native.log
    native.call("net.relay.start")


def stop():
    native.call("net.relay.stop")


def status() -> dict:
    return native.call("net.relay.status")
