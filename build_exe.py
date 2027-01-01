"""PyInstaller 打包：生成解耦的多文件运行目录。

产物结构（dist/）：
    ClassSchedule.exe            教师端启动器（加载 app/main.py，无控制台）
    ClassSchedule_Student.exe    学生端启动器
    ClassSchedule_Duty.exe       值日生端启动器
    ClassSchedule_Viewer.exe     查看信息启动器（免密只读）
    ClassSchedule_Backend.exe    后台常驻服务启动器
    ClassSchedule_Overlay.exe    倒计时窗口启动器
    ClassSchedule_Homework.exe   作业展示启动器
    ClassSchedule_Ball.exe       桌面悬浮球启动器
    _internal/                   全部 exe 共享的 Python 运行时与第三方依赖
    app/*.py                     业务代码，补丁可按文件替换
    version.json                 版本号 + 每个文件 sha256 + 整包哈希

所有启动器都用 onedir 模式：每个 exe 只携带自己的启动字节码，
Python 运行时、标准库和依赖统一放进 _internal/ 共享，避免重复打包同一套运行时。

业务代码不打进 exe，因此修改代码后只需替换 app/ 下对应文件即可。
所有 exe 均为窗口模式（--noconsole），启动器把 print 重定向到 logs/*.log。
"""
import ast
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
DIST = ROOT / "dist"
BUILD = ROOT / "build"
RUNTIME_DIR = "_internal"

CLEAN = "--clean" in sys.argv or "-c" in sys.argv

# C++ 核心 DLL：与 exe 同目录发布，Python 侧（core/native.py）惰性加载
CORE_DLL = ROOT / "timetable_core.dll"

# 业务代码按分层包发布：app/ 下保持 core/ store/ view/ net/ plug/ win/ update/ 结构
CODE_PACKAGES = ["core", "store", "view", "net", "plug", "win", "update"]
CODE_ROOT_FILES = ["compat.py"]


def iter_code_files():
    """产出 (源文件, 相对 app 目录的 posix 路径)，供复制与清单使用。"""
    for pkg in CODE_PACKAGES:
        d = ROOT / pkg
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            yield p, p.relative_to(ROOT).as_posix()
    for name in CODE_ROOT_FILES:
        p = ROOT / name
        if p.is_file():
            yield p, name

# 随包发布的默认名单（班级 / 学生 / 分组），安装后无需重新录入
DATA_FILES = [
    "class_data.txt",
    "student_data.txt",
    "group_data.txt",
]

# 已改为官网插件市场在线安装的插件，不随安装包发布
PLUGIN_EXCLUDE = {"schedule_editor.py", "time_table_editor.py",
                  "universe_geo.py", "universe_geo", "qwen_agent"}

# (exe 名, 启动器, 是否隐藏控制台, 图标) —— 全部窗口模式，不弹黑色控制台
SPECS = [
    ("ClassSchedule", "launcher_main.py", True, "teacher.ico"),
    ("ClassSchedule_Student", "launcher_student.py", True, "student.ico"),
    ("ClassSchedule_Duty", "launcher_duty.py", True, "duty.ico"),
    ("ClassSchedule_Viewer", "launcher_viewer.py", True, "viewer.ico"),
    ("ClassSchedule_Backend", "launcher_backend.py", True, "app.ico"),
    ("ClassSchedule_Overlay", "launcher_overlay.py", True, "app.ico"),
    ("ClassSchedule_Homework", "launcher_homework.py", True, "app.ico"),
    ("ClassSchedule_Ball", "launcher_ball.py", True, "app.ico"),
]

LAUNCHERS = [s[1] for s in SPECS]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def bundle_hash(files: dict) -> str:
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(f"{name}\0{files[name]}\n".encode("utf-8"))
    return h.hexdigest()


def local_module_names() -> set:
    return set(CODE_PACKAGES) | {Path(f).stem for f in LAUNCHERS} | {"compat"}


