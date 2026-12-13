"""局域网直连服务：把课表、积分、卫生数据实时发给手机端。

设计目标：
- 只用标准库（http.server / socket），不引入 Web 框架，打包后无需额外依赖
- 手机与电脑连同一个 Wi-Fi，直接访问 http://<电脑IP>:8765 即可，不经过任何云服务
- 数据变化（打分、扣分、调课、上下课状态切换）时，通过 SSE 主动推送给手机

接口：
    GET /                 浏览器可读的接口说明页
    GET /api/ping         健康检查（手机用来发现电脑）
    GET /api/snapshot     完整数据快照（课表 + 状态 + 积分 + 卫生）
    GET /api/state        当前课节状态与倒计时
    GET /api/schedule     本周课表
    GET /api/scores       小组积分榜与记录
    GET /api/hygiene      卫生扣分统计与记录
    GET /api/events       SSE 实时推送（默认事件：snapshot，另有 heartbeat）

数据都是只读的，手机端不需要密码；请只在可信的教室局域网内开启。
"""

import ipaddress
import json
import os
import queue
import socket
import sys
import threading
import time
from datetime import datetime, time as dt_time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import schedule_core as schedule
import score_records as store
import homework
from version import VERSION

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent.resolve()
else:
    APP_DIR = Path(__file__).parent.resolve()

DEFAULT_PORT = 8765
HEARTBEAT_SECONDS = 12

# 参与“数据变化”判断的文件：任何一个被改写都会触发一次推送
WATCH_FILES = [
    APP_DIR / "class_data.txt",
    APP_DIR / "student_data.txt",
    APP_DIR / "group_data.txt",
    APP_DIR / "hygiene_data.txt",
    APP_DIR / "overrides.json",
    APP_DIR / "disabled_ranges.json",
    APP_DIR / "settings.json",
    APP_DIR / "homework_data.json",
]

_server: ThreadingHTTPServer | None = None
_server_port = DEFAULT_PORT
_server_lock = threading.Lock()
_watch_started = False

_subscribers: set = set()
_subscribers_lock = threading.Lock()

# ===================== 局域网设备授权 =====================
# 校园网里可能有几百台设备，直接用 IP 无法区分谁是谁。
# 手机首次连接必须输入电脑 ID，经电脑端确认一次后写入白名单，
# 之后所有请求都带 X-Device-Id，未授权的设备一律 403，也不会建立 SSE 长连接。
LAN_DEVICES_FILE = APP_DIR / "lan_devices.json"
PAIR_TTL = 180                      # 配对请求有效期（秒）
PUBLIC_PATHS = {"/", "/index.html", "/api/ping"}

# ===================== 3.0.0 家长端（局域网） =====================
# 家长账号由班主任在云端注册，电脑端同步到本地（只存密钥哈希），
# 家长在教室局域网内用「班级 ID + 学生 + 密钥」登录，只拿到自己孩子的数据。
PARENT_FILE = APP_DIR / "parent_accounts.json"
PARENT_TOKEN_TTL = 12 * 3600
PARENT_TOKEN_GRACE = 30             # 登录失败也要等这么久，防暴力猜密钥

_parent_lock = threading.RLock()
_parent_accounts: list = []         # [{accountId, sid, studentName, keyHash}]
_parent_class = {"classId": "", "className": ""}


