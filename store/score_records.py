"""积分 / 卫生的统一数据层。

实现已迁至 C++ 核心（native/src/store_score.cpp），此处只做转发：
动作名 = "store.score." + 原函数名，本文件不再读写数据文件、不再做统计与行构造。
"""
import json
import os
import threading
from datetime import datetime, time as dtime
from pathlib import Path

from core import native, paths

APP_DIR = paths.app_root()

STUDENT_FILE = APP_DIR / "student_data.txt"
CLASS_FILE = APP_DIR / "class_data.txt"
GROUP_FILE = APP_DIR / "group_data.txt"
HYGIENE_FILE = APP_DIR / "hygiene_data.txt"
STATE_FILE = APP_DIR / "archive_state.json"
LOCK_FILE = APP_DIR / ".archive.lock"
POINTS_BOOK = APP_DIR / "积分记录.xlsx"
HYGIENE_BOOK = APP_DIR / "卫生记录.xlsx"
LOG_DIR = APP_DIR / "logs"
ARCHIVE_LOG = LOG_DIR / "archive.log"

NOON = dtime(12, 0)
TIME_FMT = "%Y-%m-%d %H:%M:%S"


# ===================== 通用工具 =====================
def as_number(value, default=0):
    """兼容历史整数与新小数分值；非法值按默认值处理。"""
    return native.call("store.score.as_number", {"value": value, "default": default})


def fmt_delta(value) -> str:
    """统一分值显示：整数不带小数点，小数正常显示，正数带 + 号。"""
    return native.call("store.score.fmt_delta", {"value": value})


_DATA_LOCK = threading.RLock()


