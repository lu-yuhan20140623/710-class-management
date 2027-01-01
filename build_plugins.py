"""插件市场打包：生成安装包 + market.json。

用法：
    python build_plugins.py            # 闭源插件优先 Nuitka 编译，失败回退 .pyc
    python build_plugins.py functionapp  # 只重建指定插件，其余沿用旧清单条目
    python build_plugins.py --nuitka   # 强制要求 Nuitka（未安装则报错）
    python build_plugins.py --source   # 闭源插件也直接打包 .py（仅本地调试，勿发布）

产物：
    官网/plugins/packages/<id>-<version>.zip
    官网/plugins/market.json
"""

from __future__ import annotations

import ast
import hashlib
import json
import py_compile
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
PLUGIN_DIR = ROOT / "plugins"
CLOSED_DIR = ROOT / "plugins_closed"
BUILD_DIR = ROOT / "plugins_build"
SITE_DIR = ROOT / "官网" / "plugins"
PACKAGE_DIR = SITE_DIR / "packages"
MARKET_FILE = SITE_DIR / "market.json"

# 上架顺序（同时也是官网市场页的默认排序）
MARKET_IDS = [
    "time_table_editor",
    "universe_geo",
    "class_timer",
    "weekly_digest",
    "week_summary",
    "functionapp",
]

FORCE_NUITKA = "--nuitka" in sys.argv
SOURCE_MODE = "--source" in sys.argv


def read_manifest(path: Path) -> dict:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "PLUGIN":
                    data = ast.literal_eval(node.value)
                    if isinstance(data, dict):
                        return data
    raise ValueError(f"{path.name} 缺少 PLUGIN 字典")