def collect_hidden_imports() -> list:
    """扫描业务代码的 import，补进 exe，避免启动时缺标准库/子模块。"""
    local = local_module_names()
    mods = set()
    for path, _ in iter_code_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    mods.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods.add(node.module.split(".")[0])
                if node.module == "tkinter":
                    for alias in node.names:
                        mods.add(f"tkinter.{alias.name}")
    mods -= local
    mods |= {
        "tkinter", "tkinter.ttk", "tkinter.messagebox",
        "tkinter.simpledialog", "tkinter.filedialog",
        "ctypes.wintypes",  # ctypes 子模块需显式声明，否则 onedir 启动导入失败
        # 归档 XLSX 用（不会自动被 PyInstaller 完整收集）
        "openpyxl", "openpyxl.workbook", "openpyxl.worksheet",
        "openpyxl.styles", "openpyxl.utils", "et_xmlfile",
        # 悬浮球图片皮肤用（plugins/assets/*.png 裁圆）
        "PIL", "PIL.Image", "PIL.ImageDraw", "PIL.ImageOps", "PIL.ImageTk",
        # 插件在运行期动态导入，PyInstaller 静态分析看不到，必须显式声明
        # 元旦晚会提词器用 win32com 导出 PPT 幻灯片
        "win32com", "win32com.client", "win32com.client.dynamic",
        "pythoncom", "pywintypes", "win32api", "win32con",
    }
    return sorted(mods)


def build_exe(exe_name: str, entry: str, noconsole: bool, icon_name: str,
              hidden: list, stage: Path):
    print(f"\n{'=' * 60}")
    print(f"打包 {exe_name}  ←  {entry}")
    print(f"{'=' * 60}")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        f"--name={exe_name}",
        "--onedir",
        f"--distpath={stage}",
        f"--workpath={BUILD / exe_name}",
        f"--specpath={BUILD}",
        f"--contents-directory={RUNTIME_DIR}",
        "--noconfirm",
        "--collect-submodules=tkinter",
        # 云同步的 AES-GCM（OpenSSL 二进制由 PyInstaller 钩子收集）
        "--collect-submodules=cryptography",
        # openpyxl 的可选加速依赖：缺了会自动回退到标准库，
        # 但打进包里会多带 20+ MB 的 OpenBLAS 和 5 MB 的 lxml
        "--exclude-module=numpy",
        "--exclude-module=lxml",
        # 皮肤图片只用 PNG/JPEG，不需要 AVIF 解码器
        "--exclude-module=PIL._avif",
    ]
    if noconsole:
        cmd.append("--noconsole")
    icon = ROOT / "assets" / icon_name
    if icon.exists():
        cmd.append(f"--icon={icon}")
    for m in hidden:
        cmd.append(f"--hidden-import={m}")
    # 业务代码必须从 app/ 加载，禁止打进 exe
    for m in sorted(local_module_names()):
        cmd.append(f"--exclude-module={m}")
    cmd.append(str(ROOT / entry))

    print("  命令:", " ".join(cmd))
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        print(f"[失败] {exe_name}")
        sys.exit(1)

    staged = stage / exe_name
    shutil.copy2(staged / f"{exe_name}.exe", DIST / f"{exe_name}.exe")
    runtime = DIST / RUNTIME_DIR
    if not runtime.exists():
        # 四个 exe 的入口字节码在各自 exe 内，运行时目录只需发布一份
        shutil.copytree(staged / RUNTIME_DIR, runtime)
    print(f"[完成] {exe_name}")


