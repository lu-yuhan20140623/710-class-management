"""官网后端同步：电脑与手机通过 20261120-class-management.top 交换加密数据。

链路：
    电脑 --(AES-GCM 加密快照)--> Netlify Functions + Blobs --(手机每 8 秒拉取)--> 手机
    手机 --(加密的确认/拒绝)--> 后端 --(电脑每 4 秒拉取)--> 电脑

和 cloud_relay.py 的区别：不再走 Gitee 的 Contents API（有频率限制），
但沿用同一套模幂（Diffie-Hellman）+ AES-256-GCM 密钥协商，服务端只存密文。

官网后端不可达时由本模块拉起 cloud_relay.py 作为备用通道。
"""

import json
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request

from net import lan_server
from store import homework
from net import cloud_relay
from net.cloud_relay import (
    _aes_key, _digest, _public_value, _shared_secret,
    decrypt_text, encrypt_text,
)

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

_lock = threading.RLock()
_service = None


class ApiUnreachable(Exception):
    """网络/证书/超时：换用 Gitee 中继兜底。"""


class ApiError(Exception):
    """后端明确返回了错误（code 为 HTTP 状态码，0 表示响应无法解析）。"""

    def __init__(self, message, code: int = 0):
        super().__init__(message)
        self.code = code


# ===================== 配置 =====================
def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _default_name() -> str:
    try:
        return socket.gethostname()[:24] or "教师电脑"
    except Exception:
        return "教师电脑"


def config() -> dict:
    data = _load_json(SETTINGS_FILE, {}) or {}
    raw = data.get("cloud_api") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        raw = {}
    base = str(raw.get("base") or "").strip().rstrip("/")
    if not base or base in LEGACY_BASES:
        if raw.get("base"):
            # 老配置里的旧站点地址一次性迁到新默认（直接写文件，避免 config 递归）
            raw["base"] = BASE_DEFAULT
            data["cloud_api"] = raw
            try:
                _save_json(SETTINGS_FILE, data)
            except OSError:
                pass
        base = BASE_DEFAULT
    return {
        "enabled": bool(raw.get("enabled", True)),
        "base": base,
        "name": str(raw.get("name") or _default_name()).strip(),
        "device_id": str(raw.get("device_id") or "").strip(),
        "secret": str(raw.get("secret") or "").strip(),
        "priv": str(raw.get("priv") or "").strip(),
    }


def save_config(**kwargs):
    data = _load_json(SETTINGS_FILE, {}) or {}
    if not isinstance(data, dict):
        data = {}
    current = config()
    current.update({k: v for k, v in kwargs.items() if v is not None})
    data["cloud_api"] = current
    _save_json(SETTINGS_FILE, data)


