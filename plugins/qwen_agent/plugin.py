# -*- coding: utf-8 -*-
"""千问 Agent 插件。

把 qwAgent 项目整理为课程表插件：
- 主界面「更多功能」新增入口，打开插件窗口
- 任务交给已登录的千问网页会话，按 JSON 协议在本机执行命令并回传结果
- 登录态、日志、截图写入 plugins_data/qwen_agent/
- 优先使用 Cua Driver 后台投递，缺失时自动回退系统输入
"""

PLUGIN = {
    "id": "qwen_agent",
    "name": "千问 Agent",
    "version": "1.0.0",
    "api_version": 1,
    "description": "把任务交给已登录的千问网页会话，自动在本机执行命令并回传结果",
    "author": "710",
    "requires": [],
    "priority": 60,
    "category": "工具",
    "tags": ["千问", "AI", "自动化", "任务代理"],
}

_WINDOW = None


def register(ctx):
    ctx.ui.add_main_menu("🤖  千问 Agent", lambda: open_window(ctx), order=60)


def open_window(ctx):
    global _WINDOW
    from .window import QwenAgentWindow

    if _WINDOW is not None:
        try:
            if _WINDOW.win.winfo_exists():
                _WINDOW.win.deiconify()
                _WINDOW.win.lift()
                return _WINDOW
        except Exception:
            _WINDOW = None
    _WINDOW = QwenAgentWindow(ctx)
    return _WINDOW