def _load_parent_state():
    global _parent_accounts, _parent_class
    try:
        data = json.loads(PARENT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    accounts = data.get("accounts")
    _parent_accounts = [a for a in accounts if isinstance(a, dict)] if isinstance(accounts, list) else []
    cls = data.get("class")
    if isinstance(cls, dict):
        _parent_class = {
            "classId": str(cls.get("classId") or ""),
            "className": str(cls.get("className") or ""),
        }


def _save_parent_state():
    try:
        PARENT_FILE.write_text(json.dumps({
            "accounts": _parent_accounts,
            "class": _parent_class,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


_load_parent_state()


def set_parent_context(class_id: str, class_name: str, accounts: list):
    """云同步把班级 ID 与家长账号哈希推给局域网服务；有变化才写盘。"""
    global _parent_accounts, _parent_class
    clean = []
    for item in accounts or []:
        if not isinstance(item, dict):
            continue
        account_id = str(item.get("accountId") or "").strip()
        sid = str(item.get("sid") or "").strip()
        key_hash = str(item.get("keyHash") or "").strip()
        if not (account_id and sid and key_hash):
            continue
        clean.append({
            "accountId": account_id,
            "sid": sid,
            "studentName": str(item.get("studentName") or ""),
            "keyHash": key_hash,
        })
    cls = {"classId": str(class_id or ""), "className": str(class_name or "")}
    with _parent_lock:
        if clean == _parent_accounts and cls == _parent_class:
            return
        _parent_accounts = clean
        _parent_class = cls
        _save_parent_state()


def parent_class_info() -> dict:
    with _parent_lock:
        return dict(_parent_class)


def class_name() -> str:
    return _class_name()


def roster_rows() -> list:
    """当前班级名单（学号 / 姓名 / 小组），云同步注册班级时上传。"""
    return _student_rows(_class_name())


def parent_students(class_id: str) -> list:
    with _parent_lock:
        expected = (_parent_class.get("classId") or "").upper()
    if not expected or class_id.strip().upper() != expected:
        return []
    return [{"sid": row["sid"], "name": row["name"]}
            for row in _student_rows(_class_name())]


_parent_tokens: dict = {}
_parent_fail_at = 0.0


def parent_login(class_id: str, sid: str, key: str) -> dict:
    """校验班级 ID + 学生 + 密钥；成功返回一次性 token。"""
    global _parent_fail_at
    import hashlib

    with _parent_lock:
        expected = (_parent_class.get("classId") or "").upper()
        accounts = list(_parent_accounts)
    if not expected:
        return {"ok": False, "error": "电脑还没有同步班级，请先联网"}
    if class_id.strip().upper() != expected:
        return {"ok": False, "error": "班级 ID 不正确"}

    normalized = "".join(ch for ch in str(key or "").upper() if ch.isalnum())
    if not normalized:
        return {"ok": False, "error": "请输入密钥"}
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    for account in accounts:
        if account.get("sid") != sid:
            continue
        if str(account.get("keyHash") or "") == digest:
            token = os.urandom(18).hex()
            with _parent_lock:
                now = time.time()
                for old, info in list(_parent_tokens.items()):
                    if info.get("expires", 0) < now:
                        _parent_tokens.pop(old, None)
                _parent_tokens[token] = {
                    "sid": sid,
                    "accountId": account.get("accountId") or "",
                    "studentName": account.get("studentName") or "",
                    "expires": now + PARENT_TOKEN_TTL,
                }
            return {"ok": True, "token": token,
                    "classId": expected,
                    "className": _parent_class.get("className") or "",
                    "sid": sid,
                    "studentName": account.get("studentName") or ""}

    _parent_fail_at = time.time()
    time.sleep(0.15)
    return {"ok": False, "error": "学生或密钥不正确"}


def parent_token_info(token: str) -> dict | None:
    token = str(token or "").strip()
    if not token:
        return None
    with _parent_lock:
        info = _parent_tokens.get(token)
        if not info:
            return None
        if info.get("expires", 0) < time.time():
            _parent_tokens.pop(token, None)
            return None
        return dict(info)


def parent_snapshot(sid: str) -> dict:
    """家长只看：自己孩子 + 所属小组的积分、卫生、排名，以及班级课程表。"""
    full = snapshot()
    cls = full.get("class_name", "")
    students = full.get("students") or []
    me = next((s for s in students if str(s.get("sid")) == str(sid)), None)
    if me is None:
        me = {"sid": str(sid), "name": "", "group": "", "total": 0}
    name = me.get("name") or ""
    group = me.get("group") or ""

    groups = full.get("groups") or []
    ranked = sorted(groups, key=lambda g: -g.get("total", 0))
    group_rank = 0
    own_group = None
    for index, g in enumerate(ranked, start=1):
        if g.get("name") == group:
            group_rank = index
            own_group = {
                "name": g.get("name", ""),
                "total": g.get("total", 0),
                "rank": index,
                "leader": g.get("leader", ""),
                "members": g.get("members") or [],
                "records": g.get("records") or [],
            }
    # 隐私：其他小组的积分、组长和排名一律不下发，只保留自己小组
    group_rows = []
    if own_group:
        group_rows = [{
            "name": own_group["name"],
            "total": own_group["total"],
            "rank": own_group["rank"],
            "leader": own_group["leader"],
        }]

    hygiene = full.get("hygiene") or {}
    hy_records = [
        r for r in (hygiene.get("records") or [])
        if r.get("group") == group or (name and r.get("member") == name)
    ]
    hy_by_reason: dict[str, int] = {}
    for rec in hy_records:
        key = rec.get("reason") or "未填写"
        hy_by_reason[key] = hy_by_reason.get(key, 0) + 1
    hy_pairs = [
        [str(pair[0]), int(pair[1])]
        for pair in (hygiene.get("by_group") or [])
        if isinstance(pair, (list, tuple)) and len(pair) >= 2
    ]
    # 卫生排名：扣分从少到多，第 1 名扣分最少；只下发自己小组的那一条
    hy_rank = 0
    for index, pair in enumerate(sorted(hy_pairs, key=lambda kv: kv[1]), start=1):
        if pair[0] == group:
            hy_rank = index
            break
    hy_by_group = [pair for pair in hy_pairs if pair[0] == group]

    my_records = []
    if own_group:
        my_records = [r for r in own_group.get("records", [])
                      if name and r.get("member") == name][:60]

    return {
        "type": "snapshot",
        "app": "class-schedule",
        "parent_view": True,
        "version": full.get("version", ""),
        "class_name": cls,
        "server_time": full.get("server_time", ""),
        "epoch_ms": full.get("epoch_ms", 0),
        "state": full.get("state", {}),
        "reset_hint": full.get("reset_hint", ""),
        "periods": full.get("periods", []),
        "extra_slots": full.get("extra_slots", []),
        "schedule": full.get("schedule", []),
        "extra_schedule": full.get("extra_schedule", []),
        "student": {
            "sid": str(sid),
            "name": name,
            "group": group,
            "group_rank": group_rank,
            "total": me.get("total", 0),
            "records": my_records,
        },
        "groups": group_rows,
        "group": own_group,
        "hygiene": {
            "total_records": len(hy_records),
            "total_deduct": sum(abs(int(r.get("score") or 0)) for r in hy_records),
            "by_group": hy_by_group,
            "group_rank": hy_rank,
            "by_reason": sorted(hy_by_reason.items(), key=lambda kv: -kv[1]),
            "records": hy_records[:100],
        },
        "homework": {},
    }

_devices_lock = threading.RLock()
_pairs: dict = {}
_pair_seq = 0


def _load_devices() -> dict:
    try:
        data = json.loads(LAN_DEVICES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_devices(data: dict):
    LAN_DEVICES_FILE.parent.mkdir(parents=True, exist_ok=True)
    LAN_DEVICES_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                encoding="utf-8")


def lan_pc_id() -> str:
    """给手机输入的“电脑 ID”：优先用云同步设备 ID，没有则用主机名。"""
    try:
        import cloud_api
        did = str((cloud_api.config() or {}).get("device_id") or "").strip()
        if did:
            return did
    except Exception:
        pass
    return "LAN-" + (socket.gethostname() or "PC")


def authorized_devices() -> list:
    with _devices_lock:
        data = _load_devices()
    return [dict(device_id=k, **v) for k, v in data.items()]


def is_authorized(device_id: str) -> bool:
    device_id = str(device_id or "").strip().lower()
    if not device_id:
        return False
    with _devices_lock:
        return device_id in _load_devices()


def touch_device(device_id: str):
    device_id = str(device_id or "").strip().lower()
    if not device_id:
        return
    with _devices_lock:
        data = _load_devices()
        if device_id in data:
            data[device_id]["last_seen"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _save_devices(data)


def authorize_device(device_id: str, name: str = "", ip: str = "") -> dict:
    device_id = str(device_id or "").strip().lower()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _devices_lock:
        data = _load_devices()
        item = data.get(device_id) or {"added_at": now}
        item["name"] = name or item.get("name") or ""
        item["ip"] = ip or item.get("ip") or ""
        item["last_seen"] = now
        data[device_id] = item
        _save_devices(data)
    return dict(device_id=device_id, **item)


def remove_device(device_id: str) -> bool:
    device_id = str(device_id or "").strip().lower()
    with _devices_lock:
        data = _load_devices()
        if device_id not in data:
            return False
        data.pop(device_id, None)
        _save_devices(data)
    return True


def _cleanup_pairs():
    now = time.time()
    with _devices_lock:
        for rid, item in list(_pairs.items()):
            if item["status"] == "pending" and now - item["created"] > PAIR_TTL:
                item["status"] = "expired"
            if now - item["created"] > PAIR_TTL * 5:
                _pairs.pop(rid, None)


def submit_pair(device_id: str, name: str, ip: str) -> dict:
    """登记一次配对请求；同一设备已有待确认请求时复用。"""
    global _pair_seq
    device_id = str(device_id or "").strip().lower()
    _cleanup_pairs()
    with _devices_lock:
        for rid, item in _pairs.items():
            if item["device_id"] == device_id and item["status"] == "pending":
                return {"id": rid, "status": "pending"}
        _pair_seq += 1
        rid = f"{int(time.time())}-{_pair_seq}"
        _pairs[rid] = {"id": rid, "device_id": device_id, "name": name,
                       "ip": ip, "created": time.time(), "status": "pending"}
        return {"id": rid, "status": "pending"}


def pending_pairs() -> list:
    _cleanup_pairs()
    with _devices_lock:
        return [{"id": it["id"], "device_id": it["device_id"], "name": it["name"],
                 "ip": it["ip"]}
                for it in _pairs.values() if it["status"] == "pending"]


def pair_status(rid: str) -> dict:
    _cleanup_pairs()
    with _devices_lock:
        item = _pairs.get(rid)
        if not item:
            return {"status": "missing", "device_id": ""}
        return {"status": item["status"], "device_id": item["device_id"]}


def decide_pair(rid: str, approve: bool) -> bool:
    _cleanup_pairs()
    with _devices_lock:
        item = _pairs.get(rid)
        if not item or item["status"] != "pending":
            return False
        item["status"] = "approved" if approve else "denied"
        device_id, name, ip = item["device_id"], item["name"], item["ip"]
    if approve:
        authorize_device(device_id, name, ip)
    return True


# ===================== 手机端确认（重置密钥授权） =====================
# 密钥重置不再仅凭“知道教师手机号”即可完成，必须由手机 App 点击“同意”。
APPROVAL_TTL = 120          # 请求有效期（秒）
_approvals: dict = {}
_approval_lock = threading.RLock()
_approval_seq = 0


def _cleanup_approvals():
    now = time.time()
    with _approval_lock:
        for rid, item in list(_approvals.items()):
            if item["status"] == "pending" and now - item["created"] > APPROVAL_TTL:
                item["status"] = "expired"
            if now - item["created"] > APPROVAL_TTL * 5:
                _approvals.pop(rid, None)


def submit_approval(kind: str, title: str, detail: str = "") -> dict:
    global _approval_seq
    _cleanup_approvals()
    with _approval_lock:
        _approval_seq += 1
        rid = f"{int(time.time())}-{_approval_seq}"
        _approvals[rid] = {
            "id": rid, "kind": kind, "title": title, "detail": detail,
            "created": time.time(), "status": "pending",
        }
    return {"id": rid, "expires_in": APPROVAL_TTL}


def pending_approvals() -> list:
    _cleanup_approvals()
    with _approval_lock:
        return [{"id": it["id"], "kind": it["kind"], "title": it["title"],
                 "detail": it["detail"]}
                for it in _approvals.values() if it["status"] == "pending"]


def decide_approval(rid: str, approve: bool) -> bool:
    _cleanup_approvals()
    with _approval_lock:
        item = _approvals.get(rid)
        if not item or item["status"] != "pending":
            return False
        item["status"] = "approved" if approve else "rejected"
        return True


def approval_status(rid: str) -> str:
    _cleanup_approvals()
    with _approval_lock:
        item = _approvals.get(rid)
        return item["status"] if item else "missing"


# ===================== 基础工具 =====================
def _load_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def configured_port() -> int:
    """端口可在 settings.json 里用 lan_port 覆盖。"""
    data = _load_json(APP_DIR / "settings.json", {})
    try:
        port = int((data or {}).get("lan_port", DEFAULT_PORT))
        if 1024 <= port <= 65535:
            return port
    except (TypeError, ValueError, AttributeError):
        pass
    return DEFAULT_PORT


def lan_ip() -> str:
    """本机在局域网中的 IPv4 地址。UDP connect 只用于选路，不会真的发包。"""
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("223.5.5.5", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def base_url() -> str:
    port = _server_port if _server is not None else configured_port()
    return f"http://{lan_ip()}:{port}"


def status() -> dict:
    return {
        "running": _server is not None,
        "ip": lan_ip(),
        "port": _server_port,
        "url": base_url(),
        "clients": len(_subscribers),
    }


# ===================== 数据组装 =====================
def _class_name() -> str:
    classes = _load_json(APP_DIR / "class_data.txt", [])
    if isinstance(classes, list):
        for name in classes:
            if isinstance(name, str) and name.strip():
                return name.strip()
    return store.default_class()


def _clock(value) -> str | None:
    """把 datetime / time 统一成 HH:MM。"""
    if isinstance(value, datetime):
        return value.strftime("%H:%M")
    if isinstance(value, dt_time):
        return value.strftime("%H:%M")
    return None


def _short_time(value) -> str:
    """'2026-11-16 08:12:34' → '11-16 08:12'；解析失败时原样返回。"""
    text = str(value or "")
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").strftime("%m-%d %H:%M")
    except ValueError:
        return text


def _state_view(info: dict) -> dict:
    now = datetime.now()
    seconds_to_end = None
    if info.get("state") == "in_class" and info.get("current_end"):
        end_dt = datetime.combine(now.date(), info["current_end"])
        seconds_to_end = max(0, int((end_dt - now).total_seconds()))

    return {
        "state": info.get("state", ""),
        "weekday": schedule.WEEKDAY_NAMES[info["day"]] if info.get("day", -1) >= 0 else "周末",
        "day": info.get("day", -1),
        "current_period": info.get("current_period"),
        "current_name": info.get("current_name", ""),
        "current_subject": info.get("current_subject", ""),
        "current_start": _clock(info.get("current_start")),
        "current_end": _clock(info.get("current_end")),
        "seconds_to_current_end": seconds_to_end,
        "next_period": info.get("next_period"),
        "next_name": info.get("next_name", ""),
        "next_subject": info.get("next_subject", ""),
        "next_start": _clock(info.get("next_start")),
        "next_end": _clock(info.get("next_end")),
        "seconds_to_next": int(info.get("seconds_to_next", 0) or 0),
        "is_counting": bool(info.get("is_counting")),
        "is_prebell": bool(info.get("is_prebell")),
        "seconds_to_prebell": int(info.get("seconds_to_prebell", 0) or 0),
        "disabled": bool(info.get("disabled")),
        "disabled_note": info.get("disabled_note", ""),
        "school_end": _clock(info.get("school_end")),
        "server_epoch_ms": int(now.timestamp() * 1000),
        "server_time": now.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _schedule_view() -> dict:
    overrides = schedule.get_all_overrides()
    periods = [
        {"id": pid, "name": f"第{pid}节",
         "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M")}
        for pid, (start, end) in sorted(schedule.PERIODS.items())
    ]

    cells = []
    for day in sorted(schedule.DEFAULT_SCHEDULE):
        for pid in sorted(schedule.DEFAULT_SCHEDULE[day]):
            subject = overrides.get(f"{day}-{pid}") or schedule.DEFAULT_SCHEDULE[day][pid]
            cells.append({
                "day_index": day, "period_id": pid,
                "subject": subject, "classroom": "",
            })

    extra_slots = [
        {"id": 99, "name": schedule.PRACTICE_NAME,
         "start": schedule.PRACTICE_START.strftime("%H:%M"),
         "end": schedule.PRACTICE_END.strftime("%H:%M")},
        {"id": 100, "name": schedule.EVENING_NAME,
         "start": schedule.EVENING_START.strftime("%H:%M"),
         "end": schedule.EVENING_END.strftime("%H:%M")},
    ]
    extra_cells = []
    for day in range(5):
        extra_cells.append({
            "day_index": day, "period_id": 99,
            "subject": schedule.PRACTICE_SUBJECTS.get(day, "小练"),
            "classroom": "",
        })
        extra_cells.append({
            "day_index": day, "period_id": 100,
            "subject": schedule.EVENING_NAME, "classroom": "",
        })

    return {
        "periods": periods,
        "extra_slots": extra_slots,
        "schedule": cells,
        "extra_schedule": extra_cells,
    }


def _group_scores(cls: str) -> list:
    students = store.load_students()
    groups = store.load_groups()
    stu = students.get(cls, {}) if isinstance(students, dict) else {}
    group_map = groups.get(cls, {}) if isinstance(groups, dict) else {}
    if not isinstance(stu, dict):
        stu = {}
    if not isinstance(group_map, dict):
        group_map = {}

    rows = []
    for gname, group in group_map.items():
        if not isinstance(group, dict):
            continue
        members = [sid for sid in group.get("members", []) if sid in stu]
        records = []
        member_rows = []
        for sid in members:
            info = stu.get(sid) or {}
            if not isinstance(info, dict):
                info = {}
            member_rows.append({
                "sid": sid,
                "name": info.get("name", ""),
                "total": store.student_total(info),
                "leader": sid == group.get("leader"),
            })
            for rec in info.get("records", []):
                if not isinstance(rec, dict):
                    continue
                records.append({
                    "time": _short_time(rec.get("time", "")),
                    "reason": rec.get("reason", ""),
                    "delta": store.record_delta(rec),
                    "member": info.get("name", ""),
                })
        records.sort(key=lambda item: item["time"], reverse=True)

        leader_sid = group.get("leader") or ""
        leader = (stu.get(leader_sid) or {}).get("name") or leader_sid
        rows.append({
            "name": gname,
            "leader": leader,
            "total": store.group_total(group, stu),
            "records": records[:50],
            "members": member_rows,
        })

    rows.sort(key=lambda row: -row["total"])
    return rows


def _group_names(cls: str) -> list:
    groups = store.load_groups()
    block = groups.get(cls, {}) if isinstance(groups, dict) else {}
    return list(block) if isinstance(block, dict) else []


def _student_rows(cls: str) -> list:
    """学生名单（学号 / 姓名 / 小组 / 当前积分），供手机端导出。"""
    students = store.load_students()
    groups = store.load_groups()
    stu = students.get(cls, {}) if isinstance(students, dict) else {}
    group_map = groups.get(cls, {}) if isinstance(groups, dict) else {}
    if not isinstance(stu, dict):
        stu = {}
    if not isinstance(group_map, dict):
        group_map = {}
    group_of = store.student_group_map(group_map, stu)

    rows = []
    for sid, info in stu.items():
        if not isinstance(info, dict):
            info = {}
        rows.append({
            "sid": str(sid),
            "name": str(info.get("name", "") or ""),
            "group": str(group_of.get(sid, "") or ""),
            "total": store.student_total(info),
        })
    rows.sort(key=lambda row: (row["group"], row["sid"]))
    return rows


def _hygiene_view(cls: str) -> dict:
    data = store.load_hygiene()
    block = data.get(cls, {}) if isinstance(data, dict) else {}
    raw = block.get("records", []) if isinstance(block, dict) else []

    by_group = {name: 0 for name in _group_names(cls)}
    by_reason: dict[str, int] = {}
    records = []
    total = 0

    for rec in raw:
        if not isinstance(rec, dict):
            continue
        score = abs(store.as_number(rec.get("score", 0) or 0))
        gname = rec.get("group") or "未分组"
        reason = rec.get("reason") or "未填写"
        by_group[gname] = by_group.get(gname, 0) + score
        by_reason[reason] = by_reason.get(reason, 0) + 1
        total += score
        records.append({
            "group": gname,
            "member": rec.get("name", ""),
            "reason": reason,
            "score": score,
            "time": _short_time(rec.get("time", "")),
            "date": rec.get("date", ""),
            "by": rec.get("by", "") or "未记录",
            "by_sid": rec.get("by_sid", ""),
        })

    records.sort(key=lambda item: item["time"], reverse=True)
    return {
        "total_records": len(records),
        "total_deduct": total,
        "by_group": sorted(by_group.items(), key=lambda kv: -kv[1]),
        "by_reason": sorted(by_reason.items(), key=lambda kv: -kv[1]),
        "records": records[:300],
    }


def snapshot() -> dict:
    now = datetime.now()
    cls = _class_name()
    current = schedule.find_current_period(now)
    return {
        "type": "snapshot",
        "app": "class-schedule",
        "version": VERSION,
        "class_name": cls,
        "server_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch_ms": int(now.timestamp() * 1000),
        "state": _state_view(current),
        "reset_hint": store.next_reset_text(now),
        **_schedule_view(),
        "students": _student_rows(cls),
        "groups": _group_scores(cls),
        "hygiene": _hygiene_view(cls),
        "approvals": pending_approvals(),
        "homework": homework.snapshot_view(),
    }


# ===================== 实时推送 =====================
def _fingerprint():
    info = schedule.find_current_period()
    state_key = (
        info.get("state"), info.get("current_period"), info.get("next_period"),
        bool(info.get("is_counting")), bool(info.get("is_prebell")),
        bool(info.get("disabled")),
    )
    stamps = []
    for path in WATCH_FILES:
        try:
            stat = path.stat()
            stamps.append((path.name, stat.st_mtime_ns, stat.st_size))
        except OSError:
            stamps.append((path.name, 0, 0))
    return state_key, tuple(stamps)


def _publish(event: str, payload: dict):
    with _subscribers_lock:
        targets = list(_subscribers)
    for q in targets:
        try:
            q.put_nowait((event, payload))
        except queue.Full:
            # 慢客户端直接丢弃最旧的一条，避免拖住其他手机
            try:
                q.get_nowait()
            except queue.Empty:
                pass
            try:
                q.put_nowait((event, payload))
            except queue.Full:
                pass


def _watch_loop():
    last_key = None
    last_push = 0.0
    while True:
        try:
            key = _fingerprint()
            now = time.time()
            payload = None
            if key != last_key:
                payload = snapshot()
                last_key = key
            elif now - last_push >= 60:
                # 每 60 秒补一次全量，修正手机端累计的计时误差
                payload = snapshot()
            if payload is not None:
                _publish("snapshot", payload)
                last_push = now
        except Exception as exc:  # 单个循环出错不能把推送线程带崩
            print(f"[LAN] watch 异常: {exc}", flush=True)
        time.sleep(1.0)


# ===================== HTTP 接口 =====================
def _sse_message(event: str, payload: dict) -> bytes:
    body = json.dumps(payload, ensure_ascii=False)
    return f"event: {event}\ndata: {body}\n\n".encode("utf-8")


INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>课程表 · 局域网数据</title>
<style>
body{margin:0;background:#0f1117;color:#e8eaf1;font-family:"Microsoft YaHei UI",sans-serif;line-height:1.8}
.wrap{max-width:680px;margin:0 auto;padding:36px 22px}
h1{font-size:24px;margin:0 0 6px}
h2{font-size:17px;margin:0 0 12px}
p{color:#9aa3b8;font-size:14px}
.card{background:#171b26;border:1px solid #2a3042;border-radius:12px;padding:16px 18px;margin-top:18px}
a{color:#7ab8ff;text-decoration:none}
code{background:#232a3a;border-radius:5px;padding:2px 7px;font-family:Consolas,monospace;font-size:13px}
label{display:block;color:#9aa3b8;font-size:13px;margin:10px 0 4px}
input,select,textarea{width:100%;box-sizing:border-box;background:#232a3a;color:#e8eaf1;border:1px solid #2a3042;border-radius:8px;padding:9px 11px;font-size:14px;font-family:inherit}
textarea{min-height:84px;resize:vertical}
button{margin-top:14px;background:#4b8bff;color:#0b1020;border:0;border-radius:8px;padding:10px 18px;font-size:15px;font-weight:bold;cursor:pointer}
button:disabled{opacity:.6;cursor:default}
.hint{font-size:12px;color:#707a90;margin-top:6px}
.preview{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.preview img{width:84px;height:84px;object-fit:cover;border-radius:8px;border:1px solid #2a3042}
.item{border-top:1px solid #232a3a;padding:10px 0}
.item:first-child{border-top:0}
.item .sub{color:#7ab8ff;font-weight:bold;font-size:14px}
.item .body{font-size:14px;white-space:pre-wrap;word-break:break-word}
.item .imgs{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.item .imgs img{width:64px;height:64px;object-fit:cover;border-radius:6px;border:1px solid #2a3042}
.status{font-size:13px;margin-top:10px}
</style></head><body><div class="wrap">
<h1>课程表 · 局域网数据接口</h1>
<p>电脑端服务运行正常。手机和电脑连接同一个 Wi-Fi 后，可直接读取下面的地址。</p>
<div class="card">
<p><a href="/api/snapshot">/api/snapshot</a> · 完整数据（课表、状态、积分、卫生、作业）</p>
<p><a href="/api/state">/api/state</a> · 当前课节与倒计时</p>
<p><a href="/api/schedule">/api/schedule</a> · 本周课表</p>
<p><a href="/api/scores">/api/scores</a> · 小组积分</p>
<p><a href="/api/hygiene">/api/hygiene</a> · 卫生扣分</p>
<p><a href="/api/homework">/api/homework</a> · 今日作业</p>
<p><a href="/api/events">/api/events</a> · SSE 实时推送</p>
<p><a href="/api/approvals/pending">/api/approvals/pending</a> · 待手机确认的重置请求</p>
</div>

<div class="card">
<h2>布置作业</h2>
<label>日期</label>
<input id="date" type="date">
<label>科目</label>
<input id="subject" list="subjects" placeholder="如：数学">
<datalist id="subjects">
<option>语文</option><option>数学</option><option>英语</option><option>生物</option>
<option>历史</option><option>地理</option><option>道法</option><option>音乐</option>
<option>美术</option><option>体育</option><option>信息</option><option>劳动</option>
</datalist>
<label>作业内容</label>
<textarea id="content" placeholder="填写今天的作业（最多 2000 字）"></textarea>
<label>图片（可选，最多 4 张）</label>
<input id="files" type="file" accept="image/*" multiple>
<div class="preview" id="preview"></div>
<button id="submit">布置作业</button>
<div class="status" id="status"></div>
<p class="hint">布置后会自动同步到已绑定的手机，并在晚辅结束后于电脑上弹出展示。</p>
</div>

<div class="card">
<h2>今天的作业</h2>
<div id="todayList"><p>加载中…</p></div>
</div>

<p style="margin-top:18px">提示：手机 App 可先请求 <code>/api/ping</code> 判断电脑是否在线，再订阅 <code>/api/events</code> 接收实时数据。</p>
</div>
<script>
(function(){
  var images = [];
  var dateEl = document.getElementById('date');
  var statusEl = document.getElementById('status');
  var previewEl = document.getElementById('preview');
  var filesEl = document.getElementById('files');
  var btn = document.getElementById('submit');
  var today = new Date();
  var pad = function(n){return (n<10?'0':'')+n;};
  dateEl.value = today.getFullYear()+'-'+pad(today.getMonth()+1)+'-'+pad(today.getDate());

  function renderPreview(){
    previewEl.innerHTML = '';
    images.forEach(function(src){
      var img = document.createElement('img');
      img.src = src;
      previewEl.appendChild(img);
    });
  }
  filesEl.addEventListener('change', function(){
    images = [];
    var picked = Array.prototype.slice.call(filesEl.files, 0, 4);
    var pending = picked.length;
    if (!pending) { renderPreview(); return; }
    picked.forEach(function(file){
      var reader = new FileReader();
      reader.onload = function(){
        images.push(String(reader.result || ''));
        pending -= 1;
        if (pending === 0) renderPreview();
      };
      reader.onerror = function(){ pending -= 1; if (pending === 0) renderPreview(); };
      reader.readAsDataURL(file);
    });
  });

  function esc(text){
    return String(text == null ? '' : text).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }

  function loadToday(){
    fetch('/api/homework').then(function(r){ return r.json(); }).then(function(data){
      var box = document.getElementById('todayList');
      var items = data.items || [];
      if (!items.length) { box.innerHTML = '<p>今天还没有布置作业。</p>'; return; }
      box.innerHTML = items.map(function(it){
        var imgs = (it.images || []).map(function(src){
          return '<img src="/'+esc(src)+'">';
        }).join('');
        return '<div class="item"><div class="sub">'+esc(it.subject||'作业')+'</div>'+
          '<div class="body">'+esc(it.content||'')+'</div>'+
          (imgs ? '<div class="imgs">'+imgs+'</div>' : '')+'</div>';
      }).join('');
    }).catch(function(){ document.getElementById('todayList').innerHTML = '<p>读取失败。</p>'; });
  }

  btn.addEventListener('click', function(){
    var subject = document.getElementById('subject').value.trim();
    var content = document.getElementById('content').value.trim();
    if (!content && images.length === 0) { statusEl.textContent = '请填写作业内容或选择图片'; return; }
    btn.disabled = true;
    statusEl.textContent = '正在提交…';
    fetch('/api/homework', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({
        date: dateEl.value,
        subject: subject,
        content: content,
        images: images,
        author: '网页端'
      })
    }).then(function(r){ return r.json(); }).then(function(data){
      btn.disabled = false;
      if (data.ok) {
        statusEl.textContent = '✓ 已布置';
        document.getElementById('content').value = '';
        filesEl.value = '';
        images = [];
        renderPreview();
        loadToday();
      } else {
        statusEl.textContent = '✗ ' + (data.message || '提交失败');
      }
    }).catch(function(err){
      btn.disabled = false;
      statusEl.textContent = '✗ 提交失败：' + err;
    });
  });

  loadToday();
})();
</script>
</body></html>"""


class _LanServer(ThreadingHTTPServer):
    """Windows 下 SO_REUSEADDR 会允许重复绑定同一端口，必须显式关闭。"""

    allow_reuse_address = False
    daemon_threads = True


class _Handler(BaseHTTPRequestHandler):
    server_version = "ClassScheduleLAN/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 不刷屏，日志交给调用方
        pass

    # ---- 响应工具 ----
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")

    def _is_local_client(self) -> bool:
        """请求是否来自本机（127.0.0.1 / ::1）。"""
        try:
            return ipaddress.ip_address(self.client_address[0]).is_loopback
        except (ValueError, IndexError):
            return False

    def _device_id(self) -> str:
        return str(self.headers.get("X-Device-Id") or "").strip().lower()

    def _allow(self, path: str) -> bool:
        """公开路径与本机放行；其余请求必须携带已授权的 X-Device-Id。"""
        if self._is_local_client() or path in PUBLIC_PATHS or path.startswith("/api/pair"):
            return True
        # 家长端的凭据是密钥（登录换 token），不占用教师设备白名单
        if path.startswith("/api/parent"):
            return True
        if is_authorized(self._device_id()):
            touch_device(self._device_id())
            return True
        self._send_json({"ok": False, "error": "unauthorized",
                         "hint": "请先在手机端输入电脑 ID 完成配对"}, 403)
        return False

    def _send_json(self, obj, status_code: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, text: str):
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _send_image(self, name: str):
        """作业图片：只读 homework_images/ 下的文件。"""
        path = homework.image_path(name)
        if path is None:
            self._send_json({"ok": False, "error": "not found"}, 404)
            return
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json({"ok": False, "error": "read failed"}, 500)
            return
        ctype = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".gif": "image/gif", ".webp": "image/webp",
        }.get(path.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    # ---- 路由 ----
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = (urlsplit(self.path).path or "/").rstrip("/") or "/"
        if not self._allow(path):
            return
        try:
            if path in ("/", "/index.html"):
                self._send_html(INDEX_HTML)
            elif path == "/api/ping":
                self._send_json({
                    "ok": True,
                    "app": "class-schedule",
                    "version": VERSION,
                    "class_name": _class_name(),
                    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "pair_required": True,
                    "pair": "/api/pair",
                    "snapshot": "/api/snapshot",
                    "events": "/api/events",
                })
            elif path == "/api/pair/pending":
                if not self._is_local_client():
                    self._send_json({"ok": False, "error": "forbidden"}, 403)
                else:
                    self._send_json({"ok": True, "items": pending_pairs()})
            elif path == "/api/pair/status":
                rid = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
                info = pair_status(rid)
                if not self._is_local_client() and info.get("device_id") != self._device_id():
                    self._send_json({"ok": False, "error": "forbidden"}, 403)
                else:
                    self._send_json({"ok": True, **info})
            elif path == "/api/lan/devices":
                if not self._is_local_client():
                    self._send_json({"ok": False, "error": "forbidden"}, 403)
                else:
                    self._send_json({"ok": True, "pc_id": lan_pc_id(),
                                     "items": authorized_devices()})
            elif path == "/api/snapshot":
                self._send_json(snapshot())
            elif path == "/api/parent/class":
                self._send_json({"ok": True, **parent_class_info()})
            elif path == "/api/parent/students":
                query = parse_qs(urlsplit(self.path).query)
                class_id = (query.get("class_id") or [""])[0]
                rows = parent_students(class_id)
                self._send_json({"ok": bool(rows), "students": rows,
                                 **({} if rows else {"error": "班级 ID 不正确或电脑未同步班级"})})
            elif path == "/api/parent/snapshot":
                query = parse_qs(urlsplit(self.path).query)
                token = (query.get("token") or [""])[0]
                info = parent_token_info(token)
                if not info:
                    self._send_json({"ok": False, "error": "登录已过期，请重新登录"}, 401)
                else:
                    self._send_json(parent_snapshot(info.get("sid", "")))
            elif path == "/api/state":
                self._send_json({"type": "state", **_state_view(schedule.find_current_period())})
            elif path == "/api/schedule":
                self._send_json({"type": "schedule", "class_name": _class_name(), **_schedule_view()})
            elif path == "/api/scores":
                cls = _class_name()
                self._send_json({"type": "scores", "class_name": cls, "groups": _group_scores(cls)})
            elif path == "/api/hygiene":
                cls = _class_name()
                self._send_json({"type": "hygiene", "class_name": cls, **_hygiene_view(cls)})
            elif path == "/api/events":
                self._serve_events()
            elif path == "/api/approvals/pending":
                self._send_json({"items": pending_approvals()})
            elif path == "/api/homework":
                day = parse_qs(urlsplit(self.path).query).get("date", [""])[0]
                items = homework.items_for(day) if day else homework.today_items()
                self._send_json({"type": "homework", "date": day or datetime.now().strftime("%Y-%m-%d"),
                                 "items": items})
            elif path.startswith("/homework_images/"):
                self._send_image(os.path.basename(path))
            elif path == "/api/approvals/status":
                rid = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
                self._send_json({"id": rid, "status": approval_status(rid)})
            else:
                self._send_json({"ok": False, "error": "not found", "path": path}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            except Exception:
                pass

    def do_POST(self):
        path = (urlsplit(self.path).path or "/").rstrip("/") or "/"
        if path == "/api/approvals" and not self._is_local_client():
            # 只允许电脑本机发起确认请求，防止同网段他人伪造“重置密钥”弹窗骚扰手机
            self._send_json({"ok": False, "error": "forbidden"}, 403)
            return
        if not self._allow(path):
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            payload = json.loads((raw or b"{}").decode("utf-8")) or {}
        except (ValueError, OSError):
            self._send_json({"ok": False, "error": "bad request"}, 400)
            return
        try:
            if path == "/api/parent/login":
                res = parent_login(str(payload.get("class_id") or ""),
                                   str(payload.get("sid") or ""),
                                   str(payload.get("key") or ""))
                self._send_json(res, 200 if res.get("ok") else 403)
            elif path == "/api/pair":
                device_id = str(payload.get("device_id") or "").strip()
                name = str(payload.get("name") or "").strip()[:32]
                pc_id = str(payload.get("pc_id") or "").strip()
                if not device_id:
                    self._send_json({"ok": False, "error": "缺少设备 ID"}, 400)
                elif not pc_id:
                    self._send_json({"ok": False, "error": "请填写电脑 ID"}, 400)
                elif pc_id.lower() != lan_pc_id().lower():
                    self._send_json({"ok": False, "error": "电脑 ID 不正确"}, 403)
                elif is_authorized(device_id):
                    self._send_json({"ok": True, "status": "approved"})
                else:
                    res = submit_pair(device_id, name, self.client_address[0])
                    self._send_json({"ok": True, **res})
            elif path == "/api/pair/decide":
                if not self._is_local_client():
                    self._send_json({"ok": False, "error": "forbidden"}, 403)
                else:
                    ok = decide_pair(str(payload.get("id") or ""),
                                     bool(payload.get("approve")))
                    self._send_json({"ok": ok}, 200 if ok else 404)
            elif path == "/api/lan/devices/remove":
                if not self._is_local_client():
                    self._send_json({"ok": False, "error": "forbidden"}, 403)
                else:
                    ok = remove_device(str(payload.get("device_id") or ""))
                    self._send_json({"ok": ok}, 200 if ok else 404)
            elif path == "/api/approvals":
                res = submit_approval(str(payload.get("kind") or "reset"),
                                      str(payload.get("title") or "重置密钥"),
                                      str(payload.get("detail") or ""))
                self._send_json({"ok": True, **res})
            elif path == "/api/approvals/decide":
                ok = decide_approval(str(payload.get("id") or ""),
                                     bool(payload.get("approve")))
                self._send_json({"ok": ok}, 200 if ok else 404)
            elif path == "/api/homework":
                ok, msg, item = homework.add_homework(
                    str(payload.get("date") or ""),
                    str(payload.get("subject") or ""),
                    str(payload.get("content") or ""),
                    payload.get("images") or [],
                    source="web",
                    author=str(payload.get("author") or "网页端"),
                )
                if ok:
                    _publish("snapshot", snapshot())
                self._send_json({"ok": ok, "message": msg, "item": item},
                                200 if ok else 400)
            else:
                self._send_json({"ok": False, "error": "not found", "path": path}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            except Exception:
                pass

    def _serve_events(self):
        """SSE：先发一份全量，之后数据变化 / 状态切换时主动推送。"""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self._cors()
        self.end_headers()

        client = queue.Queue(maxsize=8)
        with _subscribers_lock:
            _subscribers.add(client)
        try:
            self.wfile.write(_sse_message("snapshot", snapshot()))
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    event, payload = client.get(timeout=HEARTBEAT_SECONDS)
                    chunk = _sse_message(event, payload)
                except queue.Empty:
                    chunk = b": ping\n\n"
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            with _subscribers_lock:
                _subscribers.discard(client)


# ===================== 启停 =====================
def start(port: int | None = None, host: str = "0.0.0.0") -> tuple[bool, str, str]:
    """启动 HTTP 服务。返回 (本进程是否已成功提供服务, 提示, 访问地址)。

    端口已被其他进程占用时返回 (False, 提示, 地址)，由调用方决定是否稍后重试；
    手机端仍可能通过占用端口的那个实例正常访问。
    """
    global _server, _server_port, _watch_started

    with _server_lock:
        if _server is not None:
            return True, "局域网服务已启动", base_url()

        _server_port = int(port or configured_port())
        try:
            httpd = _LanServer((host, _server_port), _Handler)
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            if winerror == 10048 or getattr(exc, "errno", None) in (48, 98, 10048):
                return False, f"端口 {_server_port} 已被占用（可能后台服务正在提供）", base_url()
            return False, f"启动失败：{exc}", base_url()

        httpd.daemon_threads = True
        _server = httpd

        thread = threading.Thread(target=httpd.serve_forever, name="lan-http", daemon=True)
        thread.start()

        if not _watch_started:
            _watch_started = True
            threading.Thread(target=_watch_loop, name="lan-watch", daemon=True).start()

        return True, "局域网服务已启动", base_url()


def stop():
    """停止服务（主要用于开发调试）。"""
    global _server
    with _server_lock:
        if _server is None:
            return
        try:
            _server.shutdown()
            _server.server_close()
        except Exception:
            pass
        _server = None


if __name__ == "__main__":
    ok, message, url = start()
    print(message, url, flush=True)
    print("接口：/api/snapshot  /api/state  /api/events", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop()
