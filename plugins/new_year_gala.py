"""元旦晚会背景（插件）

依据「元旦插件/元旦主持稿.docx」四人主持稿与「元旦插件/元旦晚会.pptx」幻灯片
生成的全屏晚会背景 / 提词字幕：
- 自动发现「元旦插件」目录里最新的 PPTX（插件包内自带一份，也可换成主程序目录下的最新版），
  缓存缺失或 PPT 更新时自动重新导出；本机缺 pywin32 时改用 PowerShell 导出，
  没有 PowerPoint 时退回插件包自带的预渲染幻灯片，
  全屏自适应屏幕大小展示幻灯片（随主持稿章节切换，可手动翻页、跳转、叠加提词）
- 显示「函数绘图 / 函数视频表演」页时，出现「点击播放函数演示」按钮，
  点击后跳转到函数绘图沉浸展示（纯函数曲线动画，播放一次后停留在最后一帧，不循环），
  并提供「返回PPT」「重新播放」两个按钮
- 目录中的附加 PPT（如「奶龙双子星.pptx」）不会顶替晚会主 PPT，而是单独缓存；
  在「节目六：唱歌」页出现「点击播放奶龙双子星」按钮，点击进入 10 页彩蛋展示（可翻页/返回PPT）
- 彩蛋页带视频时右上角出现「▶ 播放视频」，用系统播放器打开（PPT 里的超链接视频在静态展示下点不了）；
  视频按名字在 插件包 videos/、程序目录「元旦插件\\videos」、各盘符「元旦插件\\videos」查找，
  找不到时自动从彩蛋 PPT 内嵌视频解压到 plugins_data 缓存
- 空格 / 方向键翻句，PageUp / PageDown 翻 PPT，A 自动播放，P 函数演示，
  T 提词叠加，R 重载 PPT，F 沉浸/窗口，Esc 退出（退出时一并关闭函数背景）
- 通过主程序提供的 ctx.plugins 互调桥调用「函数绘图」插件的沉浸模式
"""

from __future__ import annotations

import math
import os
import random
import threading
import time
import tkinter as tk
from pathlib import Path

PLUGIN = {
    "id": "new_year_gala",
    "name": "元旦晚会背景",
    "version": "1.6.1",
    "api_version": 1,
    "description": "全屏展示元旦晚会 PPT 与主持稿提词，函数演示页可点击跳转函数绘图沉浸动画并返回",
    "author": "710",
    "requires": [],
    "priority": 70,
    "category": "活动",
    "tags": ["元旦", "晚会", "主持稿", "PPT", "背景"],
}

# 主持稿数据：[(章节标题, [( speaker, text ), ...]), ...]
# 内容完整取自 元旦插件/元旦主持稿.docx，保持原文与节目顺序（含原稿的节目编号）。
SECTIONS = [
    ('开场', [('甲', '尊敬的老师，'), ('乙', '亲爱的同学们，'), ('合', '大家晚上好！'), ('丁', '新的一年即将如约而至，辞旧迎新，欢喜相聚，我们迎来热闹的元旦晚会！'), ('甲', '时光匆匆，过去的一年里，我们一起学习、一起成长，也一起收获了许多欢笑。'), ('乙', '今晚，我们准备了精彩的节目，有有趣的小品、动听的歌声，还有神奇的魔术和优美的乐器表演。'), ('丙', '让我们放下学习的疲惫，尽情享受这个属于我们的夜晚。'), ('丁', '现在，我宣布，元旦晚会正式开始！')]),
    ('函数视频表演', [('甲', '数学不只是纸上的公式，也可以变成奇妙的画面。'), ('乙', '接下来，有请陆瑜瀚同学为我们带来一段特别的函数视频表演，让我们一起看看函数是如何在屏幕上“动”起来的！'), ('提示', '（函数视频表演结束）'), ('丙', '感谢陆瑜瀚同学的精彩展示！一个个函数图像变化起伏，原来数学也可以这么有趣。'), ('丁', '让我们再次把掌声送给他！')]),
    ('全体合唱《雨爱》', [('甲', '温柔的旋律，藏着青春的心事；熟悉的歌声，唱出我们共同的回忆。'), ('乙', '接下来，请全体同学一起合唱《雨爱》。让我们用歌声开启今晚的欢乐时光！'), ('丙', '感谢同学们的深情演唱！歌声温暖了整个夜晚，也让我们的晚会更加精彩。'), ('丁', '掌声送给每一位认真歌唱的同学！'), ('提示', '（全体合唱《雨爱》结束)')]),
    ('节目一：小品《预知春晚》', [('甲', '如果能提前知道春晚的节目，会发生什么有趣的故事呢？'), ('乙', '接下来，请欣赏梁智贤、葛家延、贾万铉、刘芸熙、张芓墨带来的小品《预知春晚》，看看同学们会带来怎样的爆笑瞬间！'), ('提示', '（小品表演结束）'), ('丙', '感谢这几位同学的精彩表演！原来预知春晚也会闹出这么多笑话。'), ('丁', '让我们用热烈的掌声感谢他们！')]),
    ('节目二：小品《邹忌讽齐王纳谏》', [('甲', '生活中总有许多让人哭笑不得的小插曲。'), ('乙', '接下来，请欣赏张芓墨、顾宇晨、张嘉铭、王烁、钱思陈、卢伟豪、郭锦程、赵芯茹、王奕橙带来的小品，看看他们会怎样演绎这些有趣的故事。'), ('提示', '（小品表演结束）'), ('丙', '感谢同学们带来的欢乐！'), ('丁', '精彩的表演让我们笑声不断，掌声送给他们！')]),
    ('节目三：魔术', [('甲', '刚刚的小品笑点满满，看得大家意犹未尽！'), ('乙', '接下来，我们要进入奇妙的魔法世界！'), ('丙', '见证奇迹的时刻马上就要到了！'), ('丁', '下面，有请施婉月同学带来精彩的魔术表演！'), ('提示', '（魔术表演结束）'), ('甲', '哇，太神奇了！刚刚这一幕是不是让大家大开眼界？'), ('乙', '变幻莫测，悬念拉满，真是精彩绝伦！'), ('丙', '感谢这位魔术师带来的奇妙表演！'), ('丁', '掌声送给她！')]),
    ('节目五：小提琴《Underground》', [('甲', '接下来，让我们换一种节奏，聆听一段特别的乐器演奏。'), ('乙', '有请葛家延为我们带来小提琴演奏《Underground》，让我们在悠扬的琴声中感受音乐的魅力。'), ('提示', '（小提琴表演结束）'), ('丙', '感谢这位同学的精彩演奏！琴声动人，余音绕梁。'), ('丁', '让我们再次用掌声感谢他！')]),
    ('节目六：唱歌', [('甲', '笑声还在耳边，歌声又将响起。'), ('乙', '接下来，请欣赏“奶龙双子星”张一珵、谢艳琳带来的歌曲演唱。愿这动听的旋律，为我们的元旦增添一份美好。'), ('提示', '（唱歌节目结束）'), ('丙', '感谢这2位同学的精彩演唱！'), ('丁', '优美的歌声令人回味，让我们继续期待下一个节目。')]),
    ('节目七：小品《如此课堂》', [('甲', '课堂是我们最熟悉的地方，也是趣事最多的地方。'), ('乙', '接下来，请欣赏张婧瑜、郭锦程、邢芷涵、王心瞳带来的小品《如此课堂》，看看这堂特别的课会发生什么故事。'), ('提示', '（小品表演结束）'), ('丙', '感谢同学们的精彩演绎！这样的课堂，真是让人又好笑又难忘。'), ('丁', '让我们把掌声送给所有参演的同学！')]),
    ('节目八：小品', [('甲', '欢乐继续，精彩不停。'), ('乙', '接下来，请欣赏王奕橙、詹骏衡、徐闻溪、王艺霖带来的小品，让我们一起看看他们的表演。'), ('提示', '（小品表演结束）'), ('丙', '感谢同学们带来的精彩演出！'), ('丁', '一个个生动的角色，让我们看到了同学们的表演才华。')]),
    ('节目九：小品《班里的三种初中生》', [('甲', '每个班级里都有不同类型的同学，他们共同组成了我们热闹的集体。'), ('乙', '接下来，请欣赏张艾琳、丁妙可、王静怡带来的小品，看看你能不能在里面找到自己的影子！'), ('提示', '（小品表演结束）'), ('丙', '感谢同学们的精彩表演！原来我们班的同学各有各的可爱。'), ('丁', '掌声送给他们！')]),
    ('节目十：小品《狼》', [('甲', '接下来，让我们走进一个充满悬念的故事。'), ('乙', '请欣赏王烁、谢欣雨、袁圣哲、张嘉铭带来的小品，看看会发生怎样的故事。'), ('提示', '（小品表演结束）'), ('丙', '感谢同学们的精彩演出！'), ('丁', '紧张又有趣的情节，让我们看得十分投入。')]),
    ('节目十一：陶笛演奏', [('甲', '晚会的最后，让我们聆听一段轻柔悠远的陶笛声。'), ('乙', '有请陆瑜瀚同学为我们带来陶笛演奏，为今晚的元旦晚会画上圆满的句号。'), ('提示', '（陶笛演奏结束）'), ('丙', '感谢这位同学的精彩演奏！'), ('丁', '优美的笛声为我们留下了美好的回忆，让我们再次鼓掌感谢！')]),
    ('邀请班主任刘老师上台讲', [('甲', '欢乐的节目到这里就全部表演完毕啦！'), ('乙', '今晚我们收获了歌声、笑声，还有很多惊喜。'), ('丙', '接下来，让我们用最热烈的掌声，有请我们亲爱的班主任，为我们送上新年寄语！'), ('丁', '掌声欢迎刘老师！'), ('提示', '（班主任上台讲话）'), ('甲', '感谢班主任温暖又用心的叮嘱和祝福！'), ('乙', '我们一定会记住老师的话，在新的一年继续加油。'), ('丙', '带着这份期许，奔赴崭新的一年。'), ('丁', '再次把掌声送给老师！')]),
    ('结束语', [('甲', '快乐的时光总是短暂，精彩的节目却留在了我们心中。'), ('乙', '感谢每一位上台表演的同学，也感谢老师和同学们的陪伴与观看。'), ('丙', '新的一年，愿我们继续努力学习、快乐成长，把平凡的日子过得闪闪发光。'), ('丁', '最后，祝老师和同学们元旦快乐，万事如意！'), ('合', '元旦晚会到此结束，谢谢大家！')]),
]

