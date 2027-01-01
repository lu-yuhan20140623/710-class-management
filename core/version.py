"""程序版本号：每次发版修改 C++ 核心产物（或打包时写入的 version.json）。

实现已迁至 C++ 核心（core.version.info 读取 version.json），此处只做转发，
保留 VERSION / RENDER_VERSION 常量供打包脚本与各模块读取；核心不可用时退回字面量。

版本号语义（引擎 / 渲染两套，见 CHANGELOG 与项目记忆 §8）：
    VERSION        引擎版本（3 位 MAJOR.MINOR.PATCH，全端一致）
    RENDER_VERSION Windows 端渲染版本（4 位 MAJOR.MINOR.PATCH.BUILD，仅本端界面/构建批次）
自动更新同时比对两者：引擎更新或渲染更新任一成立即提示升级。
"""

from core import native

_FALLBACK_VERSION = "4.1.0"
_FALLBACK_RENDER_VERSION = "4.1.0.3"


def _info() -> dict:
    ok, value = native.try_call("core.version.info")
    if not ok or not isinstance(value, dict):
        return {}
    return value


def _read_version() -> str:
    return str(_info().get("version") or "")


def _read_render_version() -> str:
    return str(_info().get("render_version") or "")


VERSION = _read_version() or _FALLBACK_VERSION
RENDER_VERSION = _read_render_version() or _FALLBACK_RENDER_VERSION
