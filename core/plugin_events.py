"""极简事件总线。

订阅关系与待派发队列已迁至 C++ 核心（native/src/core_misc.cpp 顶部注释），
此处只做转发：on/off/clear 调用 core.events.* 登记「动作名订阅」，
emit 按核心返回的订阅者逐个回调（本地回调由本模块用 py.event.N 动作名代持）。
"""

from __future__ import annotations

import itertools
from collections import defaultdict

from core import native

_handlers = defaultdict(list)   # 事件 → 本地回调（保持原有 on(...) 用法）
_names = {}                     # id(回调) → 动作名
_nodes = {}                     # 动作名 → 回调
_counter = itertools.count(1)


def _action_of(handler) -> str:
    """给本地回调分配一个稳定的动作名，供 C++ 侧记录订阅。"""
    key = id(handler)
    name = _names.get(key)
    if name is None:
        name = f"py.event.{next(_counter)}"
        _names[key] = name
        _nodes[name] = handler
    return name


def on(event: str, handler):
    """订阅事件，返回 handler 方便链式使用。"""
    if handler not in _handlers[event]:
        _handlers[event].append(handler)
    native.try_call("core.events.on", {"event": event, "action": _action_of(handler)})
    return handler


def off(event: str, handler):
    try:
        _handlers[event].remove(handler)
    except (KeyError, ValueError):
        pass
    name = _names.get(id(handler))
    if name:
        native.try_call("core.events.off", {"event": event, "action": name})


def emit(event: str, **payload) -> list:
    """广播事件；逐个捕获异常，避免一个插件出错拖垮其他插件。"""
    ok, names = native.try_call("core.events.emit", {"event": event, "payload": payload})
    subscripts = names if ok and isinstance(names, list) else []

    planned, seen = [], set()
    for name in subscripts:
        handler = _nodes.get(name)
        if handler is None:
            planned.append(("action", name))       # 订阅方是真正的核心动作
        else:
            planned.append(("handler", handler))
            seen.add(name)
    # 核心不可用时仍派发给本地已登记的订阅者
    for handler in list(_handlers.get(event, [])):
        if _names.get(id(handler)) not in seen:
            planned.append(("handler", handler))

    results = []
    for kind, item in planned:
        try:
            if kind == "handler":
                results.append(item(**payload))
            else:
                results.append(native.call(item, dict(payload)))
        except Exception:
            import traceback
            traceback.print_exc()
    return results


def clear():
    _handlers.clear()
    _names.clear()
    _nodes.clear()
    native.try_call("core.events.clear")
