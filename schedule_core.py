"""
课程表数据层
- 时间表、课程安排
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

# ---------- 时间表 ----------
PERIODS = {
    1: (time(8, 0),   time(8, 45)),
    2: (time(9, 0),   time(9, 45)),
    3: (time(10, 15), time(11, 0)),
    4: (time(11, 10), time(11, 50)),
    5: (time(13, 45), time(14, 30)),
    6: (time(14, 45), time(15, 30)),
    7: (time(15, 45), time(16, 30)),
}

# 倒计时窗口 = 上课前 4 分钟 ~ 上课前 2 分钟（共 2 分钟）
# 预备铃 = 上课前 2 分钟（倒计时在此刻结束）
REMIND_AHEAD_MINUTES = 4
PREBELL_AHEAD_MINUTES = 2

# ---------- 午间小练 / 晚辅 ----------
# 12:25–12:50 小练：周一、二、五数学，周三英语，周四语文
PRACTICE_START = time(12, 25)
PRACTICE_END = time(12, 50)
PRACTICE_SUBJECTS = {0: "数学", 1: "数学", 2: "英语", 3: "语文", 4: "数学"}
PRACTICE_NAME = "午间小练"

# 17:10–18:10 晚辅（第 7 节 16:30 只是最后一节正课）
EVENING_START = time(17, 10)
EVENING_END = time(18, 10)
EVENING_NAME = "晚辅"

# 真正放学时间
SCHOOL_END = EVENING_END

# ---------- 课程表 ----------
DEFAULT_SCHEDULE = {
    0: {1: "语文", 2: "数学", 3: "生物", 4: "英语", 5: "体育", 6: "道法", 7: "地理"},
    1: {1: "历史", 2: "语文", 3: "英语", 4: "信息", 5: "英语/心理", 6: "数学", 7: "班会"},
    2: {1: "数学", 2: "英语", 3: "音乐", 4: "生物", 5: "体育", 6: "语文", 7: "选修课"},
    3: {1: "英语", 2: "语文", 3: "数学", 4: "地理", 5: "历史", 6: "语文", 7: "劳动"},
    4: {1: "语文", 2: "英语", 3: "体育", 4: "道法", 5: "数学", 6: "数学", 7: "美术"},
}

# 出厂默认值备份：插件修改后用于「恢复默认」，也用于配置缺失时回填
BASE_PERIODS = {p: (s, e) for p, (s, e) in PERIODS.items()}
BASE_SCHEDULE = {d: dict(row) for d, row in DEFAULT_SCHEDULE.items()}
BASE_PRACTICE = {
    "start": PRACTICE_START, "end": PRACTICE_END,
    "subjects": dict(PRACTICE_SUBJECTS), "name": PRACTICE_NAME,
}
BASE_EVENING = {
    "start": EVENING_START, "end": EVENING_END, "name": EVENING_NAME,
}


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


def _apply_config(force: bool = False) -> bool:
    """读取 timetable_config.json 并更新模块级默认值。

    每次调用先检查文件 mtime，未变化则直接返回，保证 0.5s 轮询也不会反复解析。
    返回是否发生了重新加载。
    """
    global PERIODS, DEFAULT_SCHEDULE, PRACTICE_START, PRACTICE_END
    global PRACTICE_SUBJECTS, PRACTICE_NAME, EVENING_START, EVENING_END
    global EVENING_NAME, SCHOOL_END

    try:
        mtime = TIMETABLE_FILE.stat().st_mtime if TIMETABLE_FILE.exists() else None
    except OSError:
        mtime = None
    if not force and mtime == _config_cache["mtime"]:
        return False
    _config_cache["mtime"] = mtime

    periods = {p: (s, e) for p, (s, e) in BASE_PERIODS.items()}
    schedule = {d: dict(row) for d, row in BASE_SCHEDULE.items()}
    practice = dict(BASE_PRACTICE, subjects=dict(BASE_PRACTICE["subjects"]))
    evening = dict(BASE_EVENING)

    raw = _load_json(TIMETABLE_FILE, {}) if mtime is not None else {}
    if isinstance(raw, dict):
        custom_periods = raw.get("periods")
        if isinstance(custom_periods, dict) and custom_periods:
            parsed = {}
            for key, value in custom_periods.items():
                try:
                    period = int(key)
                    if not isinstance(value, dict):
                        continue
                    start, end = _parse_hm(value["start"]), _parse_hm(value["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if start < end:
                    parsed[period] = (start, end)
            if parsed:
                periods = dict(sorted(parsed.items()))

        custom_schedule = raw.get("schedule")
        if isinstance(custom_schedule, dict) and custom_schedule:
            parsed_schedule = {}
            for day_key, row in custom_schedule.items():
                try:
                    day = int(day_key)
                except (TypeError, ValueError):
                    continue
                if not isinstance(row, dict):
                    continue
                parsed_schedule[day] = {
                    int(p): str(subject).strip()
                    for p, subject in row.items()
                    if str(subject).strip() and str(p).isdigit()
                }
            if parsed_schedule:
                schedule = parsed_schedule

        custom_practice = raw.get("practice")
        if isinstance(custom_practice, dict):
            try:
                p_start = _parse_hm(custom_practice["start"])
                p_end = _parse_hm(custom_practice["end"])
                if p_start < p_end:
                    practice["start"], practice["end"] = p_start, p_end
            except (KeyError, TypeError, ValueError):
                pass
            subjects = custom_practice.get("subjects")
            if isinstance(subjects, dict):
                parsed_subjects = {}
                for day_key, subject in subjects.items():
                    try:
                        day = int(day_key)
                    except (TypeError, ValueError):
                        continue
                    if str(subject).strip():
                        parsed_subjects[day] = str(subject).strip()
                if parsed_subjects:
                    practice["subjects"] = parsed_subjects
            if str(custom_practice.get("name", "")).strip():
                practice["name"] = str(custom_practice["name"]).strip()

        custom_evening = raw.get("evening")
        if isinstance(custom_evening, dict):
            try:
                e_start = _parse_hm(custom_evening["start"])
                e_end = _parse_hm(custom_evening["end"])
                if e_start < e_end:
                    evening["start"], evening["end"] = e_start, e_end
            except (KeyError, TypeError, ValueError):
                pass
            if str(custom_evening.get("name", "")).strip():
                evening["name"] = str(custom_evening["name"]).strip()

    PERIODS = periods
    DEFAULT_SCHEDULE = schedule
    PRACTICE_START = practice["start"]
    PRACTICE_END = practice["end"]
    PRACTICE_SUBJECTS = practice["subjects"]
    PRACTICE_NAME = practice["name"]
    EVENING_START = evening["start"]
    EVENING_END = evening["end"]
    EVENING_NAME = evening["name"]
    SCHOOL_END = EVENING_END
    return True


def reload_config() -> bool:
    """插件保存配置后立即生效（主界面 + 本进程；其他进程按 mtime 自动跟进）。"""
    return _apply_config(force=True)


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
    """当天所有需要提醒的时间块：正课 + 午间小练 + 晚辅。

    每项：{"key", "name", "subject", "start", "end", "kind"}
    key 为正课时是节次 int，小练/晚辅为字符串。
    """
    _apply_config()
    slots = []
    for p, (s, e) in PERIODS.items():
        slots.append({"key": p, "name": f"第{p}节", "subject": get_subject(day, p),
                      "start": s, "end": e, "kind": "period"})
    slots.append({"key": "practice", "name": PRACTICE_NAME,
                  "subject": PRACTICE_SUBJECTS.get(day, "小练"),
                  "start": PRACTICE_START, "end": PRACTICE_END, "kind": "practice"})
    slots.append({"key": "evening", "name": EVENING_NAME, "subject": EVENING_NAME,
                  "start": EVENING_START, "end": EVENING_END, "kind": "evening"})
    slots.sort(key=lambda x: x["start"])
    return slots


def find_current_period(dt: datetime = None):
    """
    根据当前时间判断当前处于哪个课节阶段。
    正课、午间小练（12:25–12:50）、晚辅（17:10–18:10）统一按时间块处理，
    三者都会触发倒计时 / 预备铃窗口。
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

            start_remind = start_dt - timedelta(minutes=REMIND_AHEAD_MINUTES)
            prebell_time = start_dt - timedelta(minutes=PREBELL_AHEAD_MINUTES)
            result["is_counting"] = start_remind <= dt < prebell_time
            result["is_prebell"] = prebell_time <= dt < start_dt
            result["seconds_to_prebell"] = int((prebell_time - dt).total_seconds())
            break

    return result


# 导入时应用一次用户自定义时间表 / 课表
_apply_config(force=True)
