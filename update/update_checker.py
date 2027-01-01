"""在线更新：检查 Gitee 版本清单、自动选择 renew 补丁或完整安装包、后台下载。

实现已迁至 C++ 核心（native/src/update.cpp），此处只做转发：
动作名 = "update." + 原函数名；本文件不再做版本比较、网络请求、文件读写与下载。
下载进度改由「进度对象轮询」（update.download_progress / update.cancel_download），
prepare() 的公参 progress / should_cancel 保持原样，内部用后台线程轮询回放给界面。

清单放在仓库 update/latest.json（raw 地址），格式：

    {
      "version": "2.1.0",
      "published_at": "2026-11-20",
      "previous_version": "2.0.0",
      "exe_changed": false,
      "notes": "本次更新内容……",
      "release_url": "https://gitee.com/<用户>/<仓库>/releases/tag/v2.1.0",
      "renew": {"url": "https://…/renew_2.0.0_to_2.1.0.zip", "sha256": "…"},
      "setup": {"url": "https://…/ClassSchedule_Setup_2.1.0.exe", "sha256": "…"}
    }

选择规则：
  * 当前版本 == previous_version 且 renew 存在且 exe 未变 → 下载 renew（只含改动文件）
  * 其他情况（跨版本、renew 缺失、exe 有更新）→ 下载 setup 完整安装包
"""
import os
import threading
from pathlib import Path

from core import native, paths
from core.version import VERSION, RENDER_VERSION

REPO = "lu-yuhan20140623/710"
MANIFEST_URL = f"https://gitee.com/{REPO}/raw/master/update/latest.json"
CHECK_INTERVAL = 6 * 3600      # 每 6 小时最多检查一次
HTTP_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 300         # 单次下载总时限（秒），超时按失败处理
MAX_DOWNLOAD = 300 * 1024 * 1024
CANCEL_MESSAGE = "已取消下载"   # 下载窗口点“取消”时返回，已下部分保留供续传


# ---------------- 路径（纯路径计算，核心未提供对应动作） ----------------
def base_dir() -> Path:
    return paths.app_root()

def updates_dir() -> Path:
    d = base_dir() / "updates"
    try:
        d.mkdir(parents=True, exist_ok=True)
        return d
    except OSError:
        # 安装目录不可写（例如装在 Program Files）时退到用户目录
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ClassSchedule" / "updates"
        d.mkdir(parents=True, exist_ok=True)
        return d


def state_path() -> Path:
    return base_dir() / "update_state.json"


def pending_path() -> Path:
    return updates_dir() / "pending.json"


# ---------------- 版本 ----------------
def version_tuple(text: str) -> tuple:
    return tuple(native.call("update.version_tuple", {"text": text}))


def is_newer(version: str) -> bool:
    """仅比较引擎版本（3 位）。"""
    return native.call("update.is_newer", {"version": version})


def compare_versions(manifest: dict) -> dict:
    """同时比对引擎版本与 Windows 渲染版本。

    返回 {update_available, engine_newer, render_newer, local_engine,
          local_render, remote_engine, remote_render}。
    """
    return native.call("update.compare_versions", {"manifest": manifest or {}})


def local_versions() -> dict:
    """本机 {engine, render} 版本。"""
    return native.call("update.local_versions") or {}


def remote_render_version(manifest: dict) -> str:
    """清单里的 Windows 渲染版本（4 位）。"""
    try:
        return str((manifest or {}).get("site", {}).get("windows_version")
                   or (manifest or {}).get("render_version") or "")
    except Exception:
        return ""


def manifest_url() -> str:
    """settings.json 里的 update_manifest 可覆盖默认地址（便于内网/调试）。"""
    return native.call("update.manifest_url")


def sha256_file(path: Path) -> str:
    return native.call("update.sha256_file", {"path": str(path)})


# ---------------- 检查 ----------------
def fetch_manifest() -> dict | None:
    """读取远程清单；任何异常都返回 None。"""
    return native.call("update.fetch_manifest") or None


def check(force: bool = False) -> dict | None:
    """有新版本时返回清单，否则 None。默认 6 小时内不重复请求。"""
    return native.call("update.check", {"force": bool(force)}) or None


def choose_kind(manifest: dict) -> str | None:
    """renew（增量）或 setup（完整包）。"""
    return native.call("update.choose_kind", {"manifest": manifest})


# ---------------- 下载 ----------------
_POLL_INTERVAL = 0.1   # 轮询 C++ 进度对象的间隔（秒）


def _forward_download(action: str, args: dict, progress, should_cancel) -> tuple:
    """转发下载类动作，同时把 C++ 的进度对象回放成原来的回调。

    Python 原实现是 _download() 直接调 progress(done, total)、每读一块轮询
    should_cancel()；C++ 侧没有回调，改为进度对象 + 轮询：
      update.download_progress → {active, path, done, total, cancelled}
      update.cancel_download   → 置取消标记（保留 .part 供续传）
    因此这里起一个后台线程轮询并回调，progress / should_cancel 签名不变，界面代码不用改。

    与旧实现的差异（无法完全等价）：
      * C++ 一次性取回整个响应体、拿不到 Content-Length，进度只在开始（已下载字节数）
        和结束（文件总大小）各上报一次，不再每 64KB 刷新一次；
      * 请求真正开始前（active 为 false）点取消会被忽略，需要再次点击。
    """
    if progress is None and should_cancel is None:
        return tuple(native.call(action, args))

    stop = threading.Event()
    last = [None]

    def watch():
        while not stop.wait(_POLL_INTERVAL):
            try:
                info = native.call("update.download_progress") or {}
                done = int(info.get("done") or 0)
                total = int(info.get("total") or 0)
                if (done, total) != last[0]:
                    last[0] = (done, total)
                    if progress is not None:
                        try:
                            progress(done, total)
                        except Exception:
                            pass
                if info.get("active") and should_cancel is not None and should_cancel():
                    native.call("update.cancel_download")
            except Exception:
                return

    watcher = threading.Thread(target=watch, name="update-progress", daemon=True)
    watcher.start()
    try:
        return tuple(native.call(action, args))
    finally:
        stop.set()
        watcher.join(timeout=1.0)


def prepare(manifest: dict, progress=None, should_cancel=None) -> tuple:
    """按清单下载合适的更新文件，并写入 pending.json。

    progress(done, total)：下载进度回调，total 为 0 表示服务器未提供大小。
    should_cancel()：返回 True 时中止下载（已下载部分保留，供断点续传）。
    """
    return _forward_download("update.prepare", {"manifest": manifest}, progress, should_cancel)


def check_and_prepare(force: bool = False) -> tuple:
    """检查 + 下载的统一入口；失败静默，不打扰用户。"""
    return tuple(native.call("update.check_and_prepare", {"force": bool(force)}))


def auto_check_background(force: bool = False) -> tuple:
    """后台（开机自启的 backend）调用：检查 + 下载，失败静默。"""
    return tuple(native.call("update.auto_check_background", {"force": bool(force)}))


# ---------------- 待安装 ----------------
def load_pending() -> dict | None:
    return native.call("update.load_pending") or None


def clear_pending():
    native.call("update.clear_pending")


def manual_download_hint(pending: dict | None = None) -> str:
    return native.call("update.manual_download_hint", {"pending": pending or None})
