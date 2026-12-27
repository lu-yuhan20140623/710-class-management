"""
课程表数据层
- 时间表（统一时间块，可增删改）、课程安排
- 预备铃 / 倒计时设置
- 调课（单节课替换）持久化
- 禁用（时间段内整个程序暂停）持久化
- 课节判断逻辑（含当前是否处于禁用时间段）
"""

import json
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

# ---------- 数据路径 ----------
if getattr(sys, "frozen", False):
    DATA_DIR = Path(sys.executable).parent.resolve()
else:
    DATA_DIR = Path(__file__).parent.resolve()
OVERRIDES_FILE = DATA_DIR / "overrides.json"
DISABLED_FILE  = DATA_DIR / "disabled_ranges.json"   # 时间段禁用
TIMETABLE_FILE = DATA_DIR / "timetable_config.json"  # 时间表 / 课表（插件编辑后持久化）

# ---------- 星期枚举 ----------
WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

# ---------- 时间表（统一时间块） ----------
# 每一行都是一个可增删的时间块：早读、正课、午间、晚辅都用同一种结构，
# 插件里可以自由改名 / 调整时间 / 删除，不再区分「正课 / 小练 / 晚辅」。
# 预备铃与倒计时按时间块单独设置，默认上课前 2 分钟响铃、铃前 2 分钟开始倒计时。
DEFAULT_PREBELL = {
    "enabled": True,
    "ahead_minutes": 2,
    "countdown_lead_minutes": 2,
}

_DEFAULT_BLOCK_TIMES = [
    (1, "第1节", 8, 0, 8, 45),
    (2, "第2节", 9, 0, 9, 45),
    (3, "第3节", 10, 15, 11, 0),
    (4, "第4节", 11, 10, 11, 50),
    (5, "午间小练", 12, 25, 12, 50),
    (6, "第5节", 13, 45, 14, 30),
    (7, "第6节", 14, 45, 15, 30),
    (8, "第7节", 15, 45, 16, 30),
    (9, "晚辅", 17, 10, 18, 10),
]

DEFAULT_BLOCKS = [
    {"id": bid, "name": name, "start": time(h1, m1), "end": time(h2, m2),
     "prebell_enabled": bool(DEFAULT_PREBELL["enabled"]),
     "prebell_ahead_minutes": int(DEFAULT_PREBELL["ahead_minutes"]),
     "countdown_lead_minutes": int(DEFAULT_PREBELL["countdown_lead_minutes"])}
    for bid, name, h1, m1, h2, m2 in _DEFAULT_BLOCK_TIMES
]

# ---------- 课程表 ----------
DEFAULT_SCHEDULE = {
    0: {1: "语文", 2: "数学", 3: "生物", 4: "英语", 5: "数学", 6: "体育", 7: "道法", 8: "地理"},
    1: {1: "历史", 2: "语文", 3: "英语", 4: "信息", 5: "数学", 6: "英语/心理", 7: "数学", 8: "班会"},
    2: {1: "数学", 2: "英语", 3: "音乐", 4: "生物", 5: "英语", 6: "体育", 7: "语文", 8: "选修课"},
    3: {1: "英语", 2: "语文", 3: "数学", 4: "地理", 5: "语文", 6: "历史", 7: "语文", 8: "劳动"},
    4: {1: "语文", 2: "英语", 3: "体育", 4: "道法", 5: "数学", 6: "数学", 7: "数学", 8: "美术"},
}

# 出厂默认值备份：插件「恢复默认」与配置缺失回填都从这里取
BASE_BLOCKS = [dict(b) for b in DEFAULT_BLOCKS]
BASE_SCHEDULE = {d: dict(row) for d, row in DEFAULT_SCHEDULE.items()}
BASE_PREBELL = dict(DEFAULT_PREBELL)

# ---------- 运行期派生值（_apply_config 会重算） ----------
BLOCKS = [dict(b) for b in BASE_BLOCKS]
PERIODS = {b["id"]: (b["start"], b["end"]) for b in BLOCKS}
PERIOD_NAMES = {b["id"]: b["name"] for b in BLOCKS}
# 真正放学时间 = 最后一个时间块的结束时间；晚辅开始时间用于作业全屏提醒
SCHOOL_END = max(b["end"] for b in BLOCKS)
EVENING_START = next((b["start"] for b in BLOCKS if "晚辅" in b["name"]), SCHOOL_END)


# ---------- 持久化辅助 ----------
def _load_json(path: Path, default):
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default