def locate(plugin_id: str) -> tuple[Path, bool]:
    """返回 (源文件, 是否开源)。开源插件放 plugins/，闭源放 plugins_closed/。

    支持单文件插件（<id>.py）和目录插件（<id>/plugin.py，可带站点/资源文件）。
    """
    for base, is_open in ((PLUGIN_DIR, True), (CLOSED_DIR, False)):
        candidate = base / f"{plugin_id}.py"
        if candidate.exists():
            return candidate, is_open
        packaged = base / plugin_id / "plugin.py"
        if packaged.exists():
            return packaged, is_open
    raise FileNotFoundError(f"找不到插件源码：{plugin_id}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_platforms(manifest: dict) -> list[str]:
    """插件支持的平台，缺省为 Windows；Android 插件由 gradle 单独打包。"""
    raw = manifest.get("platforms")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raw = ["windows"]
    return [str(p).strip().lower() for p in raw if str(p).strip()]


def compile_with_nuitka(source: Path, plugin_id: str) -> Path | None:
    """用 Nuitka 编译成扩展模块（.pyd），源码不随包分发。"""
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    target = BUILD_DIR / f"{plugin_id}.pyd"
    if target.exists():
        target.unlink()
    cmd = [
        sys.executable, "-m", "nuitka",
        "--module",
        "--nofollow-imports",
        "--remove-output",
        "--no-pyi-file",
        "--python-flag=-OO",
        "--assume-yes-for-downloads",
        f"--output-dir={BUILD_DIR}",
        str(source),
    ]
    print("  Nuitka:", " ".join(cmd))
    try:
        result = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    except OSError as exc:
        print(f"  [Nuitka] 启动失败：{exc}")
        return None
    if result.returncode != 0 or not target.exists():
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        print("  [Nuitka] 编译失败：" + (detail[-1] if detail else "未知错误"))
        return None
    print(f"  [Nuitka] 已编译 {target.name}")
    return target


def compile_with_bytecode(source: Path, plugin_id: str) -> Path:
    """回退方案：优化字节码（无源码），可被插件加载器直接导入。"""
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    target = BUILD_DIR / f"{plugin_id}.pyc"
    if target.exists():
        target.unlink()
    py_compile.compile(str(source), cfile=str(target), doraise=True, optimize=2)
    print(f"  [字节码] 已编译 {target.name}")
    return target


def build_package(plugin_id: str) -> dict:
    source, is_open = locate(plugin_id)
    manifest = read_manifest(source)
    version = str(manifest.get("version", "1.0.0"))
    PACKAGE_DIR.mkdir(parents=True, exist_ok=True)
    package = PACKAGE_DIR / f"{plugin_id}-{version}.zip"
    package_dir = source.parent if source.parent.name == plugin_id else None

    if package_dir:
        # 目录插件：整包压缩；闭源目录额外排除明文源码与加密打包脚本
        if (package_dir / "_encrypt.py").is_file() and not SOURCE_MODE:
            result = subprocess.run(
                [sys.executable, str(package_dir / "_encrypt.py")],
                cwd=str(package_dir), capture_output=True, text=True,
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip().splitlines()
                raise RuntimeError("加密打包失败：" + (detail[-1] if detail else "未知错误"))
            print("  [加密] 已重新生成密文模块")
        skip_dirs = {"__pycache__"}
        skip_files = set()
        if not is_open and not SOURCE_MODE:
            skip_dirs.update({"src", "build", "runtime"})
            skip_files.update({"_encrypt.py", "_build_runtime.py",
                               "_sign_manifest.py", "_signing_key.bin"})
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as zf:
            for file in sorted(package_dir.rglob("*")):
                if not file.is_file():
                    continue
                rel = file.relative_to(package_dir)
                if skip_dirs.intersection(rel.parts) or rel.name in skip_files:
                    continue
                if rel.suffix == ".part":
                    continue
                zf.write(file, f"{plugin_id}/{rel.as_posix()}")
        arcname = f"{plugin_id}/"
    elif is_open or SOURCE_MODE:
        artifact = source
        arcname = source.name
    else:
        artifact = None
        if not SOURCE_MODE:
            artifact = compile_with_nuitka(source, plugin_id)
        if artifact is None:
            if FORCE_NUITKA:
                raise RuntimeError("Nuitka 不可用或编译失败（--nuitka 要求必须成功）")
            artifact = compile_with_bytecode(source, plugin_id)
        arcname = artifact.name

    if not package_dir:
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(artifact, arcname)

    item = {
        "id": plugin_id,
        "name": manifest.get("name", plugin_id),
        "version": version,
        "api_version": manifest.get("api_version", 1),
        "description": manifest.get("description", ""),
        "author": manifest.get("author", "710"),
        "category": manifest.get("category", "其他"),
        "tags": manifest.get("tags", []),
        "requires": manifest.get("requires", []),
        "homepage": manifest.get("homepage", ""),
        "open_source": manifest.get("open_source", "") if is_open else "",
        "open": is_open,
        "platforms": normalize_platforms(manifest),
        "min_app_version": str(manifest.get("min_app_version") or "2.5.0"),
        "package": f"packages/{package.name}",
        "sha256": sha256_file(package),
        "size": package.stat().st_size,
        "artifact": arcname,
    }
    print(f"[完成] {plugin_id} v{version} → {package.relative_to(ROOT)} "
          f"({item['size'] / 1024:.1f} KB)")
    return item


def main():
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    targets = [arg for arg in sys.argv[1:] if not arg.startswith("--")] or MARKET_IDS
    built = {}
    for plugin_id in targets:
        try:
            built[plugin_id] = build_package(plugin_id)
        except Exception as exc:
            print(f"[失败] {plugin_id}：{exc}")

    # 未参与本次构建的插件（Android 插件由 gradle 单独打包）沿用旧清单条目
    previous = {}
    if MARKET_FILE.exists():
        try:
            previous = json.loads(MARKET_FILE.read_text(encoding="utf-8"))
        except Exception:
            previous = {}
    items = []
    for item in previous.get("plugins", []):
        plugin_id = item.get("id")
        if not plugin_id:
            continue
        if plugin_id in built:
            items.append(built.pop(plugin_id))
        else:
            items.append(item)
    items.extend(built.values())

    market = {
        "schema": 1,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "plugins": items,
    }
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    MARKET_FILE.write_text(json.dumps(market, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(f"\n市场清单：{MARKET_FILE.relative_to(ROOT)}（{len(items)} 个插件）")
    if any(not item["open"] and item["artifact"].endswith(".pyc") for item in items):
        print("提示：闭源插件当前用 .pyc 回退打包；安装 Nuitka + C 编译器后重新运行可生成 .pyd。")


if __name__ == "__main__":
    main()
