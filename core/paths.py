"""统一的路径定位：区分「代码目录」与「用户数据目录」。

打包后业务代码在 <安装目录>/app，用户数据与插件在 <安装目录>；
开发态两者都是仓库根目录。各模块统一从这里取路径，
不再各自用 __file__ 推算，避免代码分层后数据文件找不到。
"""
import sys
from pathlib import Path


def app_root() -> Path:
    """用户数据、日志、插件目录所在位置（安装目录 / 仓库根目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.resolve()
    return Path(__file__).resolve().parents[1]


def code_root() -> Path:
    """业务代码目录（core/ view/ win/ 等包的父目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.resolve() / "app"
    return Path(__file__).resolve().parents[1]