# ===================== HTTP =====================
def _call(method: str, base: str, path: str, payload=None,
          device=None, timeout: float = 6.0) -> dict:
    data = None
    headers = {"Content-Type": "application/json", "User-Agent": UA}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if device:
        headers["X-Device-Id"] = device["device_id"]
        headers["Authorization"] = "Bearer " + device["secret"]
    req = urllib.request.Request(base + path, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw or "{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            body = {}
        raise ApiError(body.get("error") or f"HTTP {e.code}", e.code)
    except (urllib.error.URLError, ssl.SSLError, TimeoutError, OSError) as e:
        raise ApiUnreachable(f"{type(e).__name__}: {e}")
    except ValueError as e:
        raise ApiError(f"响应不是合法 JSON: {e}")


# ===================== 主域 / 兜底 =====================
def _base_candidates(cfg: dict, active: str = "") -> list:
    """主域优先、旧域兜底；已降级时先只试当前域，避免每次都白等一次超时。"""
    primary = str(cfg.get("base") or BASE_PRIMARY).rstrip("/")
    first = active or primary
    order = [first, primary, BASE_FALLBACK]
    out = []
    for base in order:
        base = str(base or "").rstrip("/")
        if base and base not in out:
            out.append(base)
    return out


def _call_api(cfg: dict, method: str, path: str, payload=None, device=None,
              timeout: float = 6.0, active: str = ""):
    """按「主域 → 旧域兜底」顺序请求，返回 (响应, 实际生效的域名)。"""
    last = None
    for base in _base_candidates(cfg, active):
        try:
            return _call(method, base, path, payload, device=device,
                         timeout=timeout), base
        except ApiUnreachable as e:
            last = e
        except ApiError as e:
            # 4xx 是业务错误，换域名也没用；5xx / 响应异常才继续兜底
            if e.code < 500:
                raise
            last = e
    if last is None:
        raise ApiUnreachable("后端不可达")
    raise last


# ===================== 由电脑端发起绑定 =====================
def _pc_device() -> dict:
    cfg = config()
    if not (cfg["device_id"] and cfg["secret"]):
        raise ApiError("本机尚未注册，请稍后再试")
    return cfg


def bind_phone(phone_id: str, replace: bool = False) -> dict:
    """电脑端输入手机设备 ID 发起绑定；手机确认后才生效。"""
    cfg = _pc_device()
    if not cfg["priv"]:
        save_config(priv=format(secrets.randbits(256) | 1, "x"))
        cfg = config()
    payload = {
        "phoneId": phone_id.strip(),
        "pub": format(_public_value(int(cfg["priv"], 16)), "x"),
        "replace": bool(replace),
    }
    return _call_api(cfg, "POST", "/api/bind", payload,
                     device=cfg, timeout=8.0)[0]


def bind_status(phone_id: str, request_id: str) -> dict:
    """查这次绑定手机有没有确认（pending / approved / denied / expired）。"""
    cfg = _pc_device()
    return _call_api(cfg, "GET", f"/api/bind/{phone_id}/{request_id}",
                     device=cfg, timeout=6.0)[0]


# ===================== 同步服务 =====================
class CloudApiService:
    def __init__(self, log=print):
        self.log = log
        self._thread = None
        self._stop = threading.Event()
        self._priv = None
        self._phones = {}
        self._keys = {}
        self._members = {}
        self._class = {}
        self._roster_digest = ""
        self._last_class = 0.0
        self._publish_digest = {}
        self._last_publish = 0.0
        self._last_approvals = None
        self._last_actions = 0.0
        self._last_phones = 0.0
        self._last_pub = 0.0
        self._reset_phone = ""       # 重置密钥确认设备（电脑端绑定的那台手机）
        self._unreachable_since = 0.0
        self._relay_running = False
        self._net = False
        self._active_base = ""       # 当前生效的域名（空 = 用配置里的主域）
        self._fallback_since = 0.0   # 开始走兜底域的时间
        self._primary_retry_at = 0.0  # 下一次重新试主域的时间
        self._status = {
            "enabled": False, "reachable": False, "paired": False,
            "device_id": "", "base": "", "phones": 0,
            "uploaded_at": 0.0, "last_error": "", "mode": "api",
        }
        self._written = None
        self._written_at = 0.0

    # ---- 对外 ----
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="cloud-api",
                                        daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=3)
        self._thread = None
        if self._relay_running:
            cloud_relay.stop()
            self._relay_running = False

    def status(self) -> dict:
        with _lock:
            return dict(self._status)

    # ---- 主循环 ----
    def _run(self):
        while not self._stop.is_set():
            cfg = config()
            if not cfg["enabled"]:
                self._set_status(enabled=False, reachable=False, mode="api")
                self._stop.wait(TICK)
                continue

            try:
                self._sync(cfg)
                if not self._net:
                    # 本轮没向后端发请求（轮询间隔未到）：沿用上一次的判定，
                    # 但兜底计时仍在走，到点就拉起中继
                    self._maybe_start_relay()
                    self._stop.wait(TICK)
                    continue
                if self._unreachable_since:
                    self.log("云同步：官网后端已恢复")
                self._unreachable_since = 0.0
                # 官网后端没有绑定手机（例如手机只配了 Gitee 通道）时，中继必须继续跑，
                # 否则手机端会一直收不到数据，界面却只显示官网后端在线
                relay_cfg = cloud_relay.config()
                keep_relay = (not self._phones) and relay_cfg["enabled"] \
                    and bool(relay_cfg["token"])
                if self._relay_running and not keep_relay:
                    cloud_relay.stop()
                    self._relay_running = False
                    self.log("云同步：已切回官网后端，Gitee 中继已停用")
                elif not self._relay_running and keep_relay:
                    self.log("云同步：官网后端暂无绑定手机，保留 Gitee 中继给已配对设备")
                    cloud_relay.start(self.log)
                    self._relay_running = True
                self._set_status(enabled=True, reachable=True,
                                 mode="dual" if self._relay_running else "api",
                                 base=self._active_base or cfg["base"],
                                 device_id=cfg["device_id"])
            except ApiUnreachable as e:
                self._fallback_to_relay(cfg, str(e))
            except ApiError as e:
                if "未授权" in str(e) or e.code == 401:
                    # 后端不认识本机（清库/换站点），重新注册一次
                    forget_binding()
                    self.log("云同步：设备凭据失效，已重新注册")
                # 5xx / 响应异常说明后端本身有问题，和“不可达”一样走 Gitee 兜底，
                # 否则手机端会一直收不到数据，界面却只显示官网报错
                if e.code >= 500 or e.code == 0:
                    self._fallback_to_relay(cfg, str(e))
                else:
                    self._set_status(enabled=True, reachable=True,
                                     last_error=str(e),
                                     base=self._active_base or cfg["base"])
            except Exception as e:                   # pragma: no cover
                self._set_status(last_error=f"{type(e).__name__}: {e}",
                                 base=self._active_base or cfg["base"])
            self._stop.wait(TICK)

    def _fallback_to_relay(self, cfg: dict, err_text: str):
        """官网后端不可用：稳住状态并拉起 Gitee 中继兜底。"""
        if not self._unreachable_since:
            self._unreachable_since = time.time()
            self.log(f"云同步：官网后端不可用（{err_text}）")
        self._set_status(enabled=True, reachable=False,
                         last_error=err_text,
                         base=self._active_base or cfg["base"])
        self._maybe_start_relay()

    def _maybe_start_relay(self):
        """后端持续不可用超过阈值后，拉起 Gitee 中继（只拉一次）。"""
        if self._relay_running or not self._unreachable_since:
            return
        if time.time() - self._unreachable_since < RELAY_FALLBACK_AFTER:
            return
        self.log("云同步：改用 Gitee 中继兜底")
        cloud_relay.start(self.log)
        self._relay_running = True
        self._set_status(mode="gitee")

    def _switch_base(self, primary: str, base: str):
        """记录实际可用的域名：主域恢复或降级到兜底时各打一条日志。"""
        self._active_base = base
        if base == primary:
            if self._fallback_since:
                self.log("云同步：主域已恢复")
            self._fallback_since = 0.0
            self._primary_retry_at = 0.0
        else:
            if not self._fallback_since:
                self.log(f"云同步：主域不可用，已切到兜底 {base}")
            self._fallback_since = self._fallback_since or time.time()
            self._primary_retry_at = time.time() + PRIMARY_RETRY_GAP

    def _api(self, cfg: dict, method: str, path: str, payload=None,
             device=None, timeout: float = 6.0):
        """主域优先、旧域兜底；成功后把实际域名记进状态。"""
        primary = str(cfg.get("base") or BASE_PRIMARY).rstrip("/")
        if (self._active_base and self._active_base != primary
                and self._primary_retry_at
                and time.time() >= self._primary_retry_at):
            self._active_base = ""
        data, base = _call_api(cfg, method, path, payload, device=device,
                               timeout=timeout, active=self._active_base)
        if base != self._active_base:
            self._switch_base(primary, base)
        return data

    def _sync(self, cfg: dict):
        self._net = False
        if not (cfg["device_id"] and cfg["secret"]):
            self._net = True
            data = self._api(cfg, "POST", "/api/register",
                             {"kind": "pc", "name": cfg["name"]})
            save_config(device_id=data["deviceId"], secret=data["secret"])
            self.log("云同步：电脑端已注册到官网后端")
            return

        if not cfg["priv"]:
            save_config(priv=format(secrets.randbits(256) | 1, "x"))
            return

        self._priv = int(cfg["priv"], 16)
        device = {"device_id": cfg["device_id"], "secret": cfg["secret"]}
        now = time.time()

        # 0) 公布本机公钥：手机端输入电脑 ID 主动订阅时要用它解密
        if now - self._last_pub >= 120:
            self._last_pub = now
            self._net = True
            self._api(cfg, "POST", f'/api/pc/{cfg["device_id"]}/pub',
                      {"pub": format(_public_value(self._priv), "x")},
                      device=device)
        # 0.5) 班级注册：拿到 6 位班级 ID，并把学生名单上传（家长端选人用）
        if now - self._last_class >= 30:
            self._last_class = now
            self._net = True
            try:
                roster = [
                    {"sid": str(r.get("sid") or ""), "name": str(r.get("name") or "")}
                    for r in lan_server.roster_rows()
                ]
            except Exception:
                roster = []
            class_digest = _digest({"students": roster, "name": lan_server.class_name()})
            try:
                if not self._class.get("classId"):
                    data = self._api(cfg, "POST", "/api/class/register",
                                 {"name": lan_server.class_name(),
                                  "students": roster}, device=device)
                    self._class = {
                        "classId": str(data.get("classId") or ""),
                        "className": str(data.get("className") or ""),
                    }
                    self._roster_digest = class_digest
                    self._set_status(class_id=self._class["classId"],
                                     class_name=self._class["className"])
                elif class_digest != self._roster_digest:
                    self._api(cfg, "PUT", "/api/class/roster",
                          {"className": lan_server.class_name(),
                           "students": roster}, device=device)
                    self._roster_digest = class_digest
            except ApiError as e:
                self._set_status(last_error=f"班级注册失败: {e}")

        # 1) 已订阅手机列表：决定给谁加密上传
        if now - self._last_phones >= PHONES_REFRESH_GAP:
            self._last_phones = now
            self._net = True
            data = self._api(cfg, "GET", f'/api/pc/{cfg["device_id"]}/phones',
                         device=device)
            self._reset_phone = str(data.get("resetPhoneId") or "")
            phones = {}
            for item in data.get("phones", []):
                pub = str(item.get("pub") or "")
                if pub:
                    phones[item["phoneId"]] = item
            self._phones = phones
            self._members = {
                str(m.get("phoneId")): m for m in (data.get("members") or [])
                if m.get("phoneId")
            }
            cls = data.get("class") or {}
            if cls.get("classId"):
                self._class = {
                    "classId": str(cls.get("classId") or ""),
                    "className": str(cls.get("className") or ""),
                }
            parents = data.get("parents") or []
            # 把班级 ID 与家长密钥哈希交给局域网服务：家长在教室内也能直连
            lan_server.set_parent_context(
                str(cls.get("classId") or ""),
                str(cls.get("className") or ""),
                parents,
            )
            self._keys = {}
            for phone_id, item in phones.items():
                try:
                    peer = int(item["pub"], 16)
                except ValueError:
                    continue
                self._keys[phone_id] = _aes_key(_shared_secret(self._priv, peer))
            self._set_status(
                paired=bool(phones), phones=len(phones),
                class_id=self._class.get("classId") or "",
                class_name=self._class.get("className") or "",
                teachers=sum(1 for m in self._members.values()
                             if (m.get("memberRole") or "") in ("head", "teacher")),
                parents=len(parents),
            )

        # 2) 变化且距上次上传 ≥10 秒才写；审批变化时立即上传
        if not self._keys:
            return
        snap = lan_server.snapshot()
        digest = _digest(snap)
        appr_key = json.dumps(snap.get("approvals") or [],
                              sort_keys=True, ensure_ascii=False)
        urgent = appr_key != self._last_approvals
        if urgent or now - self._last_publish >= PUBLISH_MIN_GAP:
            text = json.dumps(snap, ensure_ascii=False)
            uploaded = False
            parent_cache = {}
            for phone_id, key in self._keys.items():
                member = self._members.get(phone_id) or {}
                if (member.get("memberRole") or "") == "parent":
                    # 家长只拿到自己孩子与小组的数据（课表 + 积分 + 卫生 + 排名）
                    sid = str(member.get("sid") or "")
                    cached = parent_cache.get(sid)
                    if cached is None:
                        try:
                            parent_snap = lan_server.parent_snapshot(sid)
                        except Exception:
                            parent_snap = {
                                "type": "snapshot", "parent_view": True,
                                "class_name": lan_server.class_name(),
                                "student": {"sid": sid},
                            }
                        cached = (json.dumps(parent_snap, ensure_ascii=False),
                                  _digest(parent_snap))
                        parent_cache[sid] = cached
                    payload_text, payload_digest = cached
                else:
                    payload_text, payload_digest = text, digest
                if self._publish_digest.get(phone_id) == payload_digest:
                    continue
                cipher = encrypt_text(key, payload_text)
                self._net = True
                self._api(cfg, "PUT",
                          f'/api/pc/{cfg["device_id"]}/snapshot/{phone_id}',
                      {"cipher": cipher, "version": VERSION}, device=device)
                self._publish_digest[phone_id] = payload_digest
                uploaded = True
            if uploaded:
                self._last_publish = now
                self._last_approvals = appr_key
                self._set_status(uploaded_at=now, last_error="")

        # 3) 手机端的确认结果
        if now - self._last_actions >= ACTIONS_POLL_GAP:
            self._last_actions = now
            self._net = True
            data = self._api(cfg, "GET", f'/api/pc/{cfg["device_id"]}/actions',
                         device=device)
            applied = 0
            homework_added = 0
            for act in data.get("actions", []):
                key = self._keys.get(act.get("phoneId"))
                if key is not None:
                    try:
                        payload = json.loads(decrypt_text(key, act.get("cipher", "")))
                        # 只有“重置密钥确认设备”发来的确认才生效；
                        # 其他手机即使订阅了数据，也不能确认密钥重置
                        is_reset_device = (bool(self._reset_phone)
                                           and act.get("phoneId") == self._reset_phone)
                        for item in payload.get("decisions", []):
                            if not is_reset_device:
                                continue
                            if lan_server.decide_approval(
                                    str(item.get("id", "")),
                                    bool(item.get("approve"))):
                                applied += 1
                        for item in payload.get("homework", []) or []:
                            if not isinstance(item, dict):
                                continue
                            # 3.0.0：普通老师只能布置自己学科；班主任与旧版设备不受限
                            member = self._members.get(act.get("phoneId")) or {}
                            limit = ""
                            if (member.get("memberRole") or "") == "teacher":
                                limit = str(member.get("subject") or "").strip()
                            subject = str(item.get("subject") or "").strip()
                            if limit and subject != limit:
                                self.log(
                                    f"云同步：拒绝「{member.get('name') or '老师'}」"
                                    f"布置「{subject or '未填科目'}」（本人学科：{limit}）")
                                continue
                            ok, _msg, _row = homework.add_homework(
                                str(item.get("date") or ""),
                                str(item.get("subject") or ""),
                                str(item.get("content") or ""),
                                item.get("images") or [],
                                source="phone",
                                author=str(item.get("author") or "手机端"),
                            )
                            if ok:
                                homework_added += 1
                    except Exception as e:
                        self._set_status(last_error=f"手机端消息无法解析: {e}")
                self._api(cfg, "DELETE",
                          f'/api/pc/{cfg["device_id"]}/actions/{act["id"]}',
                      device=device)
            if applied:
                self.log(f"云同步：已应用手机确认 {applied} 条")
            if homework_added:
                self.log(f"云同步：收到作业 {homework_added} 条")

    def _set_status(self, **kwargs):
        with _lock:
            self._status.update(kwargs)
            snapshot = dict(self._status)
        now = time.time()
        if snapshot == self._written and now - self._written_at < 10.0:
            return
        try:
            _save_json(STATUS_FILE, {**snapshot, "ts": now})
        except OSError:
            return
        self._written = snapshot
        self._written_at = now


