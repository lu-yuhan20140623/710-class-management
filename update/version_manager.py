"""版本与代码哈希：识别安装版本、校验代码完整性、为补丁提供依据。

实现已迁至 C++ 核心（native/src/update.cpp），此处只做转发：
动作名 = "update.version." + 原函数名，哈希计算、代码扫描与状态比对全在 C++ 里。

打包产物 version.json 记录每个代码文件的 sha256 以及整包哈希（bundle_hash），
补丁以 bundle_hash 作为「基准版本」判断是否可以直接增量替换。
"""
from pathlib import Path

from core import native

APP_SUBDIR = "app"
MANIFEST_NAME = "version.json"

CODE_PACKAGES = ("core", "store", "view", "net", "plug", "win", "update")
CODE_ROOT_FILES = ("compat.py",)


def base_dir() -> Path:
    """安装目录：打包后为 exe 所在目录，开发时为源码根目录。"""
    return Path(native.call("update.version.base_dir"))


def app_dir() -> Path:
    """业务代码目录：打包后为 <安装目录>/app，开发时回退到源码目录。"""
    return Path(native.call("update.version.app_dir"))


def manifest_path() -> Path:
    return Path(native.call("update.version.manifest_path"))


def sha256_file(path: Path) -> str:
    return native.call("update.version.sha256_file", {"path": str(path)})


def bundle_hash(files: dict) -> str:
    """整包哈希：文件名 + 文件哈希按名称排序后整体 sha256。"""
    return native.call("update.version.bundle_hash", {"files": files})


def load_manifest():
    return native.call("update.version.load_manifest") or None


def manifest_files(manifest) -> dict:
    """兼容两种写法：{"a.py": "hash"} 或 {"a.py": {"sha256": "hash"}}。"""
    return native.call("update.version.manifest_files", {"manifest": manifest or {}})


def iter_code_files(root: Path = None):
    """遍历业务代码文件，产出 (路径, 相对路径) —— 相对路径用 / 分隔，便于写进清单。"""
    rows = native.call("update.version.iter_code_files",
                       {"root": str(root) if root else ""})
    for path, rel in rows:
        yield Path(path), rel


def scan_code() -> dict:
    return native.call("update.version.scan_code")


def status() -> dict:
    return native.call("update.version.status")


def describe() -> str:
    return native.call("update.version.describe")
