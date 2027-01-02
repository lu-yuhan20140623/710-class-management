"""
教师端新风格主界面（ScheduleUIV2）

继承 ui.ScheduleUI 复用全部业务逻辑（tick、调课、插件、悬浮球、局域网、设置、
状态判断等），仅把界面层替换为 ui_tokens 的浅色/深色双主题自绘风格。

配套设计规范：.workbuddy/skills/timetable-ui-design/references/ui-design-spec.md
视觉基准：    .workbuddy/skills/timetable-ui-design/assets/reference-teacher-ui.png

main.py 通过 USE_NEW_UI 开关选择本类；原 ui.py 保持不变，可随时回退。
"""

from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime

from store import schedule_core as sch
from core import prefs as prefs_store
from view import ui_tokens as T
from view.ui_tokens import (WindowShell, Theme, fnt, s, rounded_rect, drop_shadow,
                       gradient_rect, countdown_bar, pill, detect_system_theme)
from view.ui import ScheduleUI
from view.ui_theme import enable_high_dpi, fit_geometry, enable_high_dpi as _ehd
from store.score_records import default_class, window_title


def load_group_scores(limit: int = 0) -> list[tuple[str, int]]:
    """本周小组积分榜（降序）；limit=0 表示返回全部，图表按实际高度决定显示几行。"""
    try:
        from store import score_records as sr
        students = sr.load_students()
        groups = sr.load_groups()
        rows = []
        for cls in dict.fromkeys(list(groups) + list(students)):
            for gname, _count, total in sr.points_group_rows(students, groups, cls):
                rows.append((gname, int(total)))
        if rows:
            rows.sort(key=lambda x: -x[1])
            return rows[:limit] if limit else rows
    except Exception:
        pass
    return []


def load_hygiene_scores(limit: int = 0) -> list[tuple[str, int]]:
    """本周卫生扣分最多的小组，分数为负值（如 -12），供只读页展示。

    limit=0 表示返回全部，具体显示几行由卡片高度决定。
    """
    try:
        from view import hygiene
        rows = []
        for cls in hygiene.class_names():
            for gname, total in hygiene.totals_by_group(cls):
                if int(total) > 0:
                    rows.append((gname, -int(total)))
        if rows:
            rows.sort(key=lambda item: item[1])
            return rows[:limit] if limit else rows
    except Exception:
        pass
    return []


def fmt_mmss(sec: int) -> str:
    return f"{max(0, int(sec)) // 60:02d}:{max(0, int(sec)) % 60:02d}"


# ---------- 文本自适应工具：长名字/多时段都不许被裁掉 ----------
_FONT_CACHE: dict = {}
_FIT_CACHE: dict = {}


def _tkfont(spec: tuple) -> tkfont.Font:
    """按字体描述缓存 Font 对象，避免每秒重绘时反复创建。"""
    key = tuple(spec)
    f = _FONT_CACHE.get(key)
    if f is None:
        f = tkfont.Font(font=spec)
        _FONT_CACHE[key] = f
    return f


def _wrap_lines(text: str, f: tkfont.Font, max_w: float) -> int:
    """模拟 Canvas 按宽度自动换行，返回绘制的行数。"""
    lines, cur = 1, 0.0
    for ch in text:
        w = f.measure(ch)
        if cur and cur + w > max_w:
            lines += 1
            cur = w
        else:
            cur += w
    return lines


def ellipsize(text: str, spec: tuple, max_w: float) -> str:
    """按像素宽度截断并补省略号，保证长名称不会压到右侧数值。"""
    text = str(text or "")
    if max_w <= 0:
        return ""
    f = _tkfont(spec)
    if f.measure(text) <= max_w:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if f.measure(text[:mid] + "…") <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + "…") if lo else "…"


def fit_font(text: str, max_w: float, max_h: float, k: float,
             base: float, minimum: int = 7, bold: bool = False) -> tuple:
    """返回能整段放进 max_w×max_h 的最大字号（自动换行试算，最小不低于 minimum）。"""
    base_i = max(minimum, int(round(base)))
    key = (text, int(max_w), int(max_h), base_i, minimum, bold, round(k, 3))
    hit = _FIT_CACHE.get(key)
    if hit is not None:
        return hit
    spec = fnt("card_subject", k, bold=bold, size=minimum)
    for size in range(base_i, minimum - 1, -1):
        cand = fnt("card_subject", k, bold=bold, size=size)
        f = _tkfont(cand)
        if _wrap_lines(text, f, max_w) * f.metrics("linespace") <= max_h:
            spec = cand
            break
    if len(_FIT_CACHE) > 4000:
        _FIT_CACHE.clear()
    _FIT_CACHE[key] = spec
    return spec