MAGIC = "#010203"          # Windows 透明色键（该色像素完全透明）
BG_WINDOW = "#14070B"
CARD_BG = "#330A13"
CARD_BG_2 = "#26070E"
GOLD = "#FFC83D"
GOLD_SOFT = "#E8B85A"
CREAM = "#FFF6E5"
RED = "#FF6B6B"
SPEAKER_COLOR = {
    "甲": "#FFD700", "乙": "#FF9EB5", "丙": "#8AD7FF",
    "丁": "#A8FF9E", "合": "#FFFFFF", "提示": "#FFC83D",
}
FONT = "Microsoft YaHei UI"

# PPT 与幻灯片缓存（相对插件自身位置定位，不依赖任何绝对路径）
# 依次查找：插件包内 <插件目录>/元旦插件 → 主程序目录/元旦插件 → plugins_data 下的元旦插件
PLUGIN_HOME = Path(__file__).resolve().parent
APP_ROOT = (PLUGIN_HOME.parent if PLUGIN_HOME.name in ("plugins", "plugins_closed")
            else PLUGIN_HOME.parent.parent)
PPT_DIR_NAME = "元旦插件"
PPT_DIRS = (
    PLUGIN_HOME / PPT_DIR_NAME,
    APP_ROOT / PPT_DIR_NAME,
    APP_ROOT / "plugins_data" / "new_year_gala" / PPT_DIR_NAME,
)
SLIDE_DIR = APP_ROOT / "plugins_data" / "new_year_gala" / "slides"
STAMP_FILE = SLIDE_DIR / "cache.json"
EXTRA_SLIDE_DIR = APP_ROOT / "plugins_data" / "new_year_gala" / "slides_extra"
EXTRA_STAMP_FILE = EXTRA_SLIDE_DIR / "cache.json"
BUNDLED_SLIDE_DIR = PLUGIN_HOME / "slides"   # 包内预渲染幻灯片，无 PowerPoint 时兜底
BUNDLED_EXTRA_DIR = PLUGIN_HOME / "slides_extra"   # 包内预渲染的奶龙彩蛋幻灯片
VIDEO_DIR_NAME = "videos"                    # 彩蛋视频目录（插件包内 / 主程序目录 / U 盘）
VIDEO_CACHE_DIR = APP_ROOT / "plugins_data" / "new_year_gala" / "videos"
SLIDE_W, SLIDE_H = 2560, 1440   # 高分辨率导出，适配高分屏全屏铺满
DEFAULT_SLIDE_COUNT = 17

# 每个主持稿章节用于在 PPT 中定位对应页的关键词（按页序单调递增匹配）
SECTION_KEYWORDS = {
    1: ("函数视频表演", "函数绘图"),
    2: ("全体合唱", "雨爱"),
    3: ("预知春晚",),
    4: ("邹忌讽齐王纳谏",),
    5: ("魔术",),
    6: ("Underground", "小提琴"),
    7: ("奶龙双子星", "歌曲演唱"),
    8: ("如此课堂",),
    9: ("08 节目", "08节目", "小品"),
    10: ("班里的三种初中生", "三种初中生"),
    11: ("《狼》",),
    12: ("陶笛",),
    13: ("班主任", "新年寄语"),
    14: ("元旦快乐", "万事如意"),
}

_CTX = None
_WINDOW = None


def _lines():
    result = []
    for sec_idx, (title, items) in enumerate(SECTIONS):
        for speaker, text in items:
            result.append({"section": sec_idx, "section_title": title,
                           "speaker": speaker, "text": text})
    return result


def _wrap(text: str, max_units: int) -> list[str]:
    """按显示宽度折行（中文按 2 单位，ASCII 按 1 单位）。"""
    rows, row, units = [], [], 0
    for ch in text:
        w = 2 if ord(ch) > 127 else 1
        if units + w > max_units and row:
            rows.append("".join(row))
            row, units = [], 0
        row.append(ch)
        units += w
    if row:
        rows.append("".join(row))
    return rows or [""]


def _slide_target(index: int) -> Path:
    """导出目标路径（PowerPoint 只写 PNG）。"""
    return SLIDE_DIR / f"slide{index:02d}.png"


def _slide_file(index: int) -> Path:
    """读取幻灯片：优先缓存 PNG，其次包内兜底的 JPEG。"""
    png = _slide_target(index)
    if png.is_file():
        return png
    jpg = SLIDE_DIR / f"slide{index:02d}.jpg"
    return jpg if jpg.is_file() else png


def _cached_slides() -> list[int]:
    if not SLIDE_DIR.is_dir():
        return []
    return sorted({int(p.stem[5:]) for p in SLIDE_DIR.iterdir()
                   if p.suffix.lower() in (".png", ".jpg") and p.stem[5:].isdigit()})


def _extra_slide_target(index: int) -> Path:
    """附加 PPT（奶龙彩蛋）导出目标路径。"""
    return EXTRA_SLIDE_DIR / f"extra{index:02d}.png"


def _extra_slide_file(index: int) -> Path:
    """读取彩蛋幻灯片：优先导出/缓存 PNG，其次包内兜底的 JPEG。"""
    png = _extra_slide_target(index)
    if png.is_file():
        return png
    jpg = EXTRA_SLIDE_DIR / f"extra{index:02d}.jpg"
    return jpg if jpg.is_file() else png


def _cached_extra_slides() -> list[int]:
    if not EXTRA_SLIDE_DIR.is_dir():
        return []
    return sorted({int(p.stem[5:]) for p in EXTRA_SLIDE_DIR.iterdir()
                   if p.suffix.lower() in (".png", ".jpg")
                   and p.stem.startswith("extra") and p.stem[5:].isdigit()})