# ===================== 模块级接口 =====================
def start(log=print):
    global _service
    with _lock:
        if _service is None:
            _service = CloudApiService(log)
        _service.start()
    return _service


def stop():
    global _service
    with _lock:
        svc, _service = _service, None
    if svc:
        svc.stop()


_DEFAULT_STATUS = {
    "enabled": False, "reachable": False, "paired": False,
    "device_id": "", "base": "", "phones": 0,
    "class_id": "", "class_name": "", "teachers": 0, "parents": 0,
    "uploaded_at": 0.0, "last_error": "", "mode": "api",
}


def status() -> dict:
    with _lock:
        svc = _service
    if svc is not None:
        return svc.status()
    data = _load_json(STATUS_FILE, {}) or {}
    if isinstance(data, dict) and time.time() - float(data.get("ts") or 0) < 30:
        return {k: data.get(k, v) for k, v in _DEFAULT_STATUS.items()}
    return dict(_DEFAULT_STATUS)


def forget_binding():
    """重新注册设备：只清设备凭据，保留密钥对。

    以前连 priv 一起清，导致每次重新注册都换一套密钥、手机端全部失配。
    """
    save_config(device_id="", secret="")


# ===================== 设置界面用 =====================
def list_phones() -> list:
    """读当前已绑定手机（主界面进程直接调后端，后台不在也能看）。"""
    cfg = config()
    if not (cfg["device_id"] and cfg["secret"]):
        return []
    data = _call_api(cfg, "GET", f'/api/pc/{cfg["device_id"]}/phones',
                     device=cfg, timeout=5.0)[0]
    return data.get("phones", [])


def revoke_phone(phone_id: str):
    cfg = config()
    if not (cfg["device_id"] and cfg["secret"]):
        return
    _call_api(cfg, "DELETE", f'/api/pc/{cfg["device_id"]}/phones/{phone_id}',
              device=cfg, timeout=5.0)