def draw_rank_card(canvas, theme: Theme, k: float, x0, y0, x1, y1,
                   title: str, rows: list[tuple[str, int]], max_rows: int = 0):
    """圆角榜单卡片：按卡片高度决定能放几行，行高均分铺满，长名称自动省略。"""
    t = theme
    r = s(T.RADIUS["card"], k)
    drop_shadow(canvas, x0, y0, x1, y1, r, t, k)
    rounded_rect(canvas, x0, y0, x1, y1, r, fill=t["bg_panel"],
                 outline=t["border"], width=s(1, k))
    pad = s(16, k)
    canvas.create_text(x0 + pad, y0 + pad + s(4, k), text=title,
                       font=fnt("section", k, bold=True),
                       fill=t["text_secondary"], anchor="w")
    area_top = y0 + pad + s(30, k)
    area_bot = y1 - pad
    if area_bot - area_top < s(18, k):
        return
    if not rows:
        canvas.create_text((x0 + x1) / 2, (area_top + area_bot) / 2,
                           text="暂无记录", font=fnt("body", k),
                           fill=t["text_muted"], anchor="center")
        return
    # 行高基准 34；卡片高就多显示几行，卡片矮就压缩行高而不是溢出
    base_row = s(34, k)
    capacity = max(1, int((area_bot - area_top) // base_row))
    if max_rows:
        capacity = min(capacity, max_rows)
    show = rows[:capacity]
    row_h = (area_bot - area_top) / max(1, len(show))
    # 行高相对基准的比例用于缩放字号，大卡片里字不会显得过小
    kk = k * max(0.85, min(1.4, row_h / base_row))
    badge = s(20, kk)
    for idx, (name, score) in enumerate(show):
        cy = area_top + idx * row_h + row_h / 2
        bx0 = x0 + pad
        rounded_rect(canvas, bx0, cy - badge / 2, bx0 + badge, cy + badge / 2,
                     badge / 2, fill=t["accent_soft"] if idx == 0 else t["bg_cell"])
        canvas.create_text(bx0 + badge / 2, cy, text=str(idx + 1),
                           font=fnt("caption", kk, bold=True),
                           fill=t["accent"] if idx == 0 else t["text_secondary"],
                           anchor="center")
        score_spec = fnt("body", kk, bold=True)
        score_w = _tkfont(score_spec).measure(str(score))
        name_spec = fnt("body", kk)
        name_x = bx0 + badge + s(12, kk)
        name_max = max(0, (x1 - pad - score_w - s(8, kk)) - name_x)
        canvas.create_text(name_x, cy, text=ellipsize(name, name_spec, name_max),
                           font=name_spec, fill=t["text_primary"], anchor="w")
        canvas.create_text(x1 - pad, cy, text=str(score),
                           font=score_spec, fill=t["text_primary"], anchor="e")


def _draw_sched_cell(canvas, theme: Theme, k: float, cx0, cy0, cx1, cy1,
                     subject: str, is_hi: bool, base_font: float):
    """固定尺寸课程格：圆角底色 + 自动缩放文字 + 当前课高亮圆点。"""
    t = theme
    bg, fg = t.subject_colors(subject)
    rounded_rect(canvas, cx0, cy0, cx1, cy1, s(T.RADIUS["cell"], k),
                 fill=bg, outline=t["accent"] if is_hi else "",
                 width=max(1, s(1.5, k)) if is_hi else 0)
    pad_in = s(6, k)
    inner_w = max(s(10, k), (cx1 - cx0) - 2 * pad_in)
    if is_hi:
        inner_w = max(s(10, k), inner_w - s(10, k))
    inner_h = max(s(10, k), (cy1 - cy0) - 2 * pad_in)
    if subject:
        spec = fit_font(subject, inner_w, inner_h, k, base=base_font, minimum=6)
        canvas.create_text((cx0 + cx1) / 2, (cy0 + cy1) / 2,
                           text=subject, font=spec, fill=fg,
                           width=inner_w, justify="center", anchor="center")
    if is_hi:
        dr = max(2, s(3, k))
        r = s(13, k)
        canvas.create_oval(cx1 - r - dr, cy0 + s(11, k) - dr,
                           cx1 - r + dr, cy0 + s(11, k) + dr,
                           fill=t["accent"], outline="")


def _draw_schedule_fixed(canvas, theme: Theme, k: float, x0, y0, x1, y1,
                         subject_of, hi, sched: dict, view_state: dict | None) -> dict:
    """关闭「自动适应」后的固定尺寸课表：翻页（paging）或滑动（slide）浏览。"""
    t = theme
    blocks = list(sch.BLOCKS)
    canvas._schedule_controls = {}
    canvas._schedule_scroll = None
    if not blocks or x1 - x0 < s(80, k) or y1 - y0 < s(40, k):
        return {}
    days = sch.WEEKDAY_NAMES[:5]
    n = len(blocks)
    gap = s(T.SPACING["cell_gap"], k)
    c0_w = s(62, k)
    head_h = s(30, k)
    cell_w = s(int(sched.get("cell_w", 120)), k)
    cell_h = s(int(sched.get("cell_h", 64)), k)
    nav = sched.get("nav", "paging")
    state = view_state if isinstance(view_state, dict) else {}
    grid_x0 = x0 + c0_w + gap
    grid_y0 = y0 + head_h + s(2, k)
    content_w = 5 * cell_w + 4 * gap
    content_h = n * cell_h + (n - 1) * gap

    head_spec = fnt("body", k, bold=True,
                    size=max(9, min(15, round(11 * max(0.75, min(1.3, (cell_w / k) / 110.0))))))
    time_size = max(6, min(12, round((cell_h / k) * 0.17)))
    time_spec = fnt("caption", k, size=time_size)
    two_line = cell_h >= 2 * _tkfont(time_spec).metrics("linespace") + s(6, k)
    base_font = max(8.0, min(34.0, (cell_h / k) * 0.30))

    def draw_time_col(ri, cy0, cy1, clip_top=None, clip_bottom=None):
        block = blocks[ri]
        start_txt = f"{block['start']:%H:%M}"
        end_txt = f"{block['end']:%H:%M}"
        line_h = _tkfont(time_spec).metrics("linespace")

        def visible(y):
            if clip_top is not None and y - line_h / 2 < clip_top:
                return False
            if clip_bottom is not None and y + line_h / 2 > clip_bottom:
                return False
            return True

        if two_line:
            ys, ye = cy0 + cell_h * 0.32, cy0 + cell_h * 0.68
            if visible(ys):
                canvas.create_text(x0 + c0_w / 2, ys, text=start_txt,
                                   font=time_spec, fill=t["text_secondary"], anchor="center")
            if visible(ye):
                canvas.create_text(x0 + c0_w / 2, ye, text=end_txt,
                                   font=time_spec, fill=t["text_muted"], anchor="center")
        else:
            ym = (cy0 + cy1) / 2
            if visible(ym):
                canvas.create_text(x0 + c0_w / 2, ym, text=start_txt,
                                   font=time_spec, fill=t["text_secondary"], anchor="center")

    rects = {}

    if nav != "slide":
        footer_h = s(30, k)
        view_y1 = y1 - footer_h - s(4, k)
        avail_w = max(1.0, x1 - grid_x0)
        avail_h = max(1.0, view_y1 - grid_y0)
        fit_cols = max(1, min(5, int((avail_w + gap) // (cell_w + gap))))
        fit_rows = max(1, min(n, int((avail_h + gap) // (cell_h + gap))))
        col_pages = max(1, math.ceil(5 / fit_cols))
        row_pages = max(1, math.ceil(n / fit_rows))
        total_pages = col_pages * row_pages
        page = max(0, min(total_pages - 1, int(state.get("page", 0) or 0)))
        state["page"] = page
        col_page, row_page = page % col_pages, page // col_pages
        start_col, start_row = col_page * fit_cols, row_page * fit_rows
        vis_cols = list(range(start_col, min(5, start_col + fit_cols)))
        vis_rows = list(range(start_row, min(n, start_row + fit_rows)))

        # 表头
        canvas.create_text(x0 + c0_w / 2, y0 + head_h / 2,
                           text=ellipsize("时间", head_spec, c0_w - s(6, k)),
                           font=head_spec, fill=t["text_secondary"], anchor="center")
        for di in vis_cols:
            cx0 = grid_x0 + (di - start_col) * (cell_w + gap)
            cx1 = cx0 + cell_w
            label = days[di].replace("星期", "周")
            canvas.create_text((cx0 + cx1) / 2, y0 + head_h / 2,
                               text=ellipsize(label, head_spec, (cx1 - cx0) - s(6, k)),
                               font=head_spec, fill=t["text_secondary"], anchor="center")

        for ri in vis_rows:
            cy0 = grid_y0 + (ri - start_row) * (cell_h + gap)
            cy1 = cy0 + cell_h
            draw_time_col(ri, cy0, cy1)
            block = blocks[ri]
            for di in vis_cols:
                cx0 = grid_x0 + (di - start_col) * (cell_w + gap)
                cx1 = cx0 + cell_w
                subject = subject_of(di, block["id"]) or ""
                is_hi = hi == (di, block["id"])
                _draw_sched_cell(canvas, t, k, cx0, cy0, cx1, cy1,
                                 subject, is_hi, base_font)
                rects[(di, block["id"])] = (cx0, cy0, cx1, cy1)

        if total_pages > 1:
            btn_h = max(s(20, k), min(s(26, k), footer_h - s(6, k)))
            cap_spec = fnt("caption", k)
            cap_bold = fnt("caption", k, bold=True)
            cap_line = _tkfont(cap_spec).metrics("linespace")
            btn_w = max(s(78, k), _tkfont(cap_bold).measure("‹ 上一页") + s(20, k))
            label_txt = f"第 {page + 1} / {total_pages} 页"
            label_w = max(s(92, k),
                          _tkfont(cap_spec).measure(f"第 {total_pages} / {total_pages} 页") + s(16, k))
            gap2 = s(8, k)
            fy1 = y1 - s(4, k)
            fy0 = fy1 - btn_h
            group_w = btn_w * 2 + label_w + 2 * gap2
            gx = (x0 + x1 - group_w) / 2
            prev_rect = (gx, fy0, gx + btn_w, fy1)
            next_rect = (gx + btn_w + gap2 + label_w + gap2, fy0,
                         gx + btn_w * 2 + label_w + 2 * gap2, fy1)

            def pager_btn(rect, text, enabled):
                fg = t["text_primary"] if enabled else t["text_muted"]
                rounded_rect(canvas, rect[0], rect[1], rect[2], rect[3],
                             s(T.RADIUS["button"], k), fill=t["bg_panel"],
                             outline=t["border"], width=s(1, k))
                canvas.create_text((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2,
                                   text=text, font=cap_bold,
                                   fill=fg, anchor="center")

            pager_btn(prev_rect, "‹ 上一页", page > 0)
            pager_btn(next_rect, "下一页 ›", page < total_pages - 1)
            canvas.create_text((x0 + x1) / 2, (fy0 + fy1) / 2,
                               text=label_txt, font=cap_spec,
                               fill=t["text_secondary"], anchor="center")
            canvas._schedule_controls = {
                "prev_page": prev_rect,
                "next_page": next_rect,
                "page_total": total_pages,
            }
        return rects

    # ---- 滑动模式 ----
    sb = s(8, k)
    need_w = content_w > max(1.0, x1 - grid_x0)
    need_h = content_h > max(1.0, y1 - grid_y0)
    for _ in range(2):
        av_w = max(1.0, x1 - grid_x0 - (sb if need_w else 0))
        av_h = max(1.0, y1 - grid_y0 - (sb if need_h else 0))
        need_w = content_w > av_w
        need_h = content_h > av_h
    avail_w = max(1.0, x1 - grid_x0 - (sb if need_w else 0))
    avail_h = max(1.0, y1 - grid_y0 - (sb if need_h else 0))
    view_x1, view_y1 = grid_x0 + avail_w, grid_y0 + avail_h
    max_x = max(0.0, content_w - avail_w)
    max_y = max(0.0, content_h - avail_h)
    try:
        x_off = max(0.0, min(max_x, float(state.get("x_off", 0) or 0)))
        y_off = max(0.0, min(max_y, float(state.get("y_off", 0) or 0)))
    except (TypeError, ValueError):
        x_off = y_off = 0.0
    state["x_off"], state["y_off"] = x_off, y_off

    for ri, block in enumerate(blocks):
        cy0 = grid_y0 + ri * (cell_h + gap) - y_off
        cy1 = cy0 + cell_h
        if cy1 <= grid_y0 or cy0 >= view_y1:
            continue
        for di in range(5):
            cx0 = grid_x0 + di * (cell_w + gap) - x_off
            cx1 = cx0 + cell_w
            if cx1 <= grid_x0 or cx0 >= view_x1:
                continue
            subject = subject_of(di, block["id"]) or ""
            is_hi = hi == (di, block["id"])
            _draw_sched_cell(canvas, t, k, cx0, cy0, cx1, cy1,
                             subject, is_hi, base_font)
            rx0, rx1 = max(cx0, grid_x0), min(cx1, view_x1)
            ry0, ry1 = max(cy0, grid_y0), min(cy1, view_y1)
            if rx1 - rx0 > 2 and ry1 - ry0 > 2:
                rects[(di, block["id"])] = (rx0, ry0, rx1, ry1)

    # 遮住滚入表头 / 时间列下方以及视口之外的溢出部分，再在上层重绘固定表头、时间列与滚动条
    cw = max(x1, canvas.winfo_width())
    ch = max(y1, canvas.winfo_height())
    mask = t["bg_window"]
    canvas.create_rectangle(0, 0, cw + 1, grid_y0, fill=mask, outline="")
    canvas.create_rectangle(0, 0, grid_x0, ch + 1, fill=mask, outline="")
    canvas.create_rectangle(view_x1, 0, cw + 1, ch + 1, fill=mask, outline="")
    canvas.create_rectangle(0, view_y1, cw + 1, ch + 1, fill=mask, outline="")
    canvas.create_text(x0 + c0_w / 2, y0 + head_h / 2,
                       text=ellipsize("时间", head_spec, c0_w - s(6, k)),
                       font=head_spec, fill=t["text_secondary"], anchor="center")
    for di in range(5):
        cx0 = grid_x0 + di * (cell_w + gap) - x_off
        cx1 = cx0 + cell_w
        if cx1 <= grid_x0 or cx0 >= view_x1:
            continue
        cx0c, cx1c = max(cx0, grid_x0), min(cx1, view_x1)
        if cx1c - cx0c < s(8, k):
            continue
        label = days[di].replace("星期", "周")
        canvas.create_text((cx0c + cx1c) / 2, y0 + head_h / 2,
                           text=ellipsize(label, head_spec, (cx1c - cx0c) - s(6, k)),
                           font=head_spec, fill=t["text_secondary"], anchor="center")
    for ri in range(n):
        cy0 = grid_y0 + ri * (cell_h + gap) - y_off
        cy1 = cy0 + cell_h
        if cy1 <= grid_y0 or cy0 >= view_y1:
            continue
        draw_time_col(ri, cy0, cy1, grid_y0, view_y1)

    scroll = {"v": None, "h": None}
    if max_y > 0:
        track_x0, track_x1 = x1 - sb + s(2, k), x1 - s(1, k)
        t0, t1 = grid_y0, view_y1
        thumb_h = max(s(18, k), (t1 - t0) * (avail_h / content_h))
        travel = max(1.0, (t1 - t0) - thumb_h)
        ty = t0 + travel * (y_off / max_y)
        rounded_rect(canvas, track_x0, t0, track_x1, t1, sb / 2, fill=t["bg_cell"])
        rounded_rect(canvas, track_x0, ty, track_x1, ty + thumb_h, sb / 2,
                     fill=t["text_muted"])
        scroll["v"] = {"track": (track_x0, t0, track_x1, t1),
                       "thumb": (track_x0, ty, track_x1, ty + thumb_h),
                       "max_off": max_y, "travel": travel, "axis": "y"}
    if max_x > 0:
        track_y0, track_y1 = y1 - sb + s(2, k), y1 - s(1, k)
        t0, t1 = grid_x0, view_x1
        thumb_w = max(s(18, k), (t1 - t0) * (avail_w / content_w))
        travel = max(1.0, (t1 - t0) - thumb_w)
        tx = t0 + travel * (x_off / max_x)
        rounded_rect(canvas, t0, track_y0, t1, track_y1, sb / 2, fill=t["bg_cell"])
        rounded_rect(canvas, tx, track_y0, tx + thumb_w, track_y1, sb / 2,
                     fill=t["text_muted"])
        scroll["h"] = {"track": (t0, track_y0, t1, track_y1),
                       "thumb": (tx, track_y0, tx + thumb_w, track_y1),
                       "max_off": max_x, "travel": travel, "axis": "x"}
    canvas._schedule_scroll = scroll
    return rects


def draw_schedule_grid(canvas, theme: Theme, k: float, x0, y0, x1, y1,
                       subject_of, hi=None, sched_prefs: dict | None = None,
                       view_state: dict | None = None) -> dict:
    """把整周课表画进指定区域。

    默认（auto_fit=True）行数取全部时段，行高与字号随「时段数量 / 可用高度」自适应，
    科目名过长时自动换行并逐格缩小字号，保证不裁切、不重叠。
    关闭自动适应后走固定尺寸（cell_w × cell_h）+ 翻页 / 滑动。
    返回 {(day, block_id): (x0, y0, x1, y1)} 供点击命中测试。
    """
    if sched_prefs and not sched_prefs.get("auto_fit", True):
        return _draw_schedule_fixed(canvas, theme, k, x0, y0, x1, y1,
                                    subject_of, hi, sched_prefs, view_state)
    canvas._schedule_controls = {}
    canvas._schedule_scroll = None
    t = theme
    blocks = list(sch.BLOCKS)
    if not blocks or x1 - x0 < s(80, k) or y1 - y0 < s(40, k):
        return {}
    days = sch.WEEKDAY_NAMES[:5]
    n = len(blocks)
    gap = s(T.SPACING["cell_gap"], k)
    c0_w = s(62, k)
    head_h = s(30, k)
    col_w = max(1.0, (x1 - x0 - c0_w - 5 * gap) / 5)
    grid_y = y0 + head_h + s(2, k)
    cell_h = max(1.0, (y1 - grid_y - (n - 1) * gap) / max(1, n))
    # 以 96dpi 下 52px 一行为 1 倍基准，限制在 0.6~1.45 倍
    kg = max(0.6, min(1.45, (cell_h / k) / 52.0))
    head_spec = fnt("body", k, bold=True, size=max(9, min(15, round(11 * kg))))
    time_spec = fnt("caption", k, size=max(6, min(12, round(9 * kg))))
    time_line = _tkfont(time_spec).metrics("linespace")
    two_line = cell_h >= 2 * time_line + s(6, k)
    for ci, label in enumerate(["时间"] + [d.replace("星期", "周") for d in days]):
        if ci == 0:
            cx0, cx1 = x0, x0 + c0_w
        else:
            cx0 = x0 + c0_w + gap + (ci - 1) * (col_w + gap)
            cx1 = cx0 + col_w
        canvas.create_text((cx0 + cx1) / 2, y0 + head_h / 2,
                           text=ellipsize(label, head_spec, (cx1 - cx0) - s(6, k)),
                           font=head_spec, fill=t["text_secondary"], anchor="center")
    rects = {}
    pad_in = s(6, k)
    for ri, block in enumerate(blocks):
        cy0 = grid_y + ri * (cell_h + gap)
        cy1 = cy0 + cell_h
        start_txt = f"{block['start']:%H:%M}"
        end_txt = f"{block['end']:%H:%M}"
        if two_line:
            canvas.create_text(x0 + c0_w / 2, cy0 + cell_h * 0.32, text=start_txt,
                               font=time_spec, fill=t["text_secondary"], anchor="center")
            canvas.create_text(x0 + c0_w / 2, cy0 + cell_h * 0.68, text=end_txt,
                               font=time_spec, fill=t["text_muted"], anchor="center")
        else:
            canvas.create_text(x0 + c0_w / 2, (cy0 + cy1) / 2, text=start_txt,
                               font=time_spec, fill=t["text_secondary"], anchor="center")
        for di in range(5):
            cx0 = x0 + c0_w + gap + di * (col_w + gap)
            cx1 = cx0 + col_w
            subject = subject_of(di, block["id"]) or ""
            bg, fg = t.subject_colors(subject)
            is_hi = hi == (di, block["id"])
            rounded_rect(canvas, cx0, cy0, cx1, cy1, s(T.RADIUS["cell"], k),
                         fill=bg, outline=t["accent"] if is_hi else "",
                         width=max(1, s(1.5, k)) if is_hi else 0)
            inner_w = max(s(10, k), col_w - 2 * pad_in)
            if is_hi:      # 右上角有高亮圆点，文字宽度收一点避免压住
                inner_w = max(s(10, k), inner_w - s(10, k))
            inner_h = max(s(10, k), cell_h - s(6, k))
            if subject:
                spec = fit_font(subject, inner_w, inner_h, k,
                                base=14 * kg, minimum=7)
                canvas.create_text((cx0 + cx1) / 2, (cy0 + cy1) / 2,
                                   text=subject, font=spec, fill=fg,
                                   width=inner_w, justify="center", anchor="center")
            if is_hi:
                dr = s(3, k)
                canvas.create_oval(cx1 - s(13, k) - dr, cy0 + s(11, k) - dr,
                                   cx1 - s(13, k) + dr, cy0 + s(11, k) + dr,
                                   fill=t["accent"], outline="")
            rects[(di, block["id"])] = (cx0, cy0, cx1, cy1)
    return rects


def _hi_cell(info: dict):
    """当前或下一节课的格子，用于高亮。"""
    if info.get("day", -1) < 0:
        return None
    if info.get("state") == "in_class" and isinstance(info.get("current_period"), int):
        return (info["day"], info["current_period"])
    if info.get("state") in ("before_class", "between_class") \
            and isinstance(info.get("next_period"), int):
        return (info["day"], info["next_period"])
    return None


def _prev_slot_end(info: dict, now: datetime):
    """下一节课之前那个时间块的结束时间（用于算出课间/课前窗口的总时长）。"""
    day = info.get("day", -1)
    next_start = info.get("next_start")
    if day < 0 or not next_start:
        return None
    try:
        slots = sch.day_slots(day)
    except Exception:
        return None
    for idx, slot in enumerate(slots):
        if datetime.combine(now.date(), slot["start"]) == next_start:
            if idx > 0:
                return datetime.combine(now.date(), slots[idx - 1]["end"])
            return None
    return None


def _left_ratio(info: dict, now: datetime) -> float:
    """真实倒计时比例 = 剩余时间 / 全程时间；无有效目标时返回 0（整条灰化）。"""
    if info.get("disabled") or info.get("day", -1) < 0:
        return 0.0
    state = info.get("state")
    if state == "in_class":
        s_t, e_t = info.get("current_start"), info.get("current_end")
        if not (s_t and e_t):
            return 0.0
        s_dt = datetime.combine(now.date(), s_t)
        e_dt = datetime.combine(now.date(), e_t)
        total = (e_dt - s_dt).total_seconds()
        left = (e_dt - now).total_seconds()
        return max(0.0, min(1.0, left / total)) if total > 0 else 0.0
    if state in ("before_class", "between_class"):
        next_start = info.get("next_start")
        if not next_start:
            return 0.0
        left = max(0.0, float(info.get("seconds_to_next", 0)))
        prev_end = _prev_slot_end(info, now)
        window = (next_start - prev_end).total_seconds() if prev_end else 30 * 60
        total = max(window, left, 1.0)
        return max(0.0, min(1.0, left / total))
    return 0.0


class TeacherPage(tk.Canvas):
    """教师端主页面：整页 Canvas 自绘，每秒由 _tick 触发 refresh 更新。"""

    def __init__(self, parent, ui, theme: Theme, k: float, **kw):
        super().__init__(parent, bg=theme["bg_window"], bd=0,
                         highlightthickness=0, **kw)
        self.ui = ui
        self.theme = theme
        self.k = k
        self._cell_rects = {}      # (day, period) -> (x0,y0,x1,y1)
        self._btn_rects = {}       # key -> (x0,y0,x1,y1)
        self._page_controls = {}
        self._scroll_meta = {}
        self._sched_state = {}
        self._sched_key = None
        self._drag_bar = None
        self._schedule_rect = (0, 0, 0, 0)
        self.bind("<Configure>", lambda e: self.render())
        self.bind("<Button-1>", self._on_click)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Shift-MouseWheel>", self._on_wheel)

    def _bar_at(self, x, y):
        """命中滑动模式滚动条：返回 (轴, 元数据, 是否在滑块上)。"""
        for axis in ("v", "h"):
            meta = self._scroll_meta.get(axis)
            if not meta:
                continue
            tr = meta.get("track")
            if not tr:
                continue
            if tr[0] - 2 <= x <= tr[2] + 2 and tr[1] - 2 <= y <= tr[3] + 2:
                th = meta.get("thumb", tr)
                in_thumb = th[0] <= x <= th[2] and th[1] <= y <= th[3]
                return axis, meta, in_thumb
        return None

    def _on_click(self, event):
        x, y = event.x, event.y
        # 1) 滑动模式滚动条（先于课程格判断，避免误触调课菜单）
        bar = self._bar_at(x, y)
        if bar is not None:
            axis, meta, in_thumb = bar
            key = "y_off" if axis == "v" else "x_off"
            if in_thumb:
                self._drag_bar = {
                    "axis": axis, "meta": meta,
                    "start": (x, y),
                    "start_off": float(self._sched_state.get(key, 0) or 0),
                }
            else:
                tr, th = meta["track"], meta.get("thumb", meta["track"])
                if axis == "v":
                    pos, th_len = y - tr[1], th[3] - th[1]
                else:
                    pos, th_len = x - tr[0], th[2] - th[0]
                ratio = max(0.0, min(1.0, (pos - th_len / 2) / max(1.0, meta.get("travel", 1.0))))
                self._sched_state[key] = ratio * meta.get("max_off", 0.0)
                self.render()
            return
        # 2) 翻页按钮
        for key in ("prev_page", "next_page"):
            rect = self._page_controls.get(key)
            if rect and rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
                total = int(self._page_controls.get("page_total", 1) or 1)
                page = int(self._sched_state.get("page", 0) or 0)
                page += -1 if key == "prev_page" else 1
                self._sched_state["page"] = max(0, min(total - 1, page))
                self.render()
                return
        # 3) 课程格
        for (day, period), (x0, y0, x1, y1) in self._cell_rects.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.ui._on_cell_click(event, day, period, None)
                return
        # 4) 右侧功能按钮
        for key, (x0, y0, x1, y1) in self._btn_rects.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                handlers = {"score": self.ui._open_student_score,
                            "hygiene": self.ui._open_hygiene,
                            "settings": self.ui._open_settings}
                if key == "more":
                    # 以「⋯」按钮左上角（屏幕坐标）为锚点，菜单向上展开贴在按钮上方
                    self.ui._open_more_menu(anchor=(self.winfo_rootx() + x0,
                                                    self.winfo_rooty() + y0))
                else:
                    handlers.get(key, lambda: None)()
                return

    def _on_drag(self, event):
        drag = self._drag_bar
        if not drag:
            return
        axis, meta = drag["axis"], drag["meta"]
        delta = (event.y - drag["start"][1]) if axis == "v" else (event.x - drag["start"][0])
        travel = max(1.0, float(meta.get("travel", 1.0) or 1.0))
        off = drag["start_off"] + delta / travel * float(meta.get("max_off", 0.0) or 0.0)
        self._sched_state["y_off" if axis == "v" else "x_off"] = off
        self.render()

    def _on_release(self, _event=None):
        self._drag_bar = None

    def _on_wheel(self, event):
        if self._drag_bar:
            return
        sched = prefs_store.schedule()
        if sched.get("auto_fit", True) or sched.get("nav") != "slide":
            return
        if not self._scroll_meta:
            return
        delta = getattr(event, "delta", 0)
        if not delta:
            return
        horizontal = bool(getattr(event, "state", 0) & 0x0001)
        axis = "h" if horizontal else "v"
        meta = self._scroll_meta.get(axis)
        if not meta:
            axis = "v" if axis == "h" else "h"
            meta = self._scroll_meta.get(axis)
        if not meta:
            return
        step = s(64, self.k) * (-delta / 120.0)
        key = "x_off" if axis == "h" else "y_off"
        cur = float(self._sched_state.get(key, 0) or 0)
        self._sched_state[key] = cur + step
        self.render()
        return "break"

    def render(self):
        self.delete("all")
        self.configure(bg=self.theme["bg_window"])
        self._cell_rects.clear()
        self._btn_rects.clear()
        self._page_controls = {}
        self._scroll_meta = {}
        w, h = self.winfo_width(), self.winfo_height()
        if w < 100 or h < 100:
            return
        self._render_teacher(w, h)

    def _draw_schedule(self, x0, y0, x1, y1, info: dict):
        sched = prefs_store.schedule()
        key = (sched.get("auto_fit"), sched.get("nav"),
               sched.get("cell_w"), sched.get("cell_h"))
        if key != self._sched_key:
            self._sched_key = key
            self._sched_state = {}
            self._drag_bar = None
        self._schedule_rect = (x0, y0, x1, y1)
        self._cell_rects = draw_schedule_grid(
            self, self.theme, self.k, x0, y0, x1, y1,
            self.ui.backend.get_subject, _hi_cell(info),
            sched_prefs=sched, view_state=self._sched_state)
        self._page_controls = getattr(self, "_schedule_controls", {}) or {}
        self._scroll_meta = getattr(self, "_schedule_scroll", None) or {}

    def _draw_countdown(self, x0, y0, x1, y1, info: dict):
        t, k = self.theme, self.k
        r = s(T.RADIUS["card"], k)
        drop_shadow(self, x0, y0, x1, y1, r, t, k)
        gradient_rect(self, x0, y0, x1, y1,
                      t["countdown_bg_top"], t["countdown_bg_bottom"],
                      horizontal=False, r=r, steps=48)
        pad = s(18, k)
        day = info.get("day", -1)
        disabled = info.get("disabled", False)

        now = sch.now()
        if disabled:
            head, warn, big, sub = "程序已禁用", "暂停", "禁用中", info.get("disabled_note", "")
        elif day < 0:
            head, warn, big, sub = "周末 · 无课", "休息", "—", "好好休息！"
        elif info.get("state") == "in_class":
            head = f"距离「{info.get('current_subject', '')}」下课"
            warn = "上课中"
            s_t, e_t = info.get("current_start"), info.get("current_end")
            sub = f"{info.get('current_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            if s_t and e_t:
                left = max(0, (datetime.combine(now.date(), e_t) - now).total_seconds())
                big = fmt_mmss(left)
            else:
                big = "上课中"
        elif info.get("state") in ("before_class", "between_class"):
            head = f"距离「{info.get('next_subject', '')}」上课"
            warn = "预备铃" if info.get("is_prebell") else ("倒计时" if info.get("is_counting") else "课间")
            s_t, e_t = info.get("next_start"), info.get("next_end")
            sub = f"{info.get('next_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            if info.get("is_counting"):
                big = fmt_mmss(info.get("seconds_to_prebell", 0))
            elif info.get("is_prebell"):
                big = "预备铃已响"
            else:
                big = "—"
        else:  # after_school
            head, warn, big, sub = "已放学", "今日结束", "—", "完成作业 · 早点休息"
        left_ratio = _left_ratio(info, now)

        head_spec = fnt("caption", k)
        pw, ph = s(66, k), s(22, k)
        pill_x0 = x1 - pad - pw
        head_max = (pill_x0 - s(10, k)) - (x0 + pad)
        self.create_text(x0 + pad, y0 + pad + s(6, k),
                         text=ellipsize(head, head_spec, head_max),
                         font=head_spec, fill=t["countdown_text_dim"], anchor="w")
        pill(self, pill_x0, y0 + pad - s(2, k), x1 - pad, y0 + pad - s(2, k) + ph,
             warn, t["warn_soft"], t["warn"], fnt("caption", k, bold=True))
        # 大数字/副标题字号随卡片高度自适应，卡片变高变大时字同步放大
        kh = max(0.7, min(1.4, (y1 - y0) / s(168, k)))
        big_spec = fnt("display", k, bold=True, mono=big[:1].isdigit(),
                       size=max(16, min(64, round(40 * kh))))
        big_line = _tkfont(big_spec).metrics("linespace")
        # 只有 MM:SS 用等宽字体，文字状态（无课/上课中）用常规字体更协调
        text_top = y0 + pad + s(28, k)
        text_bottom = y1 - s(26, k)
        center_y = (text_top + text_bottom) / 2 + big_line * 0.12
        self.create_text(x0 + pad, center_y,
                         text=ellipsize(big, big_spec, (x1 - pad) - (x0 + pad)),
                         font=big_spec, fill=t["countdown_text"], anchor="w")
        sub_spec = fnt("caption", k, size=max(8, min(13, round(10 * kh))))
        sub_y = center_y + big_line * 0.62
        if sub_y <= y1 - s(20, k):
            self.create_text(x0 + pad, sub_y,
                             text=ellipsize(sub, sub_spec, (x1 - pad) - (x0 + pad)),
                             font=sub_spec, fill=t["countdown_text_dim"], anchor="w")
        pb_y = y1 - s(20, k)
        countdown_bar(self, x0 + pad, pb_y, x1 - pad, pb_y + s(5, k),
                      left_ratio, t["progress_from"], t["progress_to"],
                      t["progress_track"], r=s(2.5, k))

    def _draw_rank_card(self, x0, y0, x1, y1, title, rows, max_rows=0):
        draw_rank_card(self, self.theme, self.k, x0, y0, x1, y1,
                       title, rows, max_rows=max_rows)

    def _render_teacher(self, w, h):
        t, k = self.theme, self.k
        info = self.ui.backend.get_state()
        pad = s(T.SPACING["pad_x"], k)
        top = s(10, k)
        split_x = int(w * 0.65)
        self.create_line(split_x, top, split_x, h - s(10, k),
                         fill=t["border"], width=s(1, k))
        self._draw_schedule(pad, top + s(8, k), split_x - pad, h - s(14, k), info)

        rx0, rx1 = split_x + pad, w - pad
        now = datetime.now()
        self.create_text(rx0, top + s(18, k), text=now.strftime("%Y-%m-%d"),
                         font=fnt("body", k), fill=t["text_secondary"], anchor="w")
        self.create_text(rx1, top + s(18, k), text=now.strftime("%H:%M"),
                         font=fnt("clock", k, bold=True), fill=t["text_primary"], anchor="e")

        # 底部区（按钮 + 状态胶囊）贴在窗口底部，中间区域全部留给倒计时与积分榜
        card_gap = s(T.SPACING["card_gap"], k)
        btn_h = s(44, k)
        foot_h = s(26, k)
        foot_y = h - s(14, k) - foot_h
        btn_y = foot_y - s(10, k) - btn_h
        body_y0 = top + s(46, k)
        body_y1 = btn_y - card_gap
        avail = max(s(120, k), body_y1 - body_y0)
        # 倒计时占比约 1/3，高度有上下限；剩余高度全部给积分榜（行数随高度增加）
        cd_h = max(s(120, k), min(s(230, k), avail * 0.34))
        cd_h = min(cd_h, max(s(96, k), avail - s(96, k)))
        self._draw_countdown(rx0, body_y0, rx1, body_y0 + cd_h, info)
        rank_y = body_y0 + cd_h + card_gap
        self._draw_rank_card(rx0, rank_y, rx1, body_y1,
                             "本周小组积分", load_group_scores())

        # 教师端右侧仅「积分 / 卫生 / 设置」三个入口
        gap = s(10, k)
        bw = (rx1 - rx0 - 2 * gap) / 3
        specs = [("积分", "primary", "score"),
                 ("卫生", "secondary", "hygiene"),
                 ("设置", "secondary", "settings")]
        for i, (label, style, key) in enumerate(specs):
            bx0 = rx0 + i * (bw + gap)
            bx1 = bx0 + bw
            fill = t["accent"] if style == "primary" else t["bg_panel"]
            fg = t["text_on_accent"] if style == "primary" else t["text_primary"]
            rounded_rect(self, bx0, btn_y, bx1, btn_y + btn_h, s(T.RADIUS["button"], k),
                         fill=fill, outline="" if style == "primary" else t["border"],
                         width=s(1, k))
            self.create_text((bx0 + bx1) / 2, btn_y + btn_h / 2, text=label,
                             font=fnt("body", k, bold=True), fill=fg, anchor="center")
            self._btn_rects[key] = (bx0, btn_y, bx1, btn_y + btn_h)

        # 底部：后台服务状态胶囊 + 「⋯」更多功能入口（收拢值日生任命 / 插件 / 调试等）
        pill_w = min(s(148, k), (rx1 - rx0) - s(56, k))
        pill(self, rx0, foot_y, rx0 + pill_w, foot_y + foot_h,
             "后台服务运行中", t["success_soft"], t["success"],
             fnt("caption", k, bold=True), dot=True, dot_color=t["success"])
        more_r = s(13, k)
        mx, my = rx1 - more_r, foot_y + foot_h / 2
        self.create_oval(mx - more_r, my - more_r, mx + more_r, my + more_r,
                         fill=t["bg_cell"], outline=t["border"], width=s(1, k))
        self.create_text(mx, my - s(1, k), text="⋯",
                         font=fnt("body", k, bold=True),
                         fill=t["text_secondary"], anchor="center")
        self._btn_rects["more"] = (mx - more_r, my - more_r,
                                   mx + more_r, my + more_r)


class ViewerPage(tk.Canvas):
    """查看信息只读页：课表 + 倒计时 + 小组积分，无任何按钮与交互入口。"""

    def __init__(self, parent, theme: Theme, k: float, **kw):
        super().__init__(parent, bg=theme["bg_window"], bd=0,
                         highlightthickness=0, **kw)
        self.theme = theme
        self.k = k
        self.bind("<Configure>", lambda e: self.render())

    def render(self):
        self.delete("all")
        self.configure(bg=self.theme["bg_window"])
        w, h = self.winfo_width(), self.winfo_height()
        if w < 100 or h < 100:
            return
        t, k = self.theme, self.k
        pad = s(T.SPACING["pad_x"], k)
        top = s(10, k)
        split_x = int(w * 0.65)
        self.create_line(split_x, top, split_x, h - s(10, k),
                         fill=t["border"], width=s(1, k))
        # 只读课表：直接读 schedule_core，无点击交互
        self._draw_schedule(pad, top + s(8, k), split_x - pad, h - s(14, k))
        rx0, rx1 = split_x + pad, w - pad
        now = datetime.now()
        self.create_text(rx0, top + s(18, k), text=now.strftime("%Y-%m-%d"),
                         font=fnt("body", k), fill=t["text_secondary"], anchor="w")
        self.create_text(rx1, top + s(18, k), text=now.strftime("%H:%M"),
                         font=fnt("clock", k, bold=True), fill=t["text_primary"], anchor="e")
        # 倒计时 + 两张榜单按可用高度等比分配，窗口变大时内容跟着铺满
        card_gap = s(T.SPACING["card_gap"], k)
        body_y0 = top + s(46, k)
        body_y1 = h - s(16, k)
        avail = max(s(160, k), body_y1 - body_y0)
        cd_h = max(s(110, k), min(s(230, k), avail * 0.32))
        self._draw_countdown(rx0, body_y0, rx1, body_y0 + cd_h)
        forms = body_y1 - (body_y0 + cd_h) - card_gap
        if forms >= s(150, k):
            half = (forms - card_gap) / 2
            rank_y = body_y0 + cd_h + card_gap
            draw_rank_card(self, t, k, rx0, rank_y, rx1, rank_y + half,
                           "本周小组积分", load_group_scores())
            draw_rank_card(self, t, k, rx0, rank_y + half + card_gap, rx1, body_y1,
                           "本周卫生扣分", load_hygiene_scores())
        elif forms > s(80, k):
            draw_rank_card(self, t, k, rx0, body_y0 + cd_h + card_gap, rx1, body_y1,
                           "本周小组积分", load_group_scores())

    def _draw_schedule(self, x0, y0, x1, y1):
        draw_schedule_grid(self, self.theme, self.k, x0, y0, x1, y1,
                           sch.get_subject, _hi_cell(sch.find_current_period()))

    def _draw_countdown(self, x0, y0, x1, y1):
        t, k = self.theme, self.k
        r = s(T.RADIUS["card"], k)
        drop_shadow(self, x0, y0, x1, y1, r, t, k)
        gradient_rect(self, x0, y0, x1, y1,
                      t["countdown_bg_top"], t["countdown_bg_bottom"],
                      horizontal=False, r=r, steps=48)
        pad = s(18, k)
        info = sch.find_current_period()
        day = info.get("day", -1)
        now = sch.now()
        if day < 0:
            head, big, sub = "周末 · 无课", "—", "好好休息！"
        elif info.get("state") == "in_class":
            head = f"距离「{info.get('current_subject', '')}」下课"
            s_t, e_t = info.get("current_start"), info.get("current_end")
            sub = f"{info.get('current_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            if s_t and e_t:
                left = max(0, (datetime.combine(now.date(), e_t) - now).total_seconds())
                big = fmt_mmss(left)
            else:
                big = "上课中"
        else:
            head = f"距离「{info.get('next_subject', '')}」上课"
            s_t, e_t = info.get("next_start"), info.get("next_end")
            sub = f"{info.get('next_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            big = fmt_mmss(info.get("seconds_to_next", 0)) if info.get("is_counting") else "—"
        left_ratio = _left_ratio(info, now)
        head_spec = fnt("caption", k)
        pw, ph = s(58, k), s(22, k)
        pill_x0 = x1 - pad - pw
        head_max = (pill_x0 - s(10, k)) - (x0 + pad)
        self.create_text(x0 + pad, y0 + pad + s(6, k),
                         text=ellipsize(head, head_spec, head_max),
                         font=head_spec, fill=t["countdown_text_dim"], anchor="w")
        pill(self, pill_x0, y0 + pad - s(2, k), x1 - pad, y0 + pad - s(2, k) + ph,
             "只读", t["warn_soft"], t["warn"], fnt("caption", k, bold=True))
        kh = max(0.7, min(1.4, (y1 - y0) / s(168, k)))
        big_spec = fnt("display", k, bold=True, mono=big[:1].isdigit(),
                       size=max(16, min(64, round(40 * kh))))
        big_line = _tkfont(big_spec).metrics("linespace")
        text_top = y0 + pad + s(28, k)
        text_bottom = y1 - s(26, k)
        center_y = (text_top + text_bottom) / 2 + big_line * 0.12
        self.create_text(x0 + pad, center_y,
                         text=ellipsize(big, big_spec, (x1 - pad) - (x0 + pad)),
                         font=big_spec, fill=t["countdown_text"], anchor="w")
        sub_spec = fnt("caption", k, size=max(8, min(13, round(10 * kh))))
        sub_y = center_y + big_line * 0.62
        if sub_y <= y1 - s(20, k):
            self.create_text(x0 + pad, sub_y,
                             text=ellipsize(sub, sub_spec, (x1 - pad) - (x0 + pad)),
                             font=sub_spec, fill=t["countdown_text_dim"], anchor="w")
        pb_y = y1 - s(20, k)
        countdown_bar(self, x0 + pad, pb_y, x1 - pad, pb_y + s(5, k),
                      left_ratio, t["progress_from"], t["progress_to"],
                      t["progress_track"], r=s(2.5, k))


def draw_report_canvas(canvas: tk.Canvas, theme: Theme, k: float,
                       points_rows: list[tuple[str, int]],
                       hygiene_rows: list[tuple[str, int]]):
    """在给定 Canvas 上绘制双卡开机报表（小组积分 + 卫生扣分），套用新风格。"""
    t = theme
    w, h = canvas.winfo_width(), canvas.winfo_height()
    if w < 100 or h < 100:
        return
    canvas.delete("all")
    canvas.configure(bg=t["bg_window"])
    pad, gap = s(24, k), s(20, k)
    half = (w - 2 * pad - gap) / 2
    top = s(24, k)
    card_h = h - 2 * top
    draw_rank_card(canvas, t, k, pad, top, pad + half, top + card_h,
                   "⭐ 小组积分", points_rows)
    x2 = pad + half + gap
    draw_rank_card(canvas, t, k, x2, top, x2 + half, top + card_h,
                   "🧹 卫生扣分", hygiene_rows)


class ScheduleUIV2(ScheduleUI):
    """复用 ScheduleUI 全部业务逻辑，只替换界面层为新风格。"""

    def __init__(self, root: tk.Tk, backend, on_close=None):
        self.root = root
        self.backend = backend
        self._class_name = default_class()
        root.title(window_title())
        fit_geometry(root, 1120, 700, 960, 600)
        T.sync_dpi(root)
        self.k = T.dpi_scale(root)
        self.theme = T.get_theme()
        self.theme_mode = self.theme.mode
        root.configure(bg=self.theme["bg_window"])

        self._cell_map = {}        # 兼容外部引用（旧网格已由 Canvas 绘制）
        self._debug_win = None
        self._menu_win = None
        self._menu_anchor = None   # 最近一次点击的入口位置（屏幕坐标），菜单据此弹出
        self._plugin_vars = {}
        self._plugin_top_buttons = []
        self._status_text = ""

        cls = self._class_name
        shell_title = "课程表" + (f" · {cls}" if cls not in ("", "课程表") else "")
        root.title(shell_title)
        self.shell = WindowShell(root, self.theme, self.k,
                                 title=shell_title, on_close=on_close)
        self.shell.build()
        self.page = TeacherPage(self.shell.content, self, self.theme, self.k)
        self.page.pack(fill=tk.BOTH, expand=True)

        # 插件：自动扫描 plugins/，单个出错不影响主程序（与 ScheduleUI 一致）
        self.plugins = None
        try:
            from plug import plugin_api
            root._schedule_ui = self
            self.plugins = plugin_api.init(app=root)
            self.plugins.load_all()
            summary = plugin_api.plugin_summary()
            print("[插件]" + summary.replace("\n", "\n[插件]"))
        except Exception:
            import traceback
            traceback.print_exc()

        self._refresh_autostart_status()
        self._tick()

    # ---------- 外部依赖接口（保持签名不变） ----------
    def apply_theme(self, theme: Theme | None = None):
        """切换主界面主题（个性化设置实时生效），并同步刷新其余已打开的所有界面。"""
        new_theme = theme or T.get_theme()
        try:
            from view import ui_theme as UT
            UT.apply_theme(new_theme)
        except Exception as exc:
            print(f"[主题] 全局界面刷新失败：{exc}")
        self.theme = new_theme
        self.theme_mode = new_theme.mode
        try:
            self.root.configure(bg=new_theme["bg_window"])
        except tk.TclError:
            return
        if getattr(self, "shell", None) is not None:
            self.shell.theme = new_theme
            self.shell.apply_theme(new_theme)
        page = getattr(self, "page", None)
        if page is not None:
            page.theme = new_theme
            page.configure(bg=new_theme["bg_window"])
            page.render()

    def refresh_personalization(self):
        """个性化设置变更后刷新主界面（主题 + 主页面课程显示方式）。"""
        self.apply_theme()

    def refresh_grid(self):
        if getattr(self, "page", None) is not None:
            self.page.render()

    def refresh_timetable(self):
        sch.reload_config()
        if getattr(self, "page", None) is not None:
            self.page.render()

    def _apply_current_colors(self):
        self.refresh_grid()

    def _apply_state(self, info: dict):
        """每秒刷新整页（倒计时、高亮、积分榜）；替代旧版控件逐项配置。"""
        self.refresh_grid()

    def _set_status(self, text: str):
        self._status_text = text

    def _refresh_autostart_status(self):
        from core import autostart
        self.autostart_label_text = ("✓ 已设置开机自启" if autostart.is_registered()
                                     else "未设置开机自启")

    def refresh_plugin_top_buttons(self, items):
        """插件注册的顶部按钮：收进插件菜单，不在主界面平铺。"""
        self._plugin_top_buttons = list(items or [])

    def _on_cell_click(self, event, day: int, period: int, cell):
        """左键点课程格 → 弹出调课菜单（沿用旧版交互逻辑，cell=None 时定位到屏幕中部）。"""
        self._dismiss_menu()
        menu = tk.Toplevel(self.root)
        self._menu_win = menu
        menu.title("操作")
        menu.configure(bg=self.theme["bg_panel"])
        menu.attributes("-topmost", True)
        menu.overrideredirect(True)
        menu.withdraw()

        subject = self.backend.get_subject(day, period)
        t, k = self.theme, self.k
        hd = tk.Frame(menu, bg=t["bg_panel"])
        hd.pack(fill=tk.X, pady=(10, 6))
        tk.Label(hd, text=f"{sch.WEEKDAY_NAMES[day]} 第{period}节",
                 font=fnt("body", k, bold=True), bg=t["bg_panel"],
                 fg=t["accent"]).pack(anchor=tk.W, padx=14)
        tk.Label(hd, text=f"当前：{subject}", font=fnt("body", k),
                 bg=t["bg_panel"], fg=t["text_primary"]).pack(anchor=tk.W, padx=14)

        def do_edit():
            self._dismiss_menu()
            from tkinter import simpledialog
            new_val = simpledialog.askstring(
                "临时调课",
                f"{sch.WEEKDAY_NAMES[day]} 第{period}节\n当前：{subject}\n输入新科目（留空=清除）：",
                parent=self.root, initialvalue=subject)
            if new_val is None:
                return
            self.backend.override(day, period, new_val.strip())
            self.refresh_grid()
            self._set_status(f"{sch.WEEKDAY_NAMES[day]} 第{period}节 已更新")

        def do_clear():
            self._dismiss_menu()
            from tkinter import messagebox
            if not messagebox.askyesno("确认", f"清除 {sch.WEEKDAY_NAMES[day]} 第{period}节的调课？",
                                       parent=self.root):
                return
            self.backend.override(day, period, "")
            self.refresh_grid()
            self._set_status("已清除调课")

        def do_close():
            self._dismiss_menu()

        for text, cmd, primary in (("✏ 修改本节科目", do_edit, True),
                                   ("🗑 清除临时调课", do_clear, False),
                                   ("✕ 关闭", do_close, False)):
            tk.Button(menu, text=text, command=cmd,
                      bg=t["bg_cell"] if primary else t["bg_panel"],
                      fg=t["text_primary"] if primary else t["text_secondary"],
                      activebackground=t["bg_hover"], relief=tk.FLAT,
                      font=fnt("body", k), anchor="w", padx=14, pady=8,
                      cursor="hand2").pack(fill=tk.X, padx=10, pady=3)

        menu.update_idletasks()
        mw, mh = max(s(280, k), menu.winfo_reqwidth()), menu.winfo_reqheight()
        from view.ui_theme import work_area
        wl, wt, wr, wb = work_area(self.root)
        # 菜单贴着点击位置弹出；下方放不下就翻到点击点上方
        ax = getattr(event, "x_root", None)
        ay = getattr(event, "y_root", None)
        if ax is None or ay is None:
            ax = self.root.winfo_rootx() + self.root.winfo_width() // 2
            ay = self.root.winfo_rooty() + self.root.winfo_height() // 3
        x, y = ax + s(8, k), ay + s(8, k)
        if y + mh > wb - 4:
            y = ay - mh - s(8, k)
        x = max(wl + 4, min(x, wr - mw - 4))
        y = max(wt + 4, min(y, wb - mh - 4))
        menu.geometry(f"{mw}x{mh}+{int(x)}+{int(y)}")
        menu.deiconify()
        menu.bind("<FocusOut>", lambda e: self._dismiss_menu())
        menu.focus_set()

    def _popup_menu(self, build_fn, anchor=None):
        """在指定屏幕坐标（菜单左上角）弹出下拉菜单，避免固定贴在窗口底部。

        anchor 为空时退回「⋯」按钮记录的位置；仍未记录则贴在窗口右下角。
        """
        menu = tk.Menu(self.root, tearoff=0, bg=self.theme["bg_panel"],
                       fg=self.theme["text_primary"],
                       activebackground=self.theme["bg_hover"],
                       activeforeground=self.theme["text_primary"],
                       bd=0, font=fnt("body", self.k))
        build_fn(menu)
        menu.update_idletasks()
        mw, mh = menu.winfo_reqwidth(), menu.winfo_reqheight()
        from view.ui_theme import work_area
        wl, wt, wr, wb = work_area(self.root)
        if anchor is None:
            anchor = self._menu_anchor
        if anchor is None:
            anchor = (self.root.winfo_rootx() + self.root.winfo_width() - s(200, self.k),
                      self.root.winfo_rooty() + self.root.winfo_height())
        ax, ay = anchor
        # 入口多在窗口右下，优先向上展开；上方放不下再向下
        x, y = ax, ay - mh - s(6, self.k)
        if y < wt + 4:
            y = ay + s(6, self.k)
        x = max(wl + 4, min(x, wr - mw - 4))
        y = max(wt + 4, min(y, wb - mh - 4))
        try:
            menu.tk_popup(int(x), int(y))
        finally:
            menu.grab_release()

    def _open_more_menu(self, anchor=None):
        if anchor is not None:
            self._menu_anchor = anchor

        def build(menu):
            menu.add_command(label="📋  值日生任命", command=self._open_duty_admin)
            menu.add_command(label="🧩  插件中心", command=self._open_plugin_menu)
            menu.add_separator()
            menu.add_command(label="⏱  测试倒计时窗口", command=self._toggle_overlay_manual)
            menu.add_command(label="⚙  调试工具", command=self._open_debug_tool)
            menu.add_command(label="ℹ  版本信息", command=self._show_version_info)
        self._popup_menu(build)

    def _open_plugin_menu(self):
        """插件中心：独立页面按磁贴管理插件，不再塞进下拉菜单。"""
        try:
            from view import plugin_center
            plugin_center.open_center(self.root, self)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            from tkinter import messagebox
            messagebox.showerror("插件中心", f"打开失败：{exc}", parent=self.root)