def _save_json(path: Path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------- 时间表 / 课表配置（插件编辑后持久化） ----------
_config_cache = {"mtime": None}


def _parse_hm(text) -> time:
    return datetime.strptime(str(text).strip(), "%H:%M").time()


def _prebell_of(item: dict, defaults: dict) -> dict:
    """读取单个时间块的预备铃设置，缺字段时回落到默认值（限制 0~30 分钟）。"""
    def _minutes(key, default_key):
        try:
            value = int(item[key])
        except (KeyError, TypeError, ValueError):
            value = int(defaults[default_key])
        return max(0, min(value, 30))

    return {
        "prebell_enabled": bool(item.get("prebell_enabled", defaults["enabled"])),
        "prebell_ahead_minutes": _minutes("prebell_ahead_minutes", "ahead_minutes"),
        "countdown_lead_minutes": _minutes("countdown_lead_minutes",
                                           "countdown_lead_minutes"),
    }


def _clean_blocks(items, defaults=None) -> list:
    """校验并规范化时间块：名称非空、时间 HH:MM、开始早于结束、id 唯一。"""
    fallback = dict(BASE_PREBELL)
    if isinstance(defaults, dict):
        fallback.update({k: defaults[k] for k in fallback if k in defaults})
    cleaned = []
    seen = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        try:
            block_id = int(item.get("id", 0))
        except (TypeError, ValueError):
            block_id = 0
        try:
            start = _parse_hm(item.get("start"))
            end = _parse_hm(item.get("end"))
        except (TypeError, ValueError):
            continue
        if not name or start >= end or block_id <= 0 or block_id in seen:
            continue
        seen.add(block_id)
        cleaned.append({"id": block_id, "name": name, "start": start, "end": end,
                        **_prebell_of(item, fallback)})
    cleaned.sort(key=lambda b: (b["start"], b["id"]))
    return cleaned


def _legacy_blocks(raw: dict, defaults: dict):
    """旧版 periods / practice / evening 结构 → 统一时间块。

    返回 (blocks, practice_id, evening_id)，后两者用于迁移旧课表里的午间科目。
    """
    items = []
    periods = raw.get("periods")
    if isinstance(periods, dict):
        for key, value in periods.items():
            if not isinstance(value, dict):
                continue
            try:
                block_id = int(key)
            except (TypeError, ValueError):
                continue
            items.append({"id": block_id, "name": f"第{block_id}节",
                          "start": value.get("start"), "end": value.get("end")})

    next_id = max([b["id"] for b in items], default=0) + 1
    practice_id = evening_id = None

    practice = raw.get("practice")
    if isinstance(practice, dict):
        items.append({"id": next_id,
                      "name": str(practice.get("name") or "午间小练").strip(),
                      "start": practice.get("start"), "end": practice.get("end")})
        practice_id = next_id
        next_id += 1

    evening = raw.get("evening")
    if isinstance(evening, dict):
        items.append({"id": next_id,
                      "name": str(evening.get("name") or "晚辅").strip(),
                      "start": evening.get("start"), "end": evening.get("end")})
        evening_id = next_id

    return _clean_blocks(items, defaults), practice_id, evening_id


def _read_blocks(raw: dict):
    """优先读新版 blocks；缺失时从旧配置迁移。旧版全局 prebell 作为缺省值。"""
    defaults = _read_prebell(raw)
    blocks = _clean_blocks(raw.get("blocks") or [], defaults)
    if blocks:
        return blocks, None, None
    return _legacy_blocks(raw, defaults)


def _read_schedule(raw: dict, practice_id) -> dict:
    schedule = {d: dict(row) for d, row in BASE_SCHEDULE.items()}
    custom = raw.get("schedule")
    if isinstance(custom, dict) and custom:
        parsed = {}
        for day_key, row in custom.items():
            if not isinstance(row, dict):
                continue
            try:
                day = int(day_key)
            except (TypeError, ValueError):
                continue
            parsed[day] = {
                int(pid): str(subject).strip()
                for pid, subject in row.items()
                if str(subject).strip() and str(pid).isdigit()
            }
        if parsed:
            schedule = parsed

    # 旧版午间小练按「星期 → 科目」存储，迁移到对应时间块
    if practice_id is not None:
        practice = raw.get("practice")
        subjects = practice.get("subjects") if isinstance(practice, dict) else None
        if isinstance(subjects, dict):
            for day_key, subject in subjects.items():
                try:
                    day = int(day_key)
                except (TypeError, ValueError):
                    continue
                text = str(subject).strip()
                if text:
                    schedule.setdefault(day, {})[practice_id] = text
    return schedule


def _read_prebell(raw: dict) -> dict:
    data = dict(BASE_PREBELL)
    custom = raw.get("prebell")
    if isinstance(custom, dict):
        if "enabled" in custom:
            data["enabled"] = bool(custom["enabled"])
        for key in ("ahead_minutes", "countdown_lead_minutes"):
            try:
                value = int(custom[key])
            except (KeyError, TypeError, ValueError):
                continue
            data[key] = max(0, min(value, 30))
    return data


def _apply_config(force: bool = False) -> bool:
    """读取 timetable_config.json 并更新模块级默认值。

    每次调用先检查文件 mtime，未变化则直接返回，保证 0.5s 轮询也不会反复解析。
    返回是否发生了重新加载。
    """
    global BLOCKS, PERIODS, PERIOD_NAMES, DEFAULT_SCHEDULE, SCHOOL_END, EVENING_START

    try:
        mtime = TIMETABLE_FILE.stat().st_mtime if TIMETABLE_FILE.exists() else None
    except OSError:
        mtime = None
    if not force and mtime == _config_cache["mtime"]:
        return False
    _config_cache["mtime"] = mtime

    raw = _load_json(TIMETABLE_FILE, {}) if mtime is not None else {}
    if not isinstance(raw, dict):
        raw = {}

    blocks, practice_id, _ = _read_blocks(raw)
    if not blocks:
        blocks = [dict(b) for b in BASE_BLOCKS]

    BLOCKS = blocks
    PERIODS = {b["id"]: (b["start"], b["end"]) for b in blocks}
    PERIOD_NAMES = {b["id"]: b["name"] for b in blocks}
    DEFAULT_SCHEDULE = _read_schedule(raw, practice_id)
    SCHOOL_END = max(b["end"] for b in blocks)
    EVENING_START = next((b["start"] for b in blocks if "晚辅" in b["name"]), SCHOOL_END)
    return True


def reload_config() -> bool:
    """插件保存配置后立即生效（主界面 + 本进程；其他进程按 mtime 自动跟进）。"""
    return _apply_config(force=True)


def _serialize_blocks(blocks) -> list:
    return [{"id": b["id"], "name": b["name"],
             "start": b["start"].strftime("%H:%M"),
             "end": b["end"].strftime("%H:%M"),
             "prebell_enabled": bool(b["prebell_enabled"]),
             "prebell_ahead_minutes": int(b["prebell_ahead_minutes"]),
             "countdown_lead_minutes": int(b["countdown_lead_minutes"])}
            for b in blocks]


def config() -> dict:
    """当前生效的时间表 / 课表（时间已转成 HH:MM 字符串）。"""
    _apply_config()
    return {
        "blocks": _serialize_blocks(BLOCKS),
        "schedule": {str(d): {str(pid): subject for pid, subject in row.items()}
                     for d, row in DEFAULT_SCHEDULE.items()},
    }


def save_config(blocks, schedule) -> dict:
    """保存时间表 / 课表并立即生效。

    blocks:   [{"id": int|0, "name": str, "start": "HH:MM", "end": "HH:MM",
                "prebell_enabled": bool, "prebell_ahead_minutes": int,
                "countdown_lead_minutes": int}]，id<=0 视为新增
    schedule: {星期: {时间块 id: 科目}}
    校验失败抛 ValueError。
    """
    cleaned = []
    used = set()
    next_id = 1
    for item in blocks or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            raise ValueError("时间块名称不能为空")
        try:
            start = _parse_hm(item.get("start"))
            end = _parse_hm(item.get("end"))
        except (TypeError, ValueError):
            raise ValueError(f"「{name}」的时间格式应为 HH:MM") from None
        if start >= end:
            raise ValueError(f"「{name}」的结束时间需晚于开始时间")
        try:
            block_id = int(item.get("id", 0))
        except (TypeError, ValueError):
            block_id = 0
        if block_id <= 0 or block_id in used:
            block_id = next_id
        used.add(block_id)
        next_id = max(next_id, block_id + 1)
        cleaned.append({"id": block_id, "name": name, "start": start, "end": end,
                        **_prebell_of(item, BASE_PREBELL)})
    if not cleaned:
        raise ValueError("时间表至少需要保留一个时间块")
    cleaned.sort(key=lambda b: (b["start"], b["id"]))

    block_ids = used
    clean_schedule = {}
    for day_key, row in (schedule or {}).items():
        if not isinstance(row, dict):
            continue
        try:
            day = int(day_key)
        except (TypeError, ValueError):
            continue
        row_out = {}
        for pid, subject in row.items():
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                continue
            text = str(subject).strip()
            if text and pid in block_ids:
                row_out[pid] = text
        if row_out:
            clean_schedule[day] = row_out

    payload = {
        "blocks": _serialize_blocks(cleaned),
        "schedule": {str(d): {str(pid): subject for pid, subject in row.items()}
                     for d, row in sorted(clean_schedule.items())},
    }
    _save_json(TIMETABLE_FILE, payload)

    # 删除时间块后同步清理失效的临时调课，避免残留脏数据
    overrides = _load_overrides()
    kept = {}
    for key, subject in overrides.items():
        try:
            day_text, period_text = str(key).split("-", 1)
            day, period = int(day_text), int(period_text)
        except (ValueError, TypeError):
            continue
        if period in block_ids and period in clean_schedule.get(day, {}):
            kept[key] = subject
    if kept != overrides:
        _save_overrides(kept)

    reload_config()
    return config()


def reset_config() -> dict:
    """删除自定义配置，恢复出厂时间表 / 课表。"""
    try:
        TIMETABLE_FILE.unlink()
    except FileNotFoundError:
        pass
    reload_config()
    return config()


# ---------- 调课（单节课替换） ----------
def _load_overrides() -> dict:
    return _load_json(OVERRIDES_FILE, {})


def _save_overrides(overrides: dict):
    _save_json(OVERRIDES_FILE, overrides)


def get_subject(day: int, period: int) -> str:
    """获取某节课实际科目（应用调课后）。"""
    _apply_config()
    if day not in DEFAULT_SCHEDULE or period not in DEFAULT_SCHEDULE[day]:
        return ""
    overrides = _load_overrides()
    k = f"{day}-{period}"
    return overrides.get(k, DEFAULT_SCHEDULE[day][period])


def set_override(day: int, period: int, subject: str):
    overrides = _load_overrides()
    k = f"{day}-{period}"
    if subject:
        overrides[k] = subject
    else:
        overrides.pop(k, None)
    _save_overrides(overrides)


def get_all_overrides() -> dict:
    return _load_overrides()


# ---------- 禁用（时间段） ----------
# 持久化结构:
#   [ {"start": "2026-11-15T08:00", "end": "2026-11-17T17:00", "note": "期中考试"}, ... ]

_dt_fmt = "%Y-%m-%dT%H:%M"


def _load_disabled_ranges() -> list:
    raw = _load_json(DISABLED_FILE, [])
    # normalize
    out = []
    for item in raw:
        try:
            start = datetime.strptime(item["start"], _dt_fmt)
            end = datetime.strptime(item["end"], _dt_fmt)
            if end > start:
                out.append({"start": start, "end": end, "note": item.get("note", "")})
        except Exception:
            continue
    out.sort(key=lambda r: r["start"])
    return out


def _save_disabled_ranges(ranges: list):
    serializable = [
        {"start": r["start"].strftime(_dt_fmt),
         "end":   r["end"].strftime(_dt_fmt),
         "note":  r.get("note", "")}
        for r in ranges
    ]
    _save_json(DISABLED_FILE, serializable)


def add_disabled_range(start: datetime, end: datetime, note: str = "") -> bool:
    """新增一个禁用时间段。返回是否成功。"""
    if end <= start:
        return False
    ranges = _load_disabled_ranges()
    # 去重叠：合并有重叠或相邻的范围
    ranges.append({"start": start, "end": end, "note": note})
    ranges.sort(key=lambda r: r["start"])
    merged = [ranges[0]]
    for r in ranges[1:]:
        last = merged[-1]
        if r["start"] <= last["end"]:
            last["end"] = max(last["end"], r["end"])
            if r["note"] and r["note"] != last.get("note"):
                last["note"] = (last.get("note") or r["note"])
        else:
            merged.append(r)
    _save_disabled_ranges(merged)
    return True


def remove_disabled_range(index: int) -> bool:
    ranges = _load_disabled_ranges()
    if 0 <= index < len(ranges):
        del ranges[index]
        _save_disabled_ranges(ranges)
        return True
    return False


def get_all_disabled_ranges() -> list:
    return _load_disabled_ranges()


def is_in_disabled_period(dt: datetime = None) -> tuple[bool, str]:
    """
    检查 dt 是否处于某个禁用时间段内。
    返回 (是否在禁用期内, 相关备注)
    """
    dt = dt or datetime.now()
    for r in _load_disabled_ranges():
        if r["start"] <= dt <= r["end"]:
            return True, r.get("note", "禁用中")
    return False, ""


# ---------- 课节判断 ----------
def now() -> datetime:
    return datetime.now()


def get_day_index(dt: datetime = None) -> int:
    dt = dt or now()
    wd = dt.weekday()
    return wd if wd <= 4 else -1


def day_slots(day: int) -> list:
    """当天所有需要提醒的时间块（按开始时间排序）。

    每项：{"key", "name", "subject", "start", "end", "kind",
           "prebell_enabled", "prebell_ahead_minutes", "countdown_lead_minutes"}；
    key 即时间块 id，预备铃设置跟随各自的时间块。
    """
    _apply_config()
    slots = []
    for block in BLOCKS:
        subject = get_subject(day, block["id"])
        slots.append({"key": block["id"], "name": block["name"],
                      "subject": subject or block["name"],
                      "start": block["start"], "end": block["end"], "kind": "period",
                      "prebell_enabled": block["prebell_enabled"],
                      "prebell_ahead_minutes": block["prebell_ahead_minutes"],
                      "countdown_lead_minutes": block["countdown_lead_minutes"]})
    return slots


def find_current_period(dt: datetime = None):
    """
    根据当前时间判断当前处于哪个课节阶段。
    所有时间块（正课 / 午间 / 晚辅 / 自定义）统一按时间块处理，
    都会触发倒计时 / 预备铃窗口。
    """
    dt = dt or now()
    day = get_day_index(dt)
    base_date = dt.date()

    # 先检查是否处于禁用时间段
    disabled, disabled_note = is_in_disabled_period(dt)

    result = {
        "state": "weekend" if day < 0 else "after_school",
        "current_period": None,
        "current_name": "",
        "current_subject": "",
        "current_start": None,
        "current_end": None,
        "next_period": None,
        "next_name": "",
        "day": day,
        "seconds_to_next": 0,
        "next_subject": "",
        "next_start": None,
        "next_end": None,
        "is_counting": False,
        "is_prebell": False,
        "seconds_to_prebell": 0,
        "prebell_enabled": bool(BASE_PREBELL["enabled"]),
        "prebell_ahead_minutes": int(BASE_PREBELL["ahead_minutes"]),
        "countdown_lead_minutes": int(BASE_PREBELL["countdown_lead_minutes"]),
        "disabled": disabled,
        "disabled_note": disabled_note,
        "school_end": SCHOOL_END,
    }

    if disabled:
        result["state"] = "disabled"
        return result

    if day < 0:
        return result

    slots = day_slots(day)

    for idx, slot in enumerate(slots):
        start_dt = datetime.combine(base_date, slot["start"])
        end_dt = datetime.combine(base_date, slot["end"])

        if start_dt <= dt < end_dt:
            result["state"] = "in_class"
            result["current_period"] = slot["key"]
            result["current_name"] = slot["name"]
            result["current_subject"] = slot["subject"]
            result["current_start"] = slot["start"]
            result["current_end"] = slot["end"]
            # 当前时段之后的下一个时间块（右侧面板显示「下一节」）
            if idx + 1 < len(slots):
                nxt = slots[idx + 1]
                result["next_period"] = nxt["key"]
                result["next_name"] = nxt["name"]
                result["next_subject"] = nxt["subject"]
                result["next_start"] = datetime.combine(base_date, nxt["start"])
                result["next_end"] = datetime.combine(base_date, nxt["end"])
            break

        if dt < start_dt:
            result["state"] = "before_class" if idx == 0 else "between_class"
            result["next_period"] = slot["key"]
            result["next_name"] = slot["name"]
            result["next_start"] = start_dt
            result["next_end"] = datetime.combine(base_date, slot["end"])
            result["seconds_to_next"] = int((start_dt - dt).total_seconds())
            result["next_subject"] = slot["subject"]
            result["prebell_enabled"] = slot["prebell_enabled"]
            result["prebell_ahead_minutes"] = slot["prebell_ahead_minutes"]
            result["countdown_lead_minutes"] = slot["countdown_lead_minutes"]

            # 关掉该时间块的预备铃时，倒计时直接以正式上课时间为终点
            ahead = slot["prebell_ahead_minutes"] if slot["prebell_enabled"] else 0
            prebell_time = start_dt - timedelta(minutes=ahead)
            countdown_start = prebell_time - timedelta(
                minutes=slot["countdown_lead_minutes"])
            result["is_counting"] = countdown_start <= dt < prebell_time
            result["is_prebell"] = slot["prebell_enabled"] and prebell_time <= dt < start_dt
            result["seconds_to_prebell"] = int((prebell_time - dt).total_seconds())
            break

    return result


# 导入时应用一次用户自定义时间表 / 课表
_apply_config(force=True)
