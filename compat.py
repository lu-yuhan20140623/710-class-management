"""旧模块名兼容层：让插件里的 `import ui` / `from score_records import ...` 继续可用。

业务代码已按 core / store / view / net / plug / win / update 分层，
但插件市场分发的插件（含第三方投稿）仍按旧平铺模块名导入。
这里把旧名字注册成新模块的别名，插件无需改动即可运行。
"""

import importlib
import sys

# 旧模块名 -> 新模块路径
ALIASES = {
    # core
    "version": "core.version",
    "instance_guard": "core.instance_guard",
    "autostart": "core.autostart",
    "auth": "core.auth",
    "roles": "core.roles",
    "time_debug": "core.time_debug",
    "touch_scroll": "core.touch_scroll",
    "touch_keyboard": "core.touch_keyboard",
    "html_view": "core.html_view",
    "plugin_events": "core.plugin_events",
    # store
    "schedule_core": "store.schedule_core",
    "score_data": "store.score_data",
    "score_records": "store.score_records",
    "homework": "store.homework",
    # view
    "ui_theme": "view.ui_theme",
    "ui_tokens": "view.ui_tokens",
    "ui_round": "view.ui_round",
    "ui_preview": "view.ui_preview",
    "ui_dialogs": "view.ui_dialogs",
    "ui": "view.ui",
    "ui_v2": "view.ui_v2",
    "charts": "view.charts",
    "hygiene": "view.hygiene",
    "score_cards": "view.score_cards",
    "score_groups": "view.score_groups",
    "score_menu": "view.score_menu",
    "score_reports": "view.score_reports",
    "score_scoring": "view.score_scoring",
    "score_students": "view.score_students",
    "student_score": "view.student_score",
    "plugin_center": "view.plugin_center",
    "plugin_market": "view.plugin_market",
    # net
    "lan_server": "net.lan_server",
    "cloud_api": "net.cloud_api",
    "cloud_relay": "net.cloud_relay",
    "ball_bridge": "net.ball_bridge",
    # plug
    "plugin_api": "plug.plugin_api",
    # win
    "main": "win.main",
    "entry": "win.entry",
    "backend": "win.backend",
    "backend_service": "win.backend_service",
    "overlay_window": "win.overlay_window",
    "homework_overlay": "win.homework_overlay",
    "floating_ball": "win.floating_ball",
    "floating_ball_service": "win.floating_ball_service",
    # update
    "updater": "update.updater",
    "update_checker": "update.update_checker",
    "version_manager": "update.version_manager",
}

_installed = False


def install(force: bool = False) -> bool:
    """把旧名字注册进 sys.modules；已安装过则直接返回。"""
    global _installed
    if _installed and not force:
        return True
    for old, new in ALIASES.items():
        if old in sys.modules:
            continue
        try:
            sys.modules[old] = importlib.import_module(new)
        except Exception:
            # 单个模块导入失败不影响其他别名
            continue
    _installed = True
    return True