def main():
    if CLEAN:
        for d in (DIST, BUILD):
            if d.exists():
                shutil.rmtree(d)
        print("已清理旧产物")

    DIST.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    stage = BUILD / "onedir"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    runtime = DIST / RUNTIME_DIR
    if runtime.exists():
        shutil.rmtree(runtime)
    hidden = collect_hidden_imports()

    for exe_name, entry, noconsole, icon_name in SPECS:
        build_exe(exe_name, entry, noconsole, icon_name, hidden, stage)

    # 发布业务代码（保持 core/ view/ 等分层目录结构）
    app_dir = DIST / "app"
    if app_dir.exists():
        shutil.rmtree(app_dir)
    app_dir.mkdir(parents=True)
    published = 0
    for src, rel in iter_code_files():
        dst = app_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        published += 1
    print(f"  发布业务代码：{published} 个文件（{', '.join(CODE_PACKAGES)}）")

    # C++ 核心 DLL 与 exe 同目录（core/native.py 按 exe 所在目录查找）
    if CORE_DLL.is_file():
        shutil.copy2(CORE_DLL, DIST / CORE_DLL.name)
        print(f"  发布 C++ 核心：{CORE_DLL.name}")
    else:
        print(f"  [警告] 未找到 {CORE_DLL.name}，产物将无法加载业务核心")

    # 官网总图标：自动更新窗口任务栏图标统一用 app.ico，不用四端身份图标
    app_icon = ROOT / "assets" / "app.ico"
    if app_icon.is_file():
        shutil.copy2(app_icon, DIST / app_icon.name)
        print("  发布官网总图标：app.ico")

    # 插件目录：保持目录结构发布（运行期自动扫描，不进 version.json 补丁清单）
    plugin_src = ROOT / "plugins"
    if plugin_src.is_dir():
        plugin_dst = DIST / "plugins"
        if plugin_dst.exists():
            shutil.rmtree(plugin_dst)

        def _ignore_plugins(dirname, names):
            ignored = {n for n in names if n in ("__pycache__", "data") or n.endswith(".pyc")}
            if Path(dirname).resolve() == plugin_src.resolve():
                ignored |= {n for n in names if n in PLUGIN_EXCLUDE}
            return ignored

        shutil.copytree(plugin_src, plugin_dst, ignore=_ignore_plugins)
        print(f"  发布插件：{len(list(plugin_dst.rglob('*.py')))} 个文件"
              f"（排除市场插件 {', '.join(sorted(PLUGIN_EXCLUDE))}）")

    # 默认名单：目标目录已有数据时不覆盖，避免升级冲掉真实积分
    for name in DATA_FILES:
        src = ROOT / name
        if not src.exists():
            continue
        dst = DIST / name
        if dst.exists():
            print(f"  保留已有数据 {name}")
            continue
        if name in ("group_data.txt", "student_data.txt"):
            # 默认名单只带结构，积分清零，不带开发时的测试记录
            try:
                data = json.loads(src.read_text(encoding="utf-8"))
                if name == "group_data.txt":
                    for groups in data.values():
                        for group in groups.values():
                            group["total_score"] = 0
                            group["record"] = []
                else:
                    for students in data.values():
                        for stu in students.values():
                            stu["records"] = []
                            stu["total_score"] = 0
                dst.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                               encoding="utf-8")
                print(f"  预置默认名单 {name}（积分已归零）")
                continue
            except Exception as exc:
                print(f"  [警告] 处理 {name} 失败，改为原样复制：{exc}")
        shutil.copy2(src, dst)
        print(f"  预置默认名单 {name}")

    sys.path.insert(0, str(ROOT))
    from core.version import VERSION, RENDER_VERSION

    files = {}
    for _, rel in iter_code_files():
        p = app_dir / rel
        files[rel] = {"sha256": sha256_file(p), "size": p.stat().st_size}

    # 运行文件（各启动器 exe + 核心 DLL）哈希：补丁据此提示是否需要覆盖运行文件
    exe_hashes = {
        p.name: sha256_file(p)
        for p in sorted(list(DIST.glob("*.exe")) + list(DIST.glob("*.dll")))
    }
    flat = {name: info["sha256"] for name, info in files.items()}

    manifest = {
        "version": VERSION,              # 引擎版本（3 位，全端一致）
        "render_version": RENDER_VERSION, # Windows 渲染版本（4 位，本机自动更新比对用）
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "bundle_hash": bundle_hash(flat),
        "files": files,
        "exe": exe_hashes,
    }
    (DIST / "version.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{'=' * 60}")
    print(f"打包完成：{VERSION}")
    print(f"产物目录：{DIST}")
    print(f"代码文件：{len(files)} 个")
    print(f"整包哈希：{manifest['bundle_hash']}")
    for f in sorted(DIST.glob("*.exe")):
        mb = f.stat().st_size / 1024 / 1024
        print(f"  {f.name:30s} {mb:7.1f} MB")
    runtime_size = sum(f.stat().st_size for f in runtime.rglob("*") if f.is_file())
    print(f"  {RUNTIME_DIR + '/':30s} {runtime_size / 1024 / 1024:7.1f} MB (全部 exe 共用)")
    print(f"  {'app/*.py':30s} {sum(i['size'] for i in files.values()) / 1024:7.1f} KB")


if __name__ == "__main__":
    main()
