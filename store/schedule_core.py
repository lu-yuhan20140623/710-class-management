"""课程表数据层：实现已迁至 C++ 核心（timetable_core.dll），此处只做转发。
数据文件读写、mtime 缓存、时间块校验与迁移、课节判断全部在 C++ 侧完成；
本模块只把核心返回的时间字符串转回 datetime/time，并刷新界面依赖的模块级常量。
"""

from datetime import datetime, time

from core import native

# ---------- 星期枚举 ----------
WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

# ---------- 出厂默认（只读参考值，核心内维护同一份） ----------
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

# ---------- 生效配置（由 _refresh 从核心拉取后填充） ----------
BLOCKS: list = []
PERIODS: dict = {}
PERIOD_NAMES: dict = {}
# 沿用旧语义：DEFAULT_SCHEDULE 是「当前生效课表」（旧版 _apply_config 会整体覆盖）
DEFAULT_SCHEDULE: dict = {}
SCHOOL_END: time = time(0, 0)
EVENING_START: time = time(0, 0)


def _hm(text):
    """核心返回的 "HH:MM" → time。"""
    return datetime.strptime(text, "%H:%M").time() if text else None


def _stamp(text):
    """核心返回的 "YYYY-MM-DD HH:MM:SS" → datetime。"""
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S") if text else None


def _dt_arg(value):
    """datetime 入参 → 核心要求的 "YYYY-MM-DD HH:MM:SS"；None 表示用当前时间。"""
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else None


def _refresh(data: dict = None) -> dict:
    """刷新模块级派生常量，返回核心的时间表 / 课表配置（时间为 HH:MM 字符串）。"""
    global BLOCKS, PERIODS, PERIOD_NAMES, DEFAULT_SCHEDULE, SCHOOL_END, EVENING_START
    if data is None:
        data = native.call("store.schedule.config")
    blocks = [dict(item, start=_hm(item["start"]), end=_hm(item["end"]))
              for item in data.get("blocks") or []]
    BLOCKS = blocks
    PERIODS = {b["id"]: (b["start"], b["end"]) for b in blocks}
    PERIOD_NAMES = {b["id"]: b["name"] for b in blocks}
    DEFAULT_SCHEDULE = {int(day): {int(pid): subject for pid, subject in row.items()}
                        for day, row in (data.get("schedule") or {}).items()}
    SCHOOL_END = max((b["end"] for b in blocks), default=time(0, 0))
    EVENING_START = next((b["start"] for b in blocks if "晚辅" in b["name"]), SCHOOL_END)
    return data


# ---------- 时间表 / 课表配置 ----------
def config() -> dict:
    """当前生效的时间表 / 课表（时间已转成 HH:MM 字符串）。"""
    return _refresh()


def save_config(blocks, schedule) -> dict:
    """保存时间表 / 课表并立即生效。

    blocks:   [{"id": int|0, "name": str, "start": "HH:MM", "end": "HH:MM",
                "prebell_enabled": bool, "prebell_ahead_minutes": int,
                "countdown_lead_minutes": int}]，id<=0 视为新增
    schedule: {星期: {时间块 id: 科目}}
    校验失败抛 ValueError。
    """
    try:
        return _refresh(native.call("store.schedule.save_config",
                                    {"blocks": list(blocks or []),
                                     "schedule": dict(schedule or {})}))
    except native.NativeError as exc:
        raise ValueError(str(exc)) from None


def reset_config() -> dict:
    """删除自定义配置，恢复出厂时间表 / 课表。"""
    return _refresh(native.call("store.schedule.reset_config"))


def reload_config() -> bool:
    """插件保存配置后立即生效（主界面 + 本进程）。"""
    changed = bool(native.call("store.schedule.reload_config"))
    _refresh()
    return changed


# ---------- 调课（单节课替换） ----------
def get_subject(day: int, period: int) -> str:
    """获取某节课实际科目（应用调课后）。"""
    return native.call("store.schedule.get_subject", {"day": day, "period": period})


def set_override(day: int, period: int, subject: str):
    native.call("store.schedule.set_override",
                {"day": day, "period": period, "subject": subject})


def get_all_overrides() -> dict:
    return native.call("store.schedule.get_all_overrides")


def _save_overrides(overrides: dict):
    """兼容旧私有接口（plug/plugin_api 清空调课）：按差异逐条转发到核心。"""
    target = {str(key): subject for key, subject in (overrides or {}).items()}
    current = native.call("store.schedule.get_all_overrides") or {}
    for key in set(current) | set(target):
        subject = target.get(key, "")
        if current.get(key, "") == subject:
            continue
        day_text, period_text = str(key).split("-", 1)
        native.call("store.schedule.set_override",
                    {"day": int(day_text), "period": int(period_text), "subject": subject})


# ---------- 禁用（时间段） ----------
def add_disabled_range(start: datetime, end: datetime, note: str = "") -> bool:
    """新增一个禁用时间段。返回是否成功。"""
    return bool(native.call("store.schedule.add_disabled_range",
                            {"start": _dt_arg(start), "end": _dt_arg(end), "note": note}))


def remove_disabled_range(index: int) -> bool:
    return bool(native.call("store.schedule.remove_disabled_range", {"index": index}))


def get_all_disabled_ranges() -> list:
    return [dict(item, start=_stamp(item["start"]), end=_stamp(item["end"]))
            for item in native.call("store.schedule.get_all_disabled_ranges") or []]


def is_in_disabled_period(dt: datetime = None) -> tuple[bool, str]:
    """
    检查 dt 是否处于某个禁用时间段内。
    返回 (是否在禁用期内, 相关备注)
    """
    hit = native.call("store.schedule.is_in_disabled_period", {"dt": _dt_arg(dt)})
    return bool(hit[0]), hit[1] or ""


# ---------- 课节判断 ----------
def now() -> datetime:
    return datetime.now()


def get_day_index(dt: datetime = None) -> int:
    return native.call("store.schedule.get_day_index", {"dt": _dt_arg(dt)})


def day_slots(day: int) -> list:
    """当天所有需要提醒的时间块（按开始时间排序）。

    每项：{"key", "name", "subject", "start", "end", "kind",
           "prebell_enabled", "prebell_ahead_minutes", "countdown_lead_minutes"}；
    key 即时间块 id，预备铃设置跟随各自的时间块。
    """
    return [dict(slot, start=_hm(slot["start"]), end=_hm(slot["end"]))
            for slot in native.call("store.schedule.day_slots", {"day": day}) or []]


def find_current_period(dt: datetime = None):
    """根据当前时间判断当前处于哪个课节阶段。

    current_start / current_end / school_end 为 time，
    next_start / next_end 为 datetime，与旧实现保持一致。
    """
    info = native.call("store.schedule.find_current_period", {"dt": _dt_arg(dt)})
    _refresh()
    for key in ("current_start", "current_end", "school_end"):
        info[key] = _hm(info.get(key))
    info["next_start"] = _stamp(info.get("next_start"))
    info["next_end"] = _stamp(info.get("next_end"))
    return info


# 导入时刷新一次，保证界面直接读 BLOCKS / SCHOOL_END 也是最新值
_refresh()