def _ppt_texts(path: Path) -> list[str]:
    """读取一份 PPTX 每页的文字（用于主持稿关键词匹配与章节映射）。"""
    import re
    import zipfile
    with zipfile.ZipFile(path) as zf:
        names = sorted(
            (n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
            key=lambda n: int(re.search(r"(\d+)", n).group(1)),
        )
        result = []
        for name in names:
            xml = zf.read(name).decode("utf-8", errors="ignore")
            result.append("".join(re.findall(r"<a:t[^>]*>(.*?)</a:t>", xml, re.S)))
    return result


def _ppt_info_for(path: Path | None) -> dict:
    """读取指定 PPT 的路径、修改指纹、页数与各页文字。"""
    if path is None:
        return {"path": None, "key": "", "count": 0, "texts": []}
    stat = path.stat()
    key = f"{path.name}|{stat.st_mtime_ns}|{stat.st_size}"
    try:
        texts = _ppt_texts(path)
    except Exception:
        texts = []
    return {"path": path, "key": key, "count": len(texts), "texts": texts}


def _collect_ppts() -> tuple[Path | None, list[Path]]:
    """把候选目录里的 PPTX 分成「晚会主 PPT」与「附加彩蛋 PPT」。

    主 PPT 按与主持稿关键词的匹配度选出，避免新放进来的节目 PPT 顶掉晚会主流程。
    """
    by_path = {}
    for d in PPT_DIRS:
        if not d.is_dir():
            continue
        for p in d.glob("*.pptx"):
            if not p.name.startswith("~$"):
                by_path.setdefault(str(p.resolve()), p)
    candidates = list(by_path.values())
    if not candidates:
        return None, []
    keywords = {kw for group in SECTION_KEYWORDS.values() for kw in group}

    def score(p: Path):
        try:
            joined = "\n".join(_ppt_texts(p))
            hits = sum(1 for kw in keywords if kw in joined)
        except Exception:
            hits = 0
        return (hits, p.stat().st_mtime_ns)

    main = max(candidates, key=score)
    extras = sorted((p for p in candidates if p.resolve() != main.resolve()),
                    key=lambda p: p.name)
    return main, extras


def _find_ppt() -> Path | None:
    """晚会主 PPT（保持兼容旧调用名）。"""
    return _collect_ppts()[0]


def _ppt_info() -> dict:
    """主 PPT 的路径、修改指纹、页数与各页文字（用于映射与缓存校验）。"""
    return _ppt_info_for(_find_ppt())


def _extra_ppt() -> Path | None:
    """附加彩蛋 PPT：优先名称含「奶龙」的那份，否则取第一份。"""
    extras = _collect_ppts()[1]
    for p in extras:
        if "奶龙" in p.name:
            return p
    return extras[0] if extras else None


def _bundled_extra_files() -> list:
    """插件包内自带的彩蛋幻灯片（无 PPT 时也能展示奶龙彩蛋）。"""
    if not BUNDLED_EXTRA_DIR.is_dir():
        return []
    return sorted(p for p in BUNDLED_EXTRA_DIR.iterdir()
                  if p.suffix.lower() in (".png", ".jpg") and p.stem[5:].isdigit())


def _extra_info() -> dict:
    """附加彩蛋 PPT 的信息；没有 PPT 但包内有彩蛋幻灯片时用内置缓存。"""
    path = _extra_ppt()
    if path is not None:
        return _ppt_info_for(path)
    files = _bundled_extra_files()
    if files:
        return {"path": None, "key": f"bundled|{len(files)}",
                "count": len(files), "texts": []}
    return _ppt_info_for(None)


def _read_stamp(stamp_file: Path = STAMP_FILE) -> dict:
    try:
        import json
        return json.loads(stamp_file.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _cache_ok(info: dict) -> bool:
    if not info["path"] or info["count"] <= 0:
        return False
    stamp = _read_stamp(STAMP_FILE)
    if stamp.get("key") != info["key"] or int(stamp.get("count", 0)) != info["count"]:
        return False
    return all(_slide_file(i).is_file() for i in range(1, info["count"] + 1))


def _extra_cache_ok(info: dict) -> bool:
    if info["count"] <= 0:
        return True          # 没有附加 PPT / 内置彩蛋时视为无需导出
    stamp = _read_stamp(EXTRA_STAMP_FILE)
    if stamp.get("key") != info["key"] or int(stamp.get("count", 0)) != info["count"]:
        return False
    return all(_extra_slide_file(i).is_file() for i in range(1, info["count"] + 1))


def _all_cache_ok(info: dict, extra: dict) -> bool:
    return _cache_ok(info) and _extra_cache_ok(extra)


def _clear_cache():
    _clear_dir(SLIDE_DIR, "slide", STAMP_FILE)


def _clear_extra_cache():
    _clear_dir(EXTRA_SLIDE_DIR, "extra", EXTRA_STAMP_FILE)


def _clear_dir(slide_dir: Path, prefix: str, stamp_file: Path):
    if not slide_dir.is_dir():
        return
    for pattern in (f"{prefix}*.png", f"{prefix}*.jpg"):
        for p in slide_dir.glob(pattern):
            try:
                p.unlink()
            except OSError:
                pass
    try:
        stamp_file.unlink()
    except OSError:
        pass


def _export_slides(info: dict) -> int:
    """导出全部幻灯片：先试 pywin32，再退回 PowerShell COM。"""
    return _export_any(info, SLIDE_DIR, "slide", _slide_target,
                       _clear_cache, STAMP_FILE)


def _export_extra_slides(info: dict) -> int:
    """导出附加彩蛋 PPT（奶龙双子星）到独立目录。"""
    return _export_any(info, EXTRA_SLIDE_DIR, "extra", _extra_slide_target,
                       _clear_extra_cache, EXTRA_STAMP_FILE)


def _export_any(info: dict, slide_dir: Path, prefix: str, target_fn,
                clear_fn, stamp_file: Path) -> int:
    errors = []
    try:
        count = _export_with_com(info, slide_dir, prefix, target_fn, clear_fn)
    except Exception as exc:
        errors.append(f"pywin32：{exc}")
        try:
            count = _export_with_powershell(info, slide_dir, prefix, target_fn, clear_fn)
        except Exception as exc2:
            errors.append(f"PowerShell：{exc2}")
            raise RuntimeError("无法导出幻灯片：" + "；".join(errors)) from exc2
    import json
    stamp_file.write_text(
        json.dumps({"key": info["key"], "count": count}, ensure_ascii=False),
        encoding="utf-8")
    return count


def _export_with_com(info: dict, slide_dir: Path, prefix: str, target_fn, clear_fn) -> int:
    import win32com.client as wc   # 延迟导入：缺 pywin32 时走 PowerShell 兜底
    clear_fn()
    slide_dir.mkdir(parents=True, exist_ok=True)
    app = wc.Dispatch("PowerPoint.Application")
    try:
        pres = app.Presentations.Open(str(info["path"].resolve()),
                                      ReadOnly=True, Untitled=False, WithWindow=False)
        try:
            count = int(pres.Slides.Count)
            for i in range(1, count + 1):
                pres.Slides(i).Export(str(target_fn(i).resolve()), "PNG",
                                      SLIDE_W, SLIDE_H)
        finally:
            pres.Close()
    finally:
        app.Quit()
    return count


def _export_with_powershell(info: dict, slide_dir: Path, prefix: str,
                            target_fn, clear_fn) -> int:
    """不依赖 pywin32：调 PowerShell 走 PowerPoint COM 导出（Windows 自带）。"""
    import subprocess
    clear_fn()
    slide_dir.mkdir(parents=True, exist_ok=True)
    source = str(info["path"].resolve()).replace("'", "''")
    target = str(slide_dir.resolve()).replace("'", "''")
    script = f"""$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
try {{
  $pres = $app.Presentations.Open('{source}', $true, $false, $false)
  try {{
    $n = [int]$pres.Slides.Count
    for ($i = 1; $i -le $n; $i++) {{
      $name = '{prefix}' + $i.ToString('00') + '.png'
      $pres.Slides($i).Export((Join-Path '{target}' $name), 'PNG', {SLIDE_W}, {SLIDE_H})
    }}
    Write-Output ('COUNT=' + $n)
  }} finally {{ $pres.Close() }}
}} finally {{ $app.Quit() }}
"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-Command", script],
        capture_output=True, text=True, timeout=600)
    for line in (result.stdout or "").splitlines():
        if line.startswith("COUNT="):
            return int(line.split("=", 1)[1])
    detail = (result.stderr or result.stdout or "PowerShell 导出失败").strip()
    raise RuntimeError(detail.splitlines()[-1][:200] if detail else "PowerShell 导出失败")


def _use_bundled_slides(info: dict) -> int:
    """没有 PowerPoint / pywin32 时，用插件包内预渲染的幻灯片充当缓存。"""
    import json
    import shutil
    if not BUNDLED_SLIDE_DIR.is_dir():
        return 0
    files = sorted(p for p in BUNDLED_SLIDE_DIR.iterdir()
                   if p.suffix.lower() in (".png", ".jpg") and p.stem[5:].isdigit())
    if not files:
        return 0
    _clear_cache()
    SLIDE_DIR.mkdir(parents=True, exist_ok=True)
    for p in files:
        shutil.copy2(p, SLIDE_DIR / p.name)
    STAMP_FILE.write_text(
        json.dumps({"key": info["key"], "count": len(files)}, ensure_ascii=False),
        encoding="utf-8")
    return len(files)


def _use_bundled_extra_slides(info: dict) -> int:
    """没有 PowerPoint / pywin32 时，用插件包内预渲染的彩蛋幻灯片充当缓存。"""
    import json
    import shutil
    files = _bundled_extra_files()
    if not files:
        return 0
    _clear_extra_cache()
    EXTRA_SLIDE_DIR.mkdir(parents=True, exist_ok=True)
    for p in files:
        shutil.copy2(p, EXTRA_SLIDE_DIR / p.name)
    EXTRA_STAMP_FILE.write_text(
        json.dumps({"key": info["key"], "count": len(files)}, ensure_ascii=False),
        encoding="utf-8")
    return len(files)


# ---------- 彩蛋视频（PPT 里的超链接视频在静态展示下无法播放，改为用系统播放器打开） ----------
_VIDEO_DIRS_CACHE = None


def _video_dirs() -> list:
    """视频查找目录：插件包内、主程序目录「元旦插件\\videos」、插件数据目录、各盘符（含 U 盘）。"""
    global _VIDEO_DIRS_CACHE
    if _VIDEO_DIRS_CACHE is None:
        dirs = [PLUGIN_HOME / VIDEO_DIR_NAME,
                APP_ROOT / PPT_DIR_NAME / VIDEO_DIR_NAME,
                APP_ROOT / PPT_DIR_NAME / "视频",
                VIDEO_CACHE_DIR]
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
            root = Path(f"{letter}:/")
            try:
                if not root.exists():
                    continue
            except OSError:
                continue
            dirs.append(root / PPT_DIR_NAME / VIDEO_DIR_NAME)
            dirs.append(root / PPT_DIR_NAME / "视频")
        _VIDEO_DIRS_CACHE = dirs
    return _VIDEO_DIRS_CACHE


def _nailong_video_names() -> dict:
    """彩蛋 PPT 每页对应的视频文件名：解析 PPTX 关系表，拿不到时按 pageN/mediaN 约定。"""
    import re
    import zipfile
    path = _extra_ppt()
    mapping = {}
    if path is None:
        return mapping
    try:
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                hit = re.fullmatch(r"ppt/slides/_rels/slide(\d+)\.xml\.rels", name)
                if not hit:
                    continue
                page = int(hit.group(1))
                text = zf.read(name).decode("utf-8", "ignore")
                for rel in re.findall(r"<Relationship[^>]*>", text):
                    if 'relationships/video"' not in rel:
                        continue
                    target = re.search(r'Target="\.\./media/([^"]+)"', rel)
                    if target:
                        mapping[page] = target.group(1)
    except Exception:
        return {}
    return mapping


def _find_video_file(names: list) -> Path | None:
    for name in names:
        for folder in _video_dirs():
            candidate = folder / name
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
    return None


def _extract_embedded_video(name: str) -> Path | None:
    """把彩蛋 PPT 内嵌的视频解压到缓存目录，供系统播放器打开。"""
    import zipfile
    path = _extra_ppt()
    if path is None:
        return None
    target = VIDEO_CACHE_DIR / name
    if target.is_file():
        return target
    try:
        with zipfile.ZipFile(path) as zf:
            data = zf.read(f"ppt/media/{name}")
        VIDEO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target
    except Exception:
        return None


def _has_embedded_video(name: str) -> bool:
    """彩蛋 PPT 里是否内嵌了这个视频（判断按钮是否显示，避免提前解压几十 MB）。"""
    import zipfile
    path = _extra_ppt()
    if path is None:
        return False
    try:
        with zipfile.ZipFile(path) as zf:
            return f"ppt/media/{name}" in zf.namelist()
    except Exception:
        return False


def _nailong_video_names_for(page: int) -> list:
    """第 page 页视频的候选文件名（PPT 关系表优先，其次命名约定）。"""
    names = []
    known = _nailong_video_names().get(page)
    if known:
        names.append(known)
    names += [f"page{page}.mp4", f"media{page}.mp4", f"奶龙{page}.mp4", f"nailong{page}.mp4"]
    return names


def _nailong_video_path(page: int) -> Path | None:
    """已存在的视频文件（本地目录 / U 盘），不触发解压。"""
    return _find_video_file(_nailong_video_names_for(page))


def _nailong_video_available(page: int) -> bool:
    """当前页是否有可用视频（外部文件或 PPT 内嵌）。"""
    if _nailong_video_path(page) is not None:
        return True
    known = _nailong_video_names().get(page)
    return bool(known) and _has_embedded_video(known)


def _nailong_video_file(page: int) -> Path | None:
    """第 page 页彩蛋幻灯片对应的视频文件（本地目录 / U 盘 / PPT 内嵌解压）。"""
    found = _nailong_video_path(page)
    if found is not None:
        return found
    known = _nailong_video_names().get(page)
    return _extract_embedded_video(known or f"media{page}.mp4")


def _build_slide_map(texts: list[str], count: int) -> dict:
    """按 PPT 实际内容把主持稿章节映射到页码（单调递增，容忍增删页/改名）。"""
    mapping = {}
    start = 0
    for sec, keywords in SECTION_KEYWORDS.items():
        best = None
        for idx in range(start, count):
            text = texts[idx] if idx < len(texts) else ""
            score = sum(1 for kw in keywords if kw in text)
            if score > 0 and (best is None or score > best[0]):
                best = (score, idx + 1)
        if best is not None:
            mapping[sec] = best[1]
            start = best[1]
        else:
            mapping[sec] = min(count, max(1, round((sec + 1) / (len(SECTIONS) + 1) * count)))
    return mapping


def _slide_for_line(index: int, slide_map: dict, count: int) -> int:
    """主持词行号 → 对应 PPT 页码。"""
    line = _lines()[index]
    sec = line["section"]
    if sec == 0:
        if index < 3:
            return 1                  # 老师/同学问好 → 封面
        if index < 5:
            return min(2, count)
        return min(3, count)          # 节目单
    return slide_map.get(sec, min(1, count))


def register(ctx):
    global _CTX
    _CTX = ctx
    ctx.ui.add_main_menu("🎉  元旦晚会背景", lambda: open_gala(ctx), order=70)
    plugins = getattr(ctx, "plugins", None)
    if plugins is not None and hasattr(plugins, "expose"):
        plugins.expose({
            "open": lambda **kw: open_gala(ctx, **kw),
            "start": lambda **kw: open_gala(ctx, **kw),
            "stop": close_gala,
            "next_line": lambda: bool(_WINDOW and _WINDOW.next_line()),
            "prev_line": lambda: bool(_WINDOW and _WINDOW.prev_line()),
            "goto": lambda section: bool(_WINDOW and _WINDOW.goto_section(section)),
            "set_slide": lambda n: bool(_WINDOW and _WINDOW.set_slide(n)),
            "next_slide": lambda: bool(_WINDOW and _WINDOW.next_slide()),
            "prev_slide": lambda: bool(_WINDOW and _WINDOW.prev_slide()),
            "set_bg_mode": lambda mode: bool(_WINDOW and _WINDOW.set_bg_mode(mode)),
            "start_function_show": lambda: bool(_WINDOW and _WINDOW.start_function_show()),
            "return_to_ppt": lambda: bool(_WINDOW and _WINDOW.return_to_ppt()),
            "replay_function": lambda: bool(_WINDOW and _WINDOW.replay_function()),
            "open_nailong": lambda: bool(_WINDOW and _WINDOW.open_nailong()),
            "return_from_nailong": lambda: bool(_WINDOW and _WINDOW.return_from_nailong()),
            "set_extra_slide": lambda n: bool(_WINDOW and _WINDOW.set_extra_slide(n)),
            "nailong_next": lambda: bool(_WINDOW and _WINDOW.nailong_next()),
            "nailong_prev": lambda: bool(_WINDOW and _WINDOW.nailong_prev()),
            "is_open": lambda: bool(_WINDOW and _WINDOW.alive),
        })


def open_gala(ctx=None, immersive=True, autoplay=False):
    """打开（或前置）元旦晚会背景窗口。"""
    global _WINDOW
    ctx = ctx or _CTX
    if _WINDOW is not None and _WINDOW.alive:
        _WINDOW.win.lift()
        _WINDOW.win.focus_force()
        return _WINDOW
    _WINDOW = GalaBackground(ctx, immersive=immersive, autoplay=autoplay)
    return _WINDOW


def close_gala():
    global _WINDOW
    win = _WINDOW
    _WINDOW = None
    if win is not None and win.alive:
        win.close()
    return True


class GalaBackground:
    """全屏元旦晚会背景 / 主持词提词窗口。"""

    def __init__(self, ctx, immersive=True, autoplay=False):
        self.ctx = ctx
        self.lines = _lines()
        self.index = 0
        self.immersive = bool(immersive)
        self.autoplay = bool(autoplay)
        self.auto_ms = 9000
        self._auto_deadline = 0.0
        self._started_func_bg = False
        self.function_bg = True
        self.bg_mode = "ppt"            # ppt | function
        self.ppt_info = _ppt_info()
        self.extra_info = _extra_info()
        cached_extra = _cached_extra_slides()
        self.extra_count = max(self.extra_info["count"],
                               max(cached_extra) if cached_extra else 0)
        self.extra_no = 1
        self.slide_map = _build_slide_map(self.ppt_info["texts"],
                                          self.ppt_info["count"] or DEFAULT_SLIDE_COUNT)
        self.slide_count = max(self.ppt_info["count"], len(_cached_slides()),
                               DEFAULT_SLIDE_COUNT)
        self.slide_no = _slide_for_line(0, self.slide_map, self.slide_count)
        self.sync_ppt = True            # PPT 跟随主持稿自动切换
        self.show_caption = False       # PPT 模式下默认不叠加提词，避免遮挡幻灯片
        self._func_slides = self._detect_func_slides()
        self._nailong_slides = self._detect_nailong_slides()
        self._click_regions = []        # 画布上的可点击 UI 区域 [(x0,y0,x1,y1,action)]
        self._func_manual = False
        self._photo_cache = {}
        self._video_cache = {}
        self._rendering = False
        self._slide_error = ""
        self.alive = True
        self._particles = []
        self._next_burst = 0.0
        self._last_ppt_check = time.monotonic()
        self._hide_controls_id = None
        self._auto_id = None
        self._anim_id = None
        self._dir_win = None
        parent = getattr(ctx, "app", None) if ctx is not None else None
        self.win = tk.Toplevel(parent)
        self.win.title("2027 元旦联欢晚会 · 背景")
        self.canvas = tk.Canvas(self.win, bg=MAGIC if os.name == "nt" else BG_WINDOW,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self._apply_window_mode(self.immersive)
        self._build_controls()
        self._bind_keys()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.canvas.bind("<Configure>", lambda e: self.render())
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<Motion>", self._on_canvas_hover)
        self.win.after(60, self._animate)
        self._ensure_slides()
        if autoplay:
            self._start_autoplay()
        self._apply_bg_transparency()
        self.win.lift()
        try:
            self.win.focus_force()
        except tk.TclError:
            pass
        self.render()

    # ---------- 窗口模式 ----------
    def _apply_window_mode(self, immersive: bool):
        self.immersive = bool(immersive)
        win = self.win
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        if os.name == "nt":
            try:
                win.attributes("-transparentcolor", MAGIC if immersive else "")
            except tk.TclError:
                pass
        if immersive:
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.geometry(f"{sw}x{sh}+0+0")
            self.canvas.configure(bg=MAGIC if os.name == "nt" else BG_WINDOW)
        else:
            win.overrideredirect(False)
            win.attributes("-topmost", False)
            w, h = min(1280, sw - 120), min(720, sh - 160)
            win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
            self.canvas.configure(bg=BG_WINDOW)
        self._schedule_hide_controls()

    def _toggle_immersive(self):
        self._apply_window_mode(not self.immersive)
        self._apply_bg_transparency()
        self.render()

    def _apply_bg_transparency(self):
        """PPT 作为不透明背景；函数演示时透明叠加并置顶，保证按钮可见。"""
        if os.name != "nt" or not self.alive:
            return
        opaque_slide = self.bg_mode in ("ppt", "extra")
        transparent = self.bg_mode == "function" or (
            self.immersive and not opaque_slide)
        try:
            self.win.attributes("-transparentcolor", MAGIC if transparent else "")
            self.win.attributes("-topmost", True if (self.immersive or
                                self.bg_mode == "function") else False)
        except tk.TclError:
            pass
        self.canvas.configure(bg=(MAGIC if transparent else
                                  ("#000000" if opaque_slide else BG_WINDOW)))

    # ---------- 函数演示交互 ----------
    def _detect_func_slides(self) -> set:
        """找出 PPT 中「函数绘图 / 函数视频表演」所在页（1 起）。"""
        found = set()
        for idx, text in enumerate(self.ppt_info["texts"], 1):
            if "函数视频表演" in text and "函数绘图" in text:
                found.add(idx)
        if not found:
            found.add(self.slide_map.get(1, 4))
        return found

    def _detect_nailong_slides(self) -> set:
        """找出「节目六：唱歌（奶龙双子星）」对应的主 PPT 页（1 起）。"""
        sec = self.slide_map.get(7)
        return {sec} if sec and self.extra_count > 0 else set()

    def _on_canvas_click(self, event):
        for x0, y0, x1, y1, action in self._click_regions:
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                action()
                return

    def _on_canvas_hover(self, event):
        hit = any(x0 <= event.x <= x1 and y0 <= event.y <= y1
                  for x0, y0, x1, y1, _ in self._click_regions)
        self.canvas.configure(cursor="hand2" if hit else "")

    def start_function_show(self):
        """从 PPT 的函数演示页跳转到函数绘图沉浸展示（播放一次并停留）。"""
        if self.bg_mode == "function":
            return True
        plugins = self._plugins()
        if plugins is None or not hasattr(plugins, "call"):
            self._slide_error = "当前主程序不支持插件互调（ctx.plugins）"
            self.render()
            return False
        try:
            ok = plugins.call("functionapp", "open_immersive")
        except Exception as exc:
            self._slide_error = f"启动函数演示失败：{exc}"
            self.render()
            return False
        if ok is False:
            self._slide_error = "函数绘图插件未启用或启动失败"
            self.render()
            return False
        self._started_func_bg = True
        self._slide_error = ""
        self.bg_mode = "function"
        self._func_manual = True
        self._apply_bg_transparency()
        self._refresh_button_labels()
        self.render()
        # 函数绘图子进程稍后弹出全屏窗口，保持本浮层在其之上
        for delay in (300, 1200):
            self.win.after(delay, lambda: self.alive and self.win.lift())
        return True

    def return_to_ppt(self):
        """结束函数展示，返回 PPT 当前页。"""
        if self._started_func_bg:
            self._set_function_background(False)
        self.bg_mode = "ppt"
        self._slide_error = ""
        self._apply_bg_transparency()
        self._refresh_button_labels()
        self.render()
        return True

    def replay_function(self):
        """从头重新播放函数演示（结束后仍停留在最后一帧）。"""
        plugins = self._plugins()
        if plugins is None or not hasattr(plugins, "call"):
            return False
        try:
            ok = plugins.call("functionapp", "replay_immersive")
        except Exception as exc:
            self._slide_error = f"重新播放失败：{exc}"
            self.render()
            return False
        self._started_func_bg = ok is not False
        self.bg_mode = "function"
        self._apply_bg_transparency()
        self._refresh_button_labels()
        self.render()
        return self._started_func_bg

    # ---------- 奶龙双子星彩蛋 PPT ----------
    def open_nailong(self):
        """从「节目六：唱歌」页点击进入附加彩蛋 PPT（奶龙双子星）。"""
        if self.extra_count <= 0:
            self._slide_error = "附加彩蛋 PPT 尚未准备好，请稍候或按 R 重载"
            self.render()
            return False
        self.bg_mode = "extra"
        self.extra_no = 1
        self._slide_error = ""
        self._apply_bg_transparency()
        self._refresh_button_labels()
        self.render()
        return True

    def return_from_nailong(self):
        """退出彩蛋展示，返回主 PPT 当前页。"""
        return self.return_to_ppt()

    def set_extra_slide(self, n):
        try:
            n = int(n)
        except (TypeError, ValueError):
            return False
        if not (1 <= n <= self.extra_count):
            return False
        self.extra_no = n
        self.render()
        return True

    def nailong_next(self):
        if self.bg_mode != "extra":
            return False
        if self.extra_no >= self.extra_count:
            return False
        return self.set_extra_slide(self.extra_no + 1)

    def nailong_prev(self):
        if self.bg_mode != "extra":
            return False
        if self.extra_no <= 1:
            return False
        return self.set_extra_slide(self.extra_no - 1)

    def _nailong_video(self, page: int):
        """当前彩蛋页对应的视频（结果缓存，按 R 重载后重新查找）。"""
        if page not in self._video_cache:
            self._video_cache[page] = _nailong_video_file(page)
        return self._video_cache[page]

    def play_nailong_video(self):
        """播放当前彩蛋页的视频（PPT 超链接在静态展示下点不了，改由系统播放器打开）。"""
        path = self._nailong_video(self.extra_no)
        if path is None:
            self._slide_error = (f"未找到第 {self.extra_no} 页视频：请放到 "
                                 f"「{PPT_DIR_NAME}\\{VIDEO_DIR_NAME}」或 U 盘同名目录")
            self.render()
            return False
        self._slide_error = ""
        try:
            # 取消置顶，避免系统播放器被全屏浮层压住
            self.win.attributes("-topmost", False)
        except tk.TclError:
            pass
        try:
            os.startfile(str(path))
        except OSError as exc:
            self._slide_error = f"打开视频失败：{exc}"
        self.render()
        return True

    # ---------- PPT 幻灯片 ----------
    def _ensure_slides(self, force=False):
        """缓存与当前 PPT 不一致（更新/改名/缺页）时自动重新导出。"""
        if self._rendering:
            return
        info = _ppt_info()
        extra = _extra_info()
        self.ppt_info = info
        self.extra_info = extra
        if not (force or not _all_cache_ok(info, extra)):
            self._slide_error = ""
            return
        if not info["path"]:
            self._slide_error = "找不到 PPT，请放到：" + " 或 ".join(str(d) for d in PPT_DIRS)
            return
        self._slide_error = ""
        self._rendering = True
        self.render()

        def worker():
            err = ""
            try:
                _export_slides(info)
            except Exception as exc:
                ok = False
                try:
                    ok = bool(_use_bundled_slides(info))
                except Exception:
                    ok = False
                err = "" if ok else f"导出幻灯片失败：{exc}"
            if extra["path"]:
                try:
                    _export_extra_slides(extra)
                except Exception:
                    # 导出失败：优先用包内彩蛋幻灯片，仍没有才隐藏按钮
                    try:
                        if not _use_bundled_extra_slides(extra):
                            _clear_extra_cache()
                    except Exception:
                        _clear_extra_cache()
            elif extra["count"] > 0:
                # 没有彩蛋 PPT，只有包内预渲染的彩蛋幻灯片
                try:
                    _use_bundled_extra_slides(extra)
                except Exception:
                    _clear_extra_cache()
            if self.alive:
                self.win.after(0, lambda: self._on_slides_ready(err))

        threading.Thread(target=worker, daemon=True).start()

    def reload_ppt(self):
        """手动重新加载 PPT（也可在 PPT 文件更新后自动触发）。"""
        self._ensure_slides(force=True)
        return not bool(self._slide_error)

    def _on_slides_ready(self, err: str):
        self._rendering = False
        self._slide_error = err
        self.ppt_info = _ppt_info()
        self.extra_info = _extra_info()
        cached = _cached_slides()
        cached_extra = _cached_extra_slides()
        self.extra_count = max(self.extra_info["count"],
                               max(cached_extra) if cached_extra else 0)
        if self.extra_no > self.extra_count:
            self.extra_no = max(1, self.extra_count)
        self.slide_count = max(self.ppt_info["count"],
                               max(cached) if cached else 0,
                               DEFAULT_SLIDE_COUNT)
        self.slide_map = _build_slide_map(self.ppt_info["texts"],
                                          self.ppt_info["count"] or self.slide_count)
        self._func_slides = self._detect_func_slides()
        self._nailong_slides = self._detect_nailong_slides()
        self._photo_cache.clear()
        self._video_cache.clear()
        self._sync_slide()
        if self.slide_no > self.slide_count:
            self.slide_no = self.slide_count
        self.render()

    def set_slide(self, n):
        try:
            n = int(n)
        except (TypeError, ValueError):
            return False
        if not (1 <= n <= self.slide_count):
            return False
        self.slide_no = n
        if self.bg_mode == "none":
            self.bg_mode = "ppt"
            self._apply_bg_transparency()
        self.render()
        return True

    def next_slide(self):
        if self.bg_mode == "extra":
            return self.nailong_next()
        if self.slide_no >= self.slide_count:
            return False
        self.sync_ppt = False
        self._refresh_button_labels()
        return self.set_slide(self.slide_no + 1)

    def prev_slide(self):
        if self.bg_mode == "extra":
            return self.nailong_prev()
        if self.slide_no <= 1:
            return False
        self.sync_ppt = False
        self._refresh_button_labels()
        return self.set_slide(self.slide_no - 1)

    def _sync_slide(self):
        if self.sync_ppt and self.bg_mode == "ppt":
            self.slide_no = _slide_for_line(self.index, self.slide_map,
                                            self.slide_count)

    def toggle_sync(self):
        self.sync_ppt = not self.sync_ppt
        if self.sync_ppt:
            self._sync_slide()
            self.render()
        self._refresh_button_labels()
        return self.sync_ppt

    def toggle_caption(self):
        self.show_caption = not self.show_caption
        self.render()
        self._refresh_button_labels()
        return self.show_caption

    def toggle_ppt_mode(self):
        """在 PPT 与函数演示之间切换（用于工具栏按钮 / P 快捷键）。"""
        if self.bg_mode == "ppt":
            if self.slide_no not in self._func_slides:
                self.goto_section(1)
            return "function" if self.start_function_show() else self.bg_mode
        return self.return_to_ppt() or "ppt"

    def set_bg_mode(self, mode: str) -> bool:
        mode = str(mode or "").lower()
        if mode == "function":
            return self.start_function_show()
        if mode in ("nailong", "extra"):
            return self.open_nailong()
        if mode in ("ppt", "none"):
            return self.return_to_ppt()
        return False

    def _slide_photo(self, w: int, h: int):
        """按当前画布大小缓存缩放后的 PPT 图片，避免动画重绘时反复解码。"""
        path = (_extra_slide_file(self.extra_no) if self.bg_mode == "extra"
                else _slide_file(self.slide_no))
        if not path.is_file():
            return None
        key = (str(path), w, h, path.stat().st_mtime_ns)
        if key in self._photo_cache:
            return self._photo_cache[key]
        try:
            from PIL import Image, ImageTk
            with Image.open(path) as im:
                im = im.convert("RGB")
                # 自适应屏幕：按画布宽高等比缩放（含放大），铺满可用区域
                ratio = min(w / im.width, h / im.height)
                size = (max(1, round(im.width * ratio)),
                        max(1, round(im.height * ratio)))
                if size != im.size:
                    im = im.resize(size, Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(im)
        except Exception:
            return None
        if len(self._photo_cache) > 24:
            self._photo_cache.clear()
        self._photo_cache[key] = photo
        return photo

    # ---------- 控件 ----------
    def _build_controls(self):
        bar = tk.Frame(self.win, bg="#1C070D", highlightthickness=1,
                       highlightbackground=GOLD_SOFT, bd=0)
        self.ctrl_bar = bar
        self.ctrl_buttons = []
        specs = [
            ("◀ 上一句", self.prev_line),
            ("下一句 ▶", self.next_line),
            ("⏯ 自动播放", self.toggle_autoplay),
            ("📋 节目目录", self.open_directory),
            ("✨ 函数演示", self.toggle_ppt_mode),
            ("◀ 上一页", self.prev_slide),
            ("下一页 ▶", self.next_slide),
            ("🔗 跟随稿", self.toggle_sync),
            ("🎭 提词", self.toggle_caption),
            ("🔄 重载PPT", self.reload_ppt),
            ("⛶ 沉浸/窗口", self._toggle_immersive),
            ("✕ 退出", self.close),
        ]
        for text, cmd in specs:
            btn = tk.Button(bar, text=text, command=cmd, font=(FONT, 9, "bold"),
                            bg="#3B0D17", fg=CREAM, activebackground="#5A1422",
                            activeforeground=GOLD, relief=tk.FLAT, padx=8, pady=5,
                            cursor="hand2", bd=0)
            btn.pack(side=tk.LEFT, padx=2, pady=3)
            self.ctrl_buttons.append(btn)
        self.btn_auto = self.ctrl_buttons[2]
        self.btn_mode = self.ctrl_buttons[4]
        self.btn_sync = self.ctrl_buttons[7]
        self.btn_caption = self.ctrl_buttons[8]
        self.btn_reload = self.ctrl_buttons[9]
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        self.win.bind("<Motion>", self._on_motion)

    def _on_motion(self, event=None):
        self.ctrl_bar.lift()
        self._schedule_hide_controls()

    def _schedule_hide_controls(self):
        if not hasattr(self, "ctrl_bar"):
            return
        if self._hide_controls_id is not None:
            try:
                self.win.after_cancel(self._hide_controls_id)
            except tk.TclError:
                pass
            self._hide_controls_id = None
        if self.immersive:
            self.ctrl_bar.pack(side=tk.BOTTOM, fill=tk.X)
            self._hide_controls_id = self.win.after(3500, self._hide_controls)

    def _hide_controls(self):
        self._hide_controls_id = None
        if self.alive and self.immersive:
            try:
                self.ctrl_bar.pack_forget()
            except tk.TclError:
                pass

    def _bind_keys(self):
        win = self.win
        for key in ("<space>", "<Right>", "<Down>", "<Return>"):
            win.bind(key, lambda e: self.next_line())
        for key in ("<Left>", "<Up>"):
            win.bind(key, lambda e: self.prev_line())
        win.bind("a", lambda e: self.toggle_autoplay())
        win.bind("A", lambda e: self.toggle_autoplay())
        win.bind("f", lambda e: self._toggle_immersive())
        win.bind("F", lambda e: self._toggle_immersive())
        win.bind("b", lambda e: self.toggle_function_background())
        win.bind("B", lambda e: self.toggle_function_background())
        win.bind("p", lambda e: self.toggle_ppt_mode())
        win.bind("P", lambda e: self.toggle_ppt_mode())
        win.bind("t", lambda e: self.toggle_caption())
        win.bind("T", lambda e: self.toggle_caption())
        win.bind("s", lambda e: self.toggle_sync())
        win.bind("S", lambda e: self.toggle_sync())
        win.bind("r", lambda e: self.reload_ppt())
        win.bind("R", lambda e: self.reload_ppt())
        win.bind("<Prior>", lambda e: self.prev_slide())   # PageUp
        win.bind("<Next>", lambda e: self.next_slide())    # PageDown
        win.bind("[", lambda e: self.prev_slide())
        win.bind("]", lambda e: self.next_slide())
        win.bind("<Escape>", lambda e: self.close())

    # ---------- 主持词导航 ----------
    def next_line(self):
        if self.bg_mode == "extra":
            return self.nailong_next()
        if self.index < len(self.lines) - 1:
            self.index += 1
            self._on_line_enter()
            self.render()
            return True
        return False

    def prev_line(self):
        if self.bg_mode == "extra":
            return self.nailong_prev()
        if self.index > 0:
            self.index -= 1
            self._sync_slide()
            self.render()
            return True
        return False

    def goto_section(self, section):
        target = None
        if isinstance(section, int) and 0 <= section < len(SECTIONS):
            target = section
        else:
            key = str(section).strip()
            for idx, (title, _) in enumerate(SECTIONS):
                if key == title or key == str(idx + 1) or key in title:
                    target = idx
                    break
        if target is None:
            return False
        for idx, line in enumerate(self.lines):
            if line["section"] == target:
                self.index = idx
                self._on_line_enter()
                self.render()
                return True
        return False

    def _on_line_enter(self):
        self._sync_slide()
        if self.autoplay:
            self._auto_deadline = time.monotonic() + self.auto_ms / 1000.0

    def toggle_autoplay(self):
        if self.autoplay:
            self.autoplay = False
            if self._auto_id is not None:
                try:
                    self.win.after_cancel(self._auto_id)
                except tk.TclError:
                    pass
                self._auto_id = None
        else:
            self.autoplay = True
            self._start_autoplay()
        self._refresh_button_labels()
        return self.autoplay

    def _start_autoplay(self):
        self._auto_deadline = time.monotonic() + self.auto_ms / 1000.0
        if self._auto_id is not None:
            try:
                self.win.after_cancel(self._auto_id)
            except tk.TclError:
                pass
        self._auto_tick()

    def _auto_tick(self):
        if not self.alive or not self.autoplay:
            return
        remaining = self._auto_deadline - time.monotonic()
        if remaining <= 0:
            if not self.next_line():
                self.toggle_autoplay()
                return
        self._auto_id = self.win.after(120, self._auto_tick)

    def _refresh_button_labels(self):
        if not self.alive or not hasattr(self, "btn_auto"):
            return
        self.btn_auto.config(text="⏸ 暂停自动" if self.autoplay else "⏯ 自动播放")
        self.btn_mode.config(text=("✨ 函数演示" if self.bg_mode == "ppt"
                                   else "🐉 奶龙彩蛋" if self.bg_mode == "extra"
                                   else "🖼 返回PPT"))
        self.btn_sync.config(text="🔗 跟随稿✓" if self.sync_ppt else "🔗 手动翻页")
        self.btn_caption.config(text="🎭 提词✓" if self.show_caption else "🎭 提词")

    # ---------- 联动函数绘图插件 ----------
    def toggle_function_background(self):
        return self.toggle_ppt_mode()

    def _plugins(self):
        return getattr(self.ctx, "plugins", None) if self.ctx is not None else None

    def _set_function_background(self, enable: bool):
        plugins = self._plugins()
        if plugins is None or not hasattr(plugins, "call"):
            self._started_func_bg = False
            self._refresh_button_labels()
            return False
        try:
            if enable:
                if not plugins.has("functionapp", "open_immersive"):
                    self._started_func_bg = False
                    self._refresh_button_labels()
                    return False
                ok = plugins.call("functionapp", "open_immersive")
                self._started_func_bg = ok is not False
            else:
                if self._started_func_bg:
                    plugins.call("functionapp", "close")
                self._started_func_bg = False
        except Exception:
            self._started_func_bg = False
        self._refresh_button_labels()
        return self._started_func_bg

    # ---------- 节目目录 ----------
    def open_directory(self):
        if self._dir_win is not None and self._dir_win.winfo_exists():
            self._dir_win.lift()
            return
        dlg = tk.Toplevel(self.win)
        self._dir_win = dlg
        dlg.title("节目目录")
        dlg.configure(bg=CARD_BG)
        dlg.resizable(False, False)
        dlg.attributes("-topmost", True)
        frame = tk.Frame(dlg, bg=CARD_BG)
        frame.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)
        tk.Label(frame, text="元旦晚会 · 节目目录", font=(FONT, 14, "bold"),
                 bg=CARD_BG, fg=GOLD).pack(anchor="w", pady=(0, 8))
        cur = self.lines[self.index]["section"]
        for idx, (title, items) in enumerate(SECTIONS):
            mark = "▶ " if idx == cur else "   "
            tk.Button(frame, text=f"{mark}{idx + 1:02d}. {title}（{len(items)} 句）",
                      command=lambda i=idx: self._jump_from_directory(i),
                      font=(FONT, 11, "bold" if idx == cur else "normal"),
                      bg="#4A101D" if idx == cur else CARD_BG_2, fg=CREAM,
                      activebackground="#6B1829", activeforeground=GOLD,
                      anchor="w", relief=tk.FLAT, padx=10, pady=5,
                      cursor="hand2").pack(fill=tk.X, pady=2)
        dlg.update_idletasks()
        x = self.win.winfo_rootx() + (self.win.winfo_width() - dlg.winfo_reqwidth()) // 2
        y = self.win.winfo_rooty() + max(40, (self.win.winfo_height() - dlg.winfo_reqheight()) // 2)
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)

    def _jump_from_directory(self, idx):
        if self._dir_win is not None:
            try:
                self._dir_win.destroy()
            except tk.TclError:
                pass
            self._dir_win = None
        self.goto_section(idx)

    # ---------- 绘制 ----------
    def render(self, event=None):
        if not self.alive:
            return
        c = self.canvas
        c.delete("all")
        self._click_regions = []
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50 or h < 50:
            return
        ctrl_h = self.ctrl_bar.winfo_height() if self.ctrl_bar.winfo_ismapped() else 0
        usable_h = max(200, h - ctrl_h)
        cur = self.lines[self.index]
        scale = max(0.6, min(2.2, w / 1600.0))
        pad = int(36 * scale)

        if self.bg_mode == "function":
            # 函数演示进行中：仅叠加「返回PPT / 重新播放」两个按钮，其余保持透明
            bw, bh = int(210 * scale), int(64 * scale)
            gap = int(20 * scale)
            right = w - int(36 * scale)
            top = int(26 * scale)
            x1 = right
            x0 = x1 - bw
            self._draw_pill_button(c, x0, top, x1, top + bh,
                                   "🔄 重新播放", self.replay_function, scale)
            x1 = x0 - gap
            x0 = x1 - bw
            self._draw_pill_button(c, x0, top, x1, top + bh,
                                   "🖼 返回PPT", self.return_to_ppt, scale)
            c.create_text(right, top + bh + int(16 * scale),
                          text="演示结束后停留在当前画面 · Esc 退出",
                          anchor="ne", font=(FONT, self._pt(13 * scale)),
                          fill=GOLD_SOFT)
            return

        if self.bg_mode in ("ppt", "extra"):
            photo = self._slide_photo(w, usable_h)
            if photo is not None:
                c.create_image((w - photo.width()) // 2, (usable_h - photo.height()) // 2,
                               image=photo, anchor="nw")
            else:
                c.create_text(w // 2, usable_h // 2,
                              text=self._slide_error or "正在准备 PPT 幻灯片…",
                              font=(FONT, self._pt(22 * scale), "bold"), fill=CREAM)
            if self.bg_mode == "extra":
                # 奶龙彩蛋展示：右上角「返回PPT / 上一页 / 下一页」与页码
                bw, bh = int(190 * scale), int(60 * scale)
                gap = int(16 * scale)
                right = w - int(36 * scale)
                top = int(24 * scale)
                x1 = right
                x0 = x1 - bw
                self._draw_pill_button(c, x0, top, x1, top + bh,
                                       "🖼 返回PPT", self.return_from_nailong, scale)
                if self.extra_no > 1:
                    x1 = x0 - gap
                    x0 = x1 - int(150 * scale)
                    self._draw_pill_button(c, x0, top, x1, top + bh,
                                           "◀ 上一页", self.nailong_prev, scale)
                if self.extra_no < self.extra_count:
                    x1 = x0 - gap
                    x0 = x1 - int(150 * scale)
                    self._draw_pill_button(c, x0, top, x1, top + bh,
                                           "下一页 ▶", self.nailong_next, scale)
                if _nailong_video_available(self.extra_no):
                    x1 = x0 - gap
                    x0 = x1 - int(170 * scale)
                    self._draw_pill_button(c, x0, top, x1, top + bh,
                                           "▶ 播放视频", self.play_nailong_video, scale)
                c.create_text(right, top + bh + int(14 * scale),
                              text=f"🐉 奶龙双子星  {self.extra_no} / {self.extra_count}",
                              anchor="ne", font=(FONT, self._pt(13 * scale)),
                              fill=GOLD_SOFT)
                return
            # 函数绘图页：叠加一个可点击的「播放函数演示」入口
            if self.slide_no in self._func_slides:
                bw, bh = int(320 * scale), int(80 * scale)
                bx1 = w - int(48 * scale)
                bx0 = bx1 - bw
                by1 = usable_h - int(38 * scale)
                by0 = by1 - bh
                self._draw_pill_button(c, bx0, by0, bx1, by1,
                                       "▶  点击播放函数演示", self.start_function_show,
                                       scale, sub="函数图象动画 · 播放一次后停留")
            # 节目六（奶龙双子星唱歌）页：点击进入奶龙双子星彩蛋 PPT
            elif self.slide_no in self._nailong_slides:
                bw, bh = int(340 * scale), int(80 * scale)
                bx1 = w - int(48 * scale)
                bx0 = bx1 - bw
                by1 = usable_h - int(38 * scale)
                by0 = by1 - bh
                self._draw_pill_button(c, bx0, by0, bx1, by1,
                                       "🐉  点击播放奶龙双子星", self.open_nailong,
                                       scale, sub=f"奶龙小课堂 · {self.extra_count} 页彩蛋")
            if self.show_caption:
                self._draw_caption_overlay(c, w, usable_h, pad, scale, cur, compact=True)
            return

        self._draw_caption_overlay(c, w, usable_h, pad, scale, cur, compact=False)
        self._draw_particles(c)

    def _pt(self, px: float) -> int:
        """把期望的物理像素字号换算为 Tkinter 字号（补偿 tk scaling）。"""
        try:
            sc = max(1.0, float(self.win.tk.call("tk", "scaling")))
        except Exception:
            sc = 1.0
        return max(8, int(round(px / sc)))

    def _draw_pill_button(self, c, x0, y0, x1, y1, text, action, scale, sub=None):
        """在画布上绘制可点击按钮并登记点击区域。"""
        self._round_rect(c, x0, y0, x1, y1, int(16 * scale),
                         fill=CARD_BG, outline=GOLD, width=max(2, int(2 * scale)))
        ty = (y0 + y1) // 2 - (int(10 * scale) if sub else 0)
        c.create_text((x0 + x1) // 2, ty, text=text, anchor="center",
                      font=(FONT, self._pt(20 * scale), "bold"), fill=GOLD)
        if sub:
            c.create_text((x0 + x1) // 2, ty + int(28 * scale), text=sub,
                          anchor="center", font=(FONT, self._pt(11 * scale)),
                          fill=CREAM)
        self._click_regions.append((x0, y0, x1, y1, action))

    def _draw_caption_overlay(self, c, w, usable_h, pad, scale, cur, compact=False):
        # 顶部横幅：晚会名 + 当前节目
        top_h = int(78 * scale)
        top_y = int(26 * scale)
        if compact:
            top_h = int(62 * scale)
            top_y = int(16 * scale)
        self._round_rect(c, pad, top_y, w - pad, top_y + top_h,
                         int(18 * scale), fill=CARD_BG, outline=GOLD, width=2)
        c.create_text(pad + int(26 * scale), top_y + top_h // 2,
                      text="2027 元旦联欢晚会", anchor="w",
                      font=(FONT, self._pt(24 * scale), "bold"), fill=GOLD)
        c.create_text(w - pad - int(26 * scale), top_y + top_h // 2,
                      text=cur["section_title"], anchor="e",
                      font=(FONT, self._pt(21 * scale), "bold"), fill=CREAM)

        # 底部主持词卡片
        card_w = min(w - 2 * pad, int((1200 if compact else 1420) * scale))
        card_h = int((158 if compact else 226) * scale)
        x0 = (w - card_w) // 2
        y1 = usable_h - int(26 * scale)
        y0 = y1 - card_h
        self._round_rect(c, x0, y0, x0 + card_w, y1, int(22 * scale),
                         fill=CARD_BG_2, outline=GOLD, width=2)

        speaker = cur["speaker"] or "提示"
        badge_r = int(26 * scale if compact else 30 * scale)
        bx = x0 + int(34 * scale) + badge_r
        by = y0 + card_h // 2
        c.create_oval(bx - badge_r, by - badge_r, bx + badge_r, by + badge_r,
                      fill=CARD_BG, outline=GOLD, width=2)
        c.create_text(bx, by, text=speaker,
                      font=(FONT, self._pt(21 * scale), "bold"),
                      fill=SPEAKER_COLOR.get(speaker, GOLD))

        font_px = (25 if compact else 30) * scale
        text_x = bx + badge_r + int(28 * scale)
        max_units = max(18, int((x0 + card_w - text_x - int(30 * scale)) / (font_px * 0.56)))
        rows = _wrap(cur["text"], max_units)
        line_h = int(font_px * 1.45)
        start_y = y0 + card_h // 2 - line_h * (len(rows) - 1) // 2 - int(8 * scale)
        for i, row in enumerate(rows[:4]):
            c.create_text(text_x, start_y + i * line_h, text=row, anchor="w",
                          font=(FONT, self._pt(font_px), "bold"), fill=CREAM)

        # 进度与句数
        c.create_text(x0 + card_w - int(26 * scale), y0 + int(24 * scale),
                      text=f"{self.index + 1} / {len(self.lines)}",
                      anchor="e", font=(FONT, self._pt(13 * scale)), fill=GOLD_SOFT)
        if self.autoplay:
            remain = max(0.0, min(1.0, (self._auto_deadline - time.monotonic()) /
                                  (self.auto_ms / 1000.0)))
            bar_y = y1 - int(14 * scale)
            c.create_rectangle(x0 + int(20 * scale), bar_y,
                               x0 + card_w - int(20 * scale), bar_y + int(5 * scale),
                               fill="#59202A", outline="")
            c.create_rectangle(x0 + int(20 * scale), bar_y,
                               x0 + int(20 * scale) +
                               (card_w - int(40 * scale)) * (1 - remain),
                               bar_y + int(5 * scale), fill=GOLD, outline="")
        elif not compact:
            c.create_text(x0 + card_w - int(26 * scale), y1 - int(24 * scale),
                          text="空格/下一句 · A自动 · P函数演示 · T提词 · R重载PPT · F全屏 · Esc退出",
                          anchor="e", font=(FONT, self._pt(11 * scale)), fill=GOLD_SOFT)

    @staticmethod
    def _round_rect(c, x0, y0, x1, y1, radius, fill="", outline="", width=1):
        r = max(1, min(radius, (x1 - x0) // 3, (y1 - y0) // 3))
        points = (
            x0 + r, y0, x1 - r, y0,
            x1, y0, x1, y0 + r,
            x1, y1 - r, x1, y1,
            x1 - r, y1, x0 + r, y1,
            x0, y1, x0, y1 - r,
            x0, y0 + r, x0, y0,
        )
        c.create_polygon(points, smooth=True, splinesteps=16,
                         fill=fill, outline=outline, width=width)

    # ---------- 轻量节日星火 ----------
    def _animate(self):
        if not self.alive:
            return
        now = time.monotonic()
        if now - self._last_ppt_check >= 2.0:
            self._last_ppt_check = now
            if (_ppt_info()["key"] != self.ppt_info["key"]
                    or _extra_info()["key"] != self.extra_info["key"]):
                self._ensure_slides(force=True)
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        ctrl_h = self.ctrl_bar.winfo_height() if self.ctrl_bar.winfo_ismapped() else 0
        usable_h = max(200, h - ctrl_h)
        if self.bg_mode == "none" and now >= self._next_burst:
            self._next_burst = now + random.uniform(0.8, 1.6)
            cx = random.randint(int(w * 0.1), int(w * 0.9))
            cy = random.randint(int(usable_h * 0.18), int(usable_h * 0.62))
            color = random.choice((GOLD, GOLD_SOFT, RED, "#FFE9A8"))
            for _ in range(12):
                angle = random.random() * 6.283185
                speed = random.uniform(28, 95)
                self._particles.append({
                    "x": cx, "y": cy,
                    "vx": speed * math.cos(angle),
                    "vy": speed * math.sin(angle),
                    "life": 1.0, "color": color,
                    "size": random.randint(2, 5),
                })
            self._particles = self._particles[-90:]
        step = 0.06
        for p in self._particles:
            p["x"] += p["vx"] * step
            p["y"] += p["vy"] * step
            p["vy"] += 42 * step
            p["life"] -= step * 0.85
        self._particles = [p for p in self._particles if p["life"] > 0]
        self.render()
        self._anim_id = self.win.after(60, self._animate)

    def _draw_particles(self, c):
        for p in self._particles:
            r = max(1, int(p["size"] * p["life"]))
            x, y = p["x"], p["y"]
            c.create_oval(x - r, y - r, x + r, y + r,
                          fill=p["color"], outline="")

    # ---------- 关闭 ----------
    def close(self):
        global _WINDOW
        if not self.alive:
            return
        self.alive = False
        for attr in ("_anim_id", "_auto_id", "_hide_controls_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.win.after_cancel(aid)
                except tk.TclError:
                    pass
        if self._dir_win is not None:
            try:
                self._dir_win.destroy()
            except tk.TclError:
                pass
            self._dir_win = None
        if self._started_func_bg:
            self._set_function_background(False)
        self._photo_cache.clear()
        if _WINDOW is self:
            _WINDOW = None
        try:
            self.win.destroy()
        except tk.TclError:
            pass