def atomic_write_json(path: Path, data):
    """通用原子写 JSON：核心没有“按任意路径写文件”的动作，这里保留薄封装。

    界面层的周积分快照、班级名单等文件都还走它，故不并入 store.score.*。
    """
    with _DATA_LOCK:
        tmp = path.with_name(path.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise


# ===================== 数据文件读写 =====================
def load_students() -> dict:
    return native.call("store.score.load_students")


def load_classes() -> list:
    """班级列表；class_data.txt 的顺序即展示顺序。"""
    return native.call("store.score.load_classes")


def default_class() -> str:
    """默认班级：优先 class_data.txt 第一个，其次学生数据里的第一个班。"""
    return native.call("store.score.default_class")


def window_title() -> str:
    """主窗口标题；悬浮球靠它定位窗口，必须与主界面保持一致。"""
    return native.call("store.score.window_title")


def save_students(data: dict):
    native.call("store.score.save_students", {"data": data})


def load_groups() -> dict:
    return native.call("store.score.load_groups")


def save_groups(data: dict):
    native.call("store.score.save_groups", {"data": data})


def load_hygiene() -> dict:
    return native.call("store.score.load_hygiene")


def save_hygiene(data: dict):
    native.call("store.score.save_hygiene", {"data": data})


def log(msg: str):
    """归档/重置日志；核心未暴露日志动作，留在宿主侧，失败不影响主流程。"""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime(TIME_FMT)
        with open(ARCHIVE_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except OSError:
        pass


# ===================== 就地修改传入字典的适配 =====================
def _write_back(target: dict, source) -> None:
    """把核心算好的数据写回传入字典，尽量保留子字典 / 子列表的对象身份。

    界面在调用前会持有 self.all_students[cls]、分组字典等引用，直接 clear+update
    会把这些引用变成孤儿，故按层合并。
    """
    if not isinstance(source, dict):
        return
    for key in [k for k in target if k not in source]:
        del target[key]
    for key, value in source.items():
        current = target.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            _write_back(current, value)
        elif isinstance(current, list) and isinstance(value, list):
            current[:] = value
        else:
            target[key] = value


def _sync_students(students: dict) -> None:
    _write_back(students, native.call("store.score.load_students"))


def _sync_groups(groups: dict) -> None:
    _write_back(groups, native.call("store.score.load_groups"))


def _time_arg(value) -> str:
    return value.strftime(TIME_FMT) if hasattr(value, "strftime") else str(value)


def _emit_points_added(**payload) -> None:
    """只走事件总线：插件框架订阅后自行分发，数据层不感知插件与界面。"""
    try:
        from core import plugin_events
        plugin_events.emit("points_added", **payload)
    except Exception:
        pass


# ===================== 积分（按人） =====================
def record_delta(rec: dict):
    """单条记录对总分的贡献（加分正、扣分负）。"""
    # 核心没有单独的 record_delta 动作，单条记录的贡献即只含该记录的个人总分
    return native.call("store.score.student_total", {"info": {"records": [rec]}})


def student_total(info: dict) -> int:
    return native.call("store.score.student_total", {"info": info})


def student_records(info: dict) -> list:
    """取个人记录列表。

    核心只能返回副本，而界面“撤回记录”要对这个列表就地 pop，故保留访问器语义。
    """
    return info.get("records", []) if isinstance(info, dict) else []


def sid_key(sid) -> tuple:
    """学号排序键："2" 排在 "10" 前面，非纯数字的按字符串排。"""
    return native.call("store.score.sid_key", {"sid": sid})


def group_legacy_total(group: dict) -> int:
    """旧版按小组保存的记录（迁移后一般已清空，留作兜底）。"""
    return native.call("store.score.group_legacy_total", {"group": group})


def group_own_records(group: dict) -> list:
    """直接记在“小组”名下的记录（不摊到个人）。"""
    return native.call("store.score.group_own_records", {"group": group})


def group_own_total(group: dict) -> int:
    return native.call("store.score.group_own_total", {"group": group})


def group_total(group: dict, stu: dict) -> int:
    return native.call("store.score.group_total", {"group": group, "stu": stu})


def student_group_map(groups: dict, stu: dict) -> dict:
    """学号 → 小组名。"""
    return native.call("store.score.student_group_map", {"groups": groups, "stu": stu})


def sync_group_totals(students: dict, groups: dict) -> bool:
    """把小组总分同步为组员积分之和（保持与旧版字段兼容）。"""
    changed = native.call("store.score.sync_group_totals",
                          {"students": students, "groups": groups})
    if changed:
        _sync_groups(groups)
    return changed


def migrate_group_records(students: dict, groups: dict) -> bool:
    """把旧版“按小组”的加减分记录迁移到组长名下，保证小组总分不变。"""
    changed = native.call("store.score.migrate_group_records",
                          {"students": students, "groups": groups})
    if changed:
        _sync_students(students)
        _sync_groups(groups)
    return changed


def add_point_records(students: dict, groups: dict, cls: str,
                      sids: list, reason: str, delta) -> int:
    """按人写入加减分记录，返回实际写入人数。"""
    count = native.call("store.score.add_point_records", {
        "students": students, "groups": groups, "cls": cls,
        "sids": list(sids), "reason": reason, "delta": delta,
    })
    if count:
        _sync_students(students)
        _sync_groups(groups)
        _emit_points_added(cls=cls, sids=list(sids), delta=delta, reason=reason)
    return count


def add_group_point_records(groups: dict, students: dict, cls: str,
                            gnames: list, reason: str, delta) -> int:
    """把加减分直接记在小组名下（不记到个人），返回实际写入的小组数。"""
    count = native.call("store.score.add_group_point_records", {
        "groups": groups, "students": students, "cls": cls,
        "gnames": list(gnames), "reason": reason, "delta": delta,
    })
    if count:
        _sync_groups(groups)
        _emit_points_added(cls=cls, sids=[], groups=list(gnames),
                           scope="group", delta=delta, reason=reason)
    return count


def iter_point_records(students: dict, groups: dict, cls: str):
    """遍历某班所有个人积分记录：(小组, 学号, 姓名, 记录)。"""
    return native.call("store.score.iter_point_records",
                       {"students": students, "groups": groups, "cls": cls})


def points_group_rows(students: dict, groups: dict, cls: str) -> list:
    """[(小组, 人数, 总分)]，总分高的在前。"""
    return native.call("store.score.points_group_rows",
                       {"students": students, "groups": groups, "cls": cls})


def points_group_rows_detail(students: dict, groups: dict, cls: str) -> list:
    """[(小组, 人数, 组员积分, 小组专项分, 合计)]，按合计排序。"""
    return native.call("store.score.points_group_rows_detail",
                       {"students": students, "groups": groups, "cls": cls})


def points_member_rows(students: dict, groups: dict, cls: str, gname: str) -> list:
    """[(学号, 姓名, 积分, 是否组长)]。"""
    return native.call("store.score.points_member_rows",
                       {"students": students, "groups": groups,
                        "cls": cls, "gname": gname})


def points_member_records(students: dict, cls: str, sid: str) -> list:
    return native.call("store.score.points_member_records",
                       {"students": students, "cls": cls, "sid": sid})


def point_record_count(students: dict) -> int:
    return native.call("store.score.point_record_count", {"students": students})


# ===================== 卫生（按人） =====================
def hygiene_block(data: dict, cls: str) -> dict:
    return native.call("store.score.hygiene_block", {"data": data, "cls": cls})


def hygiene_group_rows(data: dict, cls: str) -> list:
    """某班级卫生扣分按小组汇总：[(小组, 合计扣分, 记录数)]。"""
    return native.call("store.score.hygiene_group_rows", {"data": data, "cls": cls})


def hygiene_member_rows(data: dict, students: dict, cls: str, gname: str) -> list:
    """[(学号, 姓名, 扣分)]；旧的小组记录（无学号）不归属到个人。"""
    return native.call("store.score.hygiene_member_rows",
                       {"data": data, "students": students, "cls": cls, "gname": gname})


def hygiene_records_for_group(data: dict, cls: str, gname: str) -> list:
    return native.call("store.score.hygiene_records_for_group",
                       {"data": data, "cls": cls, "gname": gname})


def hygiene_group_total(data: dict, cls: str, gname: str) -> int:
    return native.call("store.score.hygiene_group_total",
                       {"data": data, "cls": cls, "gname": gname})


def hygiene_has_records(data: dict, day: str | None = None) -> bool:
    return native.call("store.score.hygiene_has_records", {"data": data, "day": day})


# ===================== XLSX 归档 =====================
def archive_points(students: dict, groups: dict, period_dt: datetime) -> bool:
    return native.call("store.roster.archive_points", {
        "students": students, "groups": groups, "period": _time_arg(period_dt)})


def archive_hygiene(students: dict, data: dict, period_dt: datetime) -> bool:
    return native.call("store.roster.archive_hygiene", {
        "students": students, "data": data, "period": _time_arg(period_dt)})


# ===================== 定时重置 =====================
def last_noon(now: datetime) -> datetime:
    """最近的“中午 12:00”边界（今天 12 点或昨天 12 点）。"""
    text = native.call("store.roster.last_noon", {"now": _time_arg(now)})
    return datetime.strptime(text, TIME_FMT)


def last_monday_noon(now: datetime) -> datetime:
    """最近的“周一中午 12:00”边界。"""
    text = native.call("store.roster.last_monday_noon", {"now": _time_arg(now)})
    return datetime.strptime(text, TIME_FMT)


def reset_hygiene(period_dt: datetime) -> bool:
    """归档并清空卫生记录；归档失败时不清空，等下次重试。"""
    return native.call("store.roster.reset_hygiene", {"period": _time_arg(period_dt)})


def reset_points(period_dt: datetime) -> bool:
    """归档并清空积分记录；归档失败时不清空，等下次重试。"""
    return native.call("store.roster.reset_points", {"period": _time_arg(period_dt)})


def run_scheduled_resets(now: datetime | None = None) -> list:
    """检查并执行到期的重置，返回本次发生的提示文本列表。"""
    args = {"now": _time_arg(now)} if now else {}
    return native.call("store.roster.run_scheduled_resets", args)


def next_reset_text(now: datetime | None = None) -> str:
    """给界面显示的下次重置时间说明。"""
    args = {"now": _time_arg(now)} if now else {}
    return native.call("store.roster.next_reset_text", args)
