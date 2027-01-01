# -*- coding: utf-8 -*-
r"""千问 Agent 核心（课程表插件版）。

原理：
  - Playwright 只用于 DOM 只读（读取滑块/轨道坐标、读取回答、检测验证码）。
  - 所有交互（点击滑块、拖动、点击发送）用 ctypes/user32.mouse_event 发系统级鼠标事件，
    浏览器收到 isTrusted=True，与真人操作等价，区别于 CDP 注入事件。
  - 滑块拖动按 tracks.json 里的真人轨迹（时间-位移-抖动曲线）重放。
  - 优先用 Cua Driver 后台投递，缺失时自动退回系统输入（user32/SendInput）。

依赖：playwright, ctypes(内置)。运行需宿主机交互桌面。
登录态、日志、截图统一写入 plugins_data/qwen_agent/。
"""
import os, re, sys, time, json, math, random, subprocess, tempfile, ctypes, ctypes.wintypes

u = ctypes.windll.user32
u.SetProcessDPIAware()
SCREEN_W = u.GetSystemMetrics(0)
SCREEN_H = u.GetSystemMetrics(1)

# 插件代码目录：tracks.json 等随插件发布的只读资源
PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
# 自带依赖：playwright / pyee / greenlet 随插件一起发布，优先从插件 _deps 加载，
# 避免依赖宿主机是否安装这些库。置于 sys.path 最前，覆盖系统同名包。
_DEPS_DIR = os.path.join(PLUGIN_DIR, "_deps")
if os.path.isdir(_DEPS_DIR) and _DEPS_DIR not in sys.path:
    sys.path.insert(0, _DEPS_DIR)
# 插件数据目录：登录态、日志、截图（打包后与 plugins/ 同级）
APP_DIR = os.path.dirname(os.path.dirname(PLUGIN_DIR))
DATA_DIR = os.path.join(APP_DIR, "plugins_data", "qwen_agent")

BASE_DIR = PLUGIN_DIR  # 兼容旧代码：未指定执行目录时默认用插件目录
TRACKS_FILE = os.path.join(PLUGIN_DIR, "tracks.json")
LOG = os.path.join(DATA_DIR, "replay.log")
PROFILE_DIR = os.path.join(DATA_DIR, "edge_profile")  # 持久登录态，IP 风控前置条件

BUNDLED_CUA_EXE = os.path.join(PLUGIN_DIR, "_tools", "cua-driver", "cua-driver.exe")
DEFAULT_CUA_EXE = r"C:\Users\10324\AppData\Local\Programs\Cua\cua-driver\bin\cua-driver.exe"


def _find_cua_exe():
    """按 环境变量 > 插件自带 > 常见安装路径 > PATH 顺序查找 cua-driver。

    插件自带版本（_tools/cua-driver/，含 sdk.dll 与 node runtime）优先，
    保证换机后无需另装 Cua Driver 即可后台投递。
    """
    env = os.environ.get("QWEN_CUA_EXE")
    if env and os.path.isfile(env):
        return env
    if os.path.isfile(BUNDLED_CUA_EXE):
        return BUNDLED_CUA_EXE
    if os.path.isfile(DEFAULT_CUA_EXE):
        return DEFAULT_CUA_EXE
    for name in ("cua-driver.exe", "cua-driver"):
        found = None
        for base in os.environ.get("PATH", "").split(os.pathsep):
            candidate = os.path.join(base, name)
            if os.path.isfile(candidate):
                found = candidate
                break
        if found:
            return found
    return ""


CUA_EXE = _find_cua_exe()


def _no_window_kwargs():
    """subprocess 通用参数：完全隐藏子进程控制台窗口。

    插件跑在无控制台的 GUI（PyInstaller windowed）进程里；subprocess 启动
    cua-driver / cmd / powershell 这类控制台程序时，Windows 会为每个子进程
    新建一个可见的黑窗口，换机后表现为「一直弹命令行窗口」。CREATE_NO_WINDOW
    让子进程不分配控制台，STARTUPINFO 的 SW_HIDE 再兜底一次。
    """
    kwargs = {}
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        kwargs["creationflags"] = flags
        si = subprocess.STARTUPINFO()
        si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0x0001)
        si.wShowWindow = 0  # SW_HIDE
        kwargs["startupinfo"] = si
    return kwargs


# Cua Driver 用「后台 daemon + call 连接」的模式工作：call 只是连到运行中的
# daemon（命名管道）。别的电脑只拷了 exe、没装/没自启动 daemon 时 call 会失败。
# 这里用插件私有 socket，按需自行拉起 daemon，不依赖系统是否安装过 Cua。
CUA_SOCKET = r"\\.\pipe\qwen-agent-cua-" + str(os.getpid())
_CUA_DAEMON_READY = False


def _cua_run(args, timeout=20):
    if not CUA_EXE:
        return None
    try:
        return subprocess.run(
            [CUA_EXE] + args, capture_output=True, text=True,
            timeout=timeout, encoding="utf-8", errors="replace",
            cwd=os.path.dirname(CUA_EXE), **_no_window_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return None


def ensure_cua_daemon():
    """确认 Cua daemon 可用；没有就用插件自带 exe 拉起一个私有 daemon。"""
    global _CUA_DAEMON_READY
    if not cua_available():
        return False
    if _CUA_DAEMON_READY:
        return True
    st = _cua_run(["status", "--socket", CUA_SOCKET], timeout=10)
    if st is None or "is running" not in (st.stdout or ""):
        log("  启动 Cua daemon (私有 socket)")
        try:
            kw = _no_window_kwargs()
            kw["creationflags"] = kw.get("creationflags", 0) | \
                getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            subprocess.Popen(
                [CUA_EXE, "serve", "--socket", CUA_SOCKET, "--no-overlay"],
                cwd=os.path.dirname(CUA_EXE),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, **kw,
            )
        except OSError as exc:
            log(f"  Cua daemon 启动失败：{exc}")
            return False
        for _ in range(20):
            time.sleep(0.4)
            st = _cua_run(["status", "--socket", CUA_SOCKET], timeout=8)
            if st is not None and "is running" in (st.stdout or ""):
                break
    if st is None or "is running" not in (st.stdout or ""):
        log("  Cua daemon 未能就绪")
        return False
    _CUA_DAEMON_READY = True
    return True


def cua_available():
    return bool(CUA_EXE) and os.path.isfile(CUA_EXE)


def ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)
    return DATA_DIR


AGENT_SETUP_PROMPT = (
    "建立 IDE 命令协作协议，直到我取消。不要使用千问GO。\n"
    "每次只输出一个 JSON 对象，无 Markdown/额外文字，字段固定：thought、status、command、answer、notes。\n"
    "status 只能是 done/continue/error；command 为 "
    "{\"shell\":\"cmd|powershell\",\"script\":\"命令正文\"} 或 null；脚本内双引号必须转义。"
    "answer 仅 done 时填最终回答，其余填空；notes 填补充说明。\n"
    "continue 且 command 非 null 时 IDE 会本地执行并把结果发回；done 表示本任务结束。\n"
    "IDE 消息前缀：【IDE新任务】是新任务；【命令执行结果】是命令返回，不是新问题，"
    "必须继续原任务。结果是压缩摘要；信息不足就继续发更精确命令，不要要求粘贴完整长文本。\n"
    "环境是 Windows，IDE 已设置执行目录，任务默认针对该目录；请直接用 cmd/powershell "
    "执行 dir、Get-ChildItem、type、Get-Content 查看项目，不要反问项目名或仓库。\n"
    "先输出 continue、command=null 的 JSON 确认。"
)


def log(m):
    try:
        ensure_data_dir()
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(str(m) + "\n")
    except OSError:
        pass


def cursor():
    p = ctypes.wintypes.POINT()
    u.GetCursorPos(ctypes.byref(p))
    return (p.x, p.y)


def move(x, y):
    """系统级鼠标移动（MOUSEEVENTF_MOVE|ABSOLUTE），与真实桌面输入一致。"""
    nx = int(max(0, min(SCREEN_W - 1, x)) * 65535 / (SCREEN_W - 1))
    ny = int(max(0, min(SCREEN_H - 1, y)) * 65535 / (SCREEN_H - 1))
    u.mouse_event(0x0001 | 0x8000, nx, ny, 0, 0)  # MOVE|ABSOLUTE


def smooth_move_to(x, y, duration=0.6, jitter=2.0):
    """从当前指针位置沿缓动曲线移动到目标，带轻微弧线和抖动，避免瞬移。"""
    x0, y0 = cursor()
    dx, dy = x - x0, y - y0
    dist = math.hypot(dx, dy)
    if dist < 3:
        move(x, y)
        return
    steps = max(8, min(45, int(dist / 28)))
    nx, ny = -dy / dist, dx / dist
    curve = random.uniform(-0.05, 0.05) * dist
    step_sleep = duration / steps
    for i in range(1, steps + 1):
        p = i / steps
        e = p * p * (3 - 2 * p)  # smoothstep 缓入缓出
        arc = curve * math.sin(math.pi * p)
        jx = random.uniform(-jitter, jitter) if i < steps else 0
        jy = random.uniform(-jitter, jitter) if i < steps else 0
        move(x0 + dx * e + nx * arc + jx,
             y0 + dy * e + ny * arc + jy)
        time.sleep(step_sleep * random.uniform(0.75, 1.25))
    time.sleep(random.uniform(0.06, 0.16))


def down():
    u.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN


def up():
    u.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP


def click_at(x, y):
    """带自然接近路径的点击。"""
    smooth_move_to(x, y, duration=random.uniform(0.45, 0.85), jitter=2.2)
    move(x + random.uniform(-1.5, 1.5), y + random.uniform(-1.5, 1.5))
    time.sleep(random.uniform(0.06, 0.14))
    down()
    time.sleep(random.uniform(0.06, 0.12))
    up()
    time.sleep(random.uniform(0.12, 0.28))


VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_DELETE = 0x2E
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_UNICODE = 0x0004

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", INPUTUNION)]


u.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
u.SendInput.restype = ctypes.c_uint


def key_event(vk, up=False):
    u.keybd_event(vk, 0, KEYEVENTF_KEYUP if up else 0, 0)


def press_enter():
    key_event(VK_RETURN)
    time.sleep(random.uniform(0.05, 0.09))
    key_event(VK_RETURN, up=True)


def clear_input():
    """系统级 Ctrl+A / Delete，清空输入框残留内容。"""
    key_event(VK_CONTROL)
    key_event(0x41)  # A
    time.sleep(0.03)
    key_event(0x41, up=True)
    key_event(VK_CONTROL, up=True)
    time.sleep(0.04)
    key_event(VK_DELETE)
    time.sleep(0.03)
    key_event(VK_DELETE, up=True)
    time.sleep(0.05)


def send_unicode_char(ch):
    """通过 SendInput(KEYEVENTF_UNICODE) 直接发送字符，绕过中文输入法。"""
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki.wVk = 0
    inp.u.ki.wScan = ord(ch)
    inp.u.ki.dwFlags = KEYEVENTF_UNICODE
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
    inp.u.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def type_text(text):
    """系统级 Unicode 输入；节奏随机化，且不受 IME 干扰。"""
    for _ch in text:
        send_unicode_char(_ch)
        time.sleep(random.uniform(0.025, 0.075))
        pause = random.uniform(0.035, 0.11)
        if random.random() < 0.12:
            pause += random.uniform(0.08, 0.22)
        time.sleep(pause)


def _edge_window_rect(title_hint):
    """按标题片段找可见的 Edge 顶层窗口，返回 (left, top, right, bottom)。"""
    matches = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL,
                                     ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def cb(hwnd, _):
        if not u.IsWindowVisible(hwnd):
            return True
        n = u.GetWindowTextLengthW(hwnd)
        if not n:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value
        if "Edge" in title and (title_hint in title or "千问" in title or "通义" in title):
            rect = ctypes.wintypes.RECT()
            u.GetWindowRect(hwnd, ctypes.byref(rect))
            area = ((rect.right - rect.left) * (rect.bottom - rect.top)
                    if (rect.right > rect.left and rect.bottom > rect.top) else 0)
            matches.append((area, (rect.left, rect.top, rect.right, rect.bottom)))
        return True

    u.EnumWindows(WNDENUMPROC(cb), 0)
    if not matches:
        return None
    matches.sort(key=lambda x: x[0], reverse=True)
    return matches[0][1]


def _system_dpi_scale():
    """系统 DPI / 96，作为窗口 rect 不可用时的缩放兜底。"""
    try:
        hdc = u.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        u.ReleaseDC(0, hdc)
        if dpi and dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def page_to_screen(page, px, py):
    """DOM 页面坐标(CSS像素) -> 屏幕物理坐标。

    关键修正：不能用 SCREEN_H - innerHeight*dpr 反推顶部栏——devicePixelRatio
    在高 DPI/多显示器下常被 Chromium 报成 1，会把点击整体算偏下几百像素。
    改用真实窗口矩形自校准缩放：scale = 物理窗宽 / CSS outerWidth，网页视口
    原点 = 窗口左上 + 边框/顶部栏(CSS) * scale。已用真实点击验证。
    """
    info = page.evaluate("""() => ({sx:screenX,sy:screenY,ow:outerWidth,oh:outerHeight,
        iw:innerWidth,ih:innerHeight,dpr:devicePixelRatio})""")
    ow, oh = info['ow'] or 1, info['oh'] or 1
    iw, ih = info['iw'] or ow, info['ih'] or oh
    title = ""
    try:
        title = page.title() or ""
    except Exception:
        pass
    rect = _edge_window_rect(title.split("-")[0].strip())
    if rect and (rect[2] - rect[0]) > 0:
        left, top, right, bottom = rect
        scale = (right - left) / float(ow)
        border_x = (ow - iw) / 2.0
        chrome_h = oh - ih  # 标签栏 + 地址栏，CSS 像素
        # left/top 已是窗口左上角的绝对物理坐标，不能再叠加 screenX/screenY
        sx = left + (border_x + px) * scale
        sy = top + (chrome_h + py) * scale
    else:
        # 兜底：系统 DPI 缩放 + DOM 的 screenX/screenY（均为 CSS 像素）
        scale = _system_dpi_scale()
        sx = (info['sx'] + px) * scale
        sy = (info['sy'] + (oh - ih) + py) * scale
    return (max(0, min(SCREEN_W - 1, sx)), max(0, min(SCREEN_H - 1, sy)))


CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
u.OpenClipboard.argtypes = [ctypes.wintypes.HWND]
u.OpenClipboard.restype = ctypes.wintypes.BOOL
u.CloseClipboard.argtypes = []
u.EmptyClipboard.argtypes = []
u.GetClipboardData.argtypes = [ctypes.c_uint]
u.GetClipboardData.restype = ctypes.c_void_p
u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
u.SetClipboardData.restype = ctypes.c_void_p
ctypes.windll.kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
ctypes.windll.kernel32.GlobalAlloc.restype = ctypes.c_void_p
ctypes.windll.kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
ctypes.windll.kernel32.GlobalLock.restype = ctypes.c_void_p
ctypes.windll.kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]


def get_clipboard_text():
    if not u.OpenClipboard(0):
        return None
    try:
        h = u.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = ctypes.windll.kernel32.GlobalLock(h)
        if not p:
            return None
        text = ctypes.wstring_at(p)
        ctypes.windll.kernel32.GlobalUnlock(h)
        return text
    finally:
        u.CloseClipboard()


def set_clipboard_text(text):
    if not u.OpenClipboard(0):
        raise RuntimeError("OpenClipboard failed")
    try:
        u.EmptyClipboard()
        if text is None:
            return
        data = text.encode("utf-16-le") + b"\x00\x00"
        h = ctypes.windll.kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        p = ctypes.windll.kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        ctypes.windll.kernel32.GlobalUnlock(h)
        if not u.SetClipboardData(CF_UNICODETEXT, h):
            raise RuntimeError("SetClipboardData failed")
    finally:
        u.CloseClipboard()


class CuaBackend:
    """DOM 只读定位坐标，所有 UI 输入交给 Cua Driver 后台投递。"""

    def __init__(self, page):
        self.page = page
        self.session = f"qw-{os.getpid()}"
        self.pid = None
        self.window_id = None
        self.scale = 1.0
        self.bounds = {"x": 0, "y": 0}
        self.capture_id = None
        self.capture_size = (0, 0)
        self._viewport_frame = None
        self._viewport_ts = 0
        ensure_data_dir()
        self.snap_path = os.path.join(DATA_DIR, f"cua_snap_{os.getpid()}.png")

    def call(self, tool, args):
        if not ensure_cua_daemon():
            raise RuntimeError("Cua daemon 不可用，已回退系统输入")
        p = subprocess.run(
            [CUA_EXE, "call", tool, json.dumps(args, ensure_ascii=False),
             "--socket", CUA_SOCKET],
            capture_output=True, text=True, timeout=90,
            encoding="utf-8", errors="replace",
            cwd=os.path.dirname(CUA_EXE), **_no_window_kwargs(),
        )
        if p.returncode != 0:
            raise RuntimeError(f"Cua {tool}: {p.stdout[:300]} {p.stderr[:200]}")
        if not p.stdout or not p.stdout.strip():
            raise RuntimeError(f"Cua {tool}: empty stdout; stderr={p.stderr[:200]}")
        data = json.loads(p.stdout)
        if isinstance(data, dict) and data.get("isError"):
            msg = data.get("message") or data.get("error") or str(data)[:300]
            raise RuntimeError(f"Cua {tool}: {msg}")
        return data

    def attach(self):
        title = self.page.title()
        key = title.split("-")[0].strip() or "千问"
        win = None
        for attempt in range(6):
            for on_screen in (True, False):
                wins = self.call("list_windows", {"on_screen_only": on_screen})["windows"]
                cands = [
                    w for w in wins
                    if "Microsoft" in w.get("title", "") and "Edge" in w.get("title", "")
                    and (key in w.get("title", "") or "千问" in w.get("title", ""))
                ]
                if cands:
                    win = cands[0]
                    break
            if win:
                break
            time.sleep(1)
        if not win:
            raise RuntimeError(f"未找到 Playwright Edge 窗口: {title}")
        self.pid = win["pid"]
        self.window_id = win["window_id"]
        self.refresh()
        log(f"  Cua后端窗口 pid={self.pid} window={self.window_id} scale={self.scale:.3f}")

    def refresh(self):
        """读取窗口截图上下文；偶发缺少 capture_id 时换参数重试。"""
        variants = (
            {"include_accessibility_tree": False},
            {"include_accessibility_tree": True, "tree_format": "elements",
             "query": "千问", "max_elements": 20},
            {"include_accessibility_tree": True, "max_elements": 10},
        )
        last = None
        for i, extra in enumerate(variants):
            snap_path = self.snap_path if i == 0 else f"{self.snap_path}.{i}.png"
            args = {
                "session": self.session,
                "pid": self.pid,
                "window_id": self.window_id,
                "include_screenshot": True,
                "screenshot_out_file": snap_path,
                "max_dimension": 1440,
            }
            args.update(extra)
            st = self.call("get_window_state", args)
            if st.get("capture_id"):
                self.scale = st.get("frame_scale", 1.0)
                self.bounds = st.get("window_bounds", {"x": 0, "y": 0})
                self.capture_id = st["capture_id"]
                self.capture_size = (st.get("screenshot_width", 0),
                                     st.get("screenshot_height", 0))
                return st
            last = st
            time.sleep(0.2)
        raise RuntimeError(
            f"Cua get_window_state 连续 {len(variants)} 次缺少 capture_id: {str(last)[:300]}")

    def viewport_frame(self):
        """从 UIA 树读取网页 Document 的真实物理框，短时缓存。"""
        if self._viewport_frame and time.time() - self._viewport_ts < 2:
            return self._viewport_frame
        cands = []
        for q in ("千问", "提问", "新对话", "输入"):
            st = self.call("get_window_state", dict(
                self.target_args(),
                include_accessibility_tree=True,
                include_screenshot=False,
                tree_format="elements",
                query=q,
                max_elements=500,
            ))
            for e in st.get("elements", []):
                if e.get("role") != "Document" or not e.get("in_web_content"):
                    continue
                f = e.get("frame") or {}
                if f.get("w", 0) > 500 and f.get("h", 0) > 300:
                    cands.append(f)
            if cands:
                break
        if not cands:
            raise RuntimeError("UIA 未找到网页 Document 框")
        f = max(cands, key=lambda x: x["w"] * x["h"])
        self._viewport_frame = (float(f["x"]), float(f["y"]),
                                float(f["w"]), float(f["h"]))
        self._viewport_ts = time.time()
        return self._viewport_frame

    def to_screen(self, px, py):
        """DOM CSS 坐标 -> 物理屏幕坐标。用 Cua 物理窗口边界自校准缩放，
        不再依赖 devicePixelRatio（高 DPI 常被报成 1，会把点击算偏下）。"""
        info = self.page.evaluate(
            "() => ({ow:outerWidth, oh:outerHeight, iw:innerWidth, ih:innerHeight})")
        ow = info.get("ow") or 1
        ih = info.get("ih") or info.get("oh") or 1
        win_w = self.bounds.get("width", 0) or self.bounds.get("w", 0)
        win_h = self.bounds.get("height", 0) or self.bounds.get("h", 0)
        scale = (win_w / float(ow)) if win_w > 0 else _system_dpi_scale()
        border_x = (ow - (info.get("iw") or ow)) / 2.0
        chrome_h = (info.get("oh") or ow) - ih
        # bounds x/y 已是窗口左上角绝对物理坐标，不再叠加 screenX/screenY
        return (self.bounds.get("x", 0) + (border_x + px) * scale,
                self.bounds.get("y", 0) + (chrome_h + py) * scale)

    def to_cua(self, px, py):
        sx, sy = self.to_screen(px, py)
        x = int((sx - self.bounds["x"]) * self.scale)
        y = int((sy - self.bounds["y"]) * self.scale)
        if self.capture_size[0] > 0:
            x = max(0, min(x, self.capture_size[0] - 1))
        if self.capture_size[1] > 0:
            y = max(0, min(y, self.capture_size[1] - 1))
        return (x, y)

    def target_args(self, x=None, y=None):
        args = {
            "session": self.session,
            "pid": self.pid,
            "window_id": self.window_id,
        }
        if x is not None:
            args["x"] = x
            args["y"] = y
        return args

    @staticmethod
    def _hwnd_int(value):
        if value is None:
            return None
        try:
            return int(value, 0) if isinstance(value, str) else int(value)
        except (TypeError, ValueError):
            return None

    def bring_to_front(self):
        """把目标 Edge 恢复到顶层并确认前台 HWND。"""
        target = self._hwnd_int(self.window_id)
        last = None
        for attempt in range(3):
            st = self.call("bring_to_front", dict(self.target_args()))
            now = self._hwnd_int(st.get("now_fg_hwnd"))
            if now is None or target is None or now == target:
                return st
            last = st
            time.sleep(0.2)
        raise RuntimeError(
            f"Cua bring_to_front 未把窗口置顶: target={self.window_id} last={str(last)[:200]}")

    def foreground_key(self, key, modifiers=None):
        """前台按键前先恢复浏览器顶层；前台锁导致失败时重试一次。"""
        args = dict(self.target_args(), key=key, delivery_mode="foreground")
        if modifiers:
            args["modifiers"] = list(modifiers)
        for attempt in range(2):
            self.bring_to_front()
            try:
                return self.call("press_key", args)
            except RuntimeError as e:
                if attempt == 0 and "foreground_unavailable" in str(e):
                    time.sleep(0.3)
                    continue
                raise
        return None

    def click_page(self, px, py):
        self.refresh()
        sx, sy = self.to_screen(px, py)
        x, y = self.to_cua(px, py)
        log(f"  Cua点击 page=({px:.0f},{py:.0f}) screen=({sx:.0f},{sy:.0f}) "
            f"cua=({x},{y}) scale={self.scale:.3f} bounds={self.bounds} "
            f"capture_size={self.capture_size}")
        args = self.target_args(x, y)
        args["capture_id"] = self.capture_id
        self.call("click", dict(args, delivery_mode="background"))

    def clear_input(self):
        # 不带 x/y，避免坐标分支丢修饰键；输入框焦点由前一次点击建立
        self.foreground_key("a", modifiers=["ctrl"])
        self.foreground_key("delete")

    def paste(self, px, py, text):
        old = get_clipboard_text()
        try:
            set_clipboard_text(text)
            # 不传 x/y：修饰键必须走普通按键分支，坐标分支会丢 Ctrl
            self.foreground_key("v", modifiers=["ctrl"])
            # 浏览器读取剪贴板可能晚于按键返回；先让粘贴落地，再恢复原剪贴板。
            time.sleep(0.5)
        finally:
            set_clipboard_text(old)

    def press_enter(self, px, py):
        args = dict(self.target_args(), key="return")
        try:
            self.call("press_key", dict(args, delivery_mode="background"))
            return
        except RuntimeError:
            pass
        self.foreground_key("return")

    def drag_page(self, x1, y1, x2, y2, duration_ms, steps):
        self.refresh()
        self.bring_to_front()
        a = self.to_cua(x1, y1)
        b = self.to_cua(x2, y2)
        args = dict(
            self.target_args(),
            capture_id=self.capture_id,
            from_x=a[0], from_y=a[1], to_x=b[0], to_y=b[1],
            duration_ms=int(duration_ms), steps=int(steps),
        )
        # Windows 后台 drag 走 synthetic-pen，浏览器会把事件合并到一帧；
        # foreground 走 SendInput，按 duration_ms 逐帧投递，且真实指针不移动。
        return self.call("drag", dict(args, delivery_mode="foreground"))


def load_tracks():
    with open(TRACKS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("tracks", [])


def _replay_points(base_x, base_y, pts, scale_x=1.0, scale_y=1.0,
                   t_offset=0, time_scale=1.0):
    """按时间曲线重放一组点。pts 的 t/x/y 相对按下点与按下时刻。返回末点绝对时间。"""
    prev_t = t_offset
    for p in pts:
        dt = (p['t'] - prev_t) / 1000.0 * time_scale
        prev_t = p['t']
        if dt > 0:
            time.sleep(min(dt, 0.2))
        move(base_x + p['x'] * scale_x, base_y + p['y'] * scale_y)
    return prev_t


def replay_slide(page, track, frame, backend=None):
    """按真人完整轨迹重放：接近段 -> 按下 -> 拖动段 -> 松手 -> 惯性段。"""
    hb = frame.locator('span.btn_slide').bounding_box(timeout=5000)
    tb = frame.locator('div.nc_scale').bounding_box(timeout=5000)
    if not hb or not tb:
        log("  滑块/轨道坐标读取失败")
        return False
    sx = hb['x'] + hb['width'] / 2
    sy = hb['y'] + hb['height'] / 2
    if backend:
        # user32 是真实系统鼠标事件，必须先把浏览器恢复到顶层。
        backend.bring_to_front()
        # DOM 给出实时 CSS 坐标；窗口边界+DPI 现场标定到物理屏幕。
        psx, psy = backend.to_screen(sx, sy)
        dpr = page.evaluate("() => window.devicePixelRatio || 1")
    else:
        psx, psy = page_to_screen(page, sx, sy)
        dpr = page.evaluate("() => window.devicePixelRatio || 1")

    approach = track.get('approach', [])
    drag = track.get('drag', [])
    release = track.get('release', [])
    if not drag:
        # 兼容旧格式：单 points 段
        pts = track.get('points', [])
        if not pts:
            return False
        drag = pts
        approach = []
        release = []

    rec_max = max(1, abs(drag[-1]['x']))
    real_max = tb['width'] - hb['width']
    scale = real_max / rec_max
    drag_span = max(1.0, drag[-1]['t'] - drag[0]['t'])
    time_scale = min(4.0, max(1.0, 600.0 / drag_span))
    drag_end_scaled = drag[-1]['x'] * scale
    if release and abs(release[0]['x'] - drag_end_scaled) > 40:
        log(f"  忽略惯性段：首点{release[0]['x']:.0f} 与缩放后拖动终点"
            f"{drag_end_scaled:.0f} 不连续")
        release = []
    log(f"  原点屏幕=({psx:.0f},{psy:.0f}) dpr={dpr} 拖动缩放={scale:.2f} "
        f"时间拉伸={time_scale:.2f} 段帧数="
        f"接近{len(approach)}/拖动{len(drag)}/惯性{len(release)}")

    # ① 接近段：先平滑移到轨迹起点，再按真人轨迹接近滑块
    if approach:
        first = approach[0]
        ax = psx + first['x'] * dpr
        ay = psy + first['y'] * dpr
        smooth_move_to(ax, ay, duration=random.uniform(0.45, 0.8), jitter=2.5)
        _replay_points(psx, psy, approach, scale_x=dpr, scale_y=dpr)

    # 按下（系统级真实事件）：最后一段也平滑靠近，不瞬移到圆心
    press_x = psx + random.uniform(-2.0, 2.0)
    press_y = psy + random.uniform(-1.5, 1.5)
    smooth_move_to(press_x, press_y, duration=random.uniform(0.12, 0.26), jitter=0.6)
    time.sleep(random.uniform(0.08, 0.18))
    down()
    time.sleep(random.uniform(0.06, 0.12))
    try:
        left_before = frame.locator('span.btn_slide').evaluate(
            "e => e.style.left || getComputedStyle(e).left")
    except Exception:
        left_before = '?'

    # ② 拖动段：x 缩放到实际轨道长度，y 保留真人抖动，时间拉伸到自然速度
    _replay_points(psx, psy, drag, scale_x=scale * dpr,
                   scale_y=dpr, time_scale=time_scale)

    # 松手
    time.sleep(0.04)
    try:
        left_after = frame.locator('span.btn_slide').evaluate(
            "e => e.style.left || getComputedStyle(e).left")
        log(f"  滑块left: {left_before} -> {left_after}")
    except Exception:
        pass
    up()

    # ③ 惯性段：松手后鼠标继续自然移动（仅做 CSS->物理像素换算）
    if release:
        _replay_points(psx, psy, release, scale_x=dpr, scale_y=dpr,
                       t_offset=drag[-1]['t'])

    # 验证结果可能延迟数秒；等弹窗隐藏或移除再判定，避免误判失败
    for _ in range(20):
        dlg = page.locator('.baxia-dialog')
        if dlg.count() == 0:
            return True
        try:
            if not dlg.first.is_visible():
                return True
        except Exception:
            return True
        time.sleep(0.5)
    return False


def replay_slide_cua(page, track, frame, backend):
    """用 Cua Driver 后台 drag 完成滑块；轨迹帧数/时长取自真人样本。"""
    try:
        hb = frame.locator('span.btn_slide').bounding_box(timeout=5000)
        tb = frame.locator('div.nc_scale').bounding_box(timeout=5000)
    except Exception:
        hb = tb = None
    if not hb or not tb:
        log("  滑块/轨道坐标读取失败")
        return False
    sx = hb['x'] + hb['width'] / 2
    sy = hb['y'] + hb['height'] / 2
    ex = sx + (tb['width'] - hb['width'])
    drag = track.get('drag', []) or track.get('points', [])
    span = max(1.0, drag[-1]['t'] - drag[0]['t']) if drag else 200.0
    duration = min(1200, max(500, span * 2.5))
    steps = min(200, max(20, len(drag) * 2))
    log(f"  Cua拖动 页面起点=({sx:.0f},{sy:.0f}) 终点=({ex:.0f},{sy:.0f}) "
        f"时长={duration:.0f}ms 步数={steps}")
    backend.drag_page(sx, sy, ex, sy, duration, steps)
    try:
        left = frame.locator('span.btn_slide').evaluate(
            "e => e.style.left || getComputedStyle(e).left")
        log(f"  滑块left={left}")
    except Exception:
        pass
    for _ in range(20):
        dlg = page.locator('.baxia-dialog')
        if dlg.count() == 0:
            return True
        try:
            if not dlg.first.is_visible():
                return True
        except Exception:
            return True
        time.sleep(0.5)
    return False


def try_pass_captcha(page, tracks, max_attempts=3, backend=None, event_callback=None):
    """检测并尝试用真人轨迹通过验证码。

    验证码阶段短暂切回 user32 人工曲线拖动，以保证 baxia 通过率；
    backend 用于把浏览器置顶并提供 DOM 到物理屏幕的动态坐标标定。
    """
    if not captcha_visible(page):
        return True
    log("  检测到验证码")
    frame = page.frame_locator('#baxia-dialog-content')

    def wait_slider():
        for _ in range(20):
            try:
                hb = frame.locator('span.btn_slide').bounding_box(timeout=1000)
                if hb and hb.get('width', 0) > 5:
                    return True
            except Exception:
                pass
            time.sleep(0.5)
        return False

    for i in range(max_attempts):
        if not wait_slider():
            log("  滑块未渲染，跳过本次尝试")
            continue
        tr = random.choice(tracks)
        log(f"  第{i+1}次滑动，轨迹#{tr.get('id','?')} 时长{tr.get('duration')}ms")
        warning = "【提示】0.5秒后验证码将短暂接管鼠标，请立即松开鼠标"
        log(f"  {warning}")
        print(warning, flush=True)
        emit_event(event_callback, "warning", message=warning)
        time.sleep(0.5)
        try:
            ok = replay_slide(page, tr, frame, backend)
        except Exception as e:
            log(f"  滑动异常 {str(e)[:120]}")
            ok = False
        if ok:
            log("  ✓ 验证通过")
            return True
        log("  ✗ 未通过")
        try:
            txt = page.locator('body').inner_text(timeout=1000).strip().replace('\n', ' | ')
            log(f"  页面文本={txt[:240]}")
        except Exception:
            pass
        # 失败后等弹窗重载滑块
        time.sleep(2)
    return False


def input_box(page):
    """DOM 只读：定位输入框并返回 (selector, box)。"""
    selectors = [
        '[contenteditable="true"]',
        'div[contenteditable="true"]',
        'textarea',
        'input[type="text"]',
    ]
    for sel in selectors:
        try:
            box = page.locator(sel).first.bounding_box(timeout=2000)
            if box and box.get('width', 0) > 10 and box.get('height', 0) > 10:
                return sel, box
        except Exception:
            pass
    return None, None


def dismiss_overlays(page):
    """DOM 只读定位可点击的关闭按钮，用系统鼠标关闭弹窗/浮层。"""
    for _ in range(3):
        pt = page.evaluate("""() => {
          const sels='button[aria-label="关闭"],button[aria-label="Close"],button[title="关闭"]';
          for (const e of document.querySelectorAll(sels)) {
            const r=e.getBoundingClientRect();
            const s=getComputedStyle(e);
            if (r.width<10 || r.height<10 || s.pointerEvents==='none' ||
                s.visibility==='hidden' || s.display==='none') continue;
            return {x:r.x+r.width/2, y:r.y+r.height/2};
          }
          return null;
        }""")
        if not pt:
            break
        sx, sy = page_to_screen(page, pt['x'], pt['y'])
        click_at(sx, sy)
        log(f"  关闭浮层 页面坐标=({pt['x']:.0f},{pt['y']:.0f})")
        page.wait_for_timeout(600)


def _input_focused(page, sel):
    try:
        return page.locator(sel).first.evaluate(
            "e => document.activeElement === e || (e.contains && e.contains(document.activeElement))")
    except Exception:
        return False


def _focus_input(page):
    """用系统鼠标点击输入框；DOM 只读校验焦点，失败则换点重试。"""
    for attempt in range(4):
        sel, box = input_box(page)
        if not box:
            return None, None, None
        if attempt == 0:
            ix = box['x'] + min(box['width'] / 2, 120) + random.uniform(-25, 25)
            iy = box['y'] + box['height'] / 2 + random.uniform(-4, 4)
        else:
            ix = box['x'] + box['width'] * random.uniform(0.25, 0.75)
            iy = box['y'] + box['height'] * random.uniform(0.3, 0.7)
        sx, sy = page_to_screen(page, ix, iy)
        click_at(sx, sy)
        if _input_focused(page, sel):
            return sel, box, (sx, sy)
        log(f"  输入框未获得焦点，重试 {attempt + 1}/4")
    return None, None, None


def send_question(page, q):
    """系统输入：鼠标点击输入框，校验焦点，系统键盘打字并回车。"""
    page.bring_to_front()
    time.sleep(0.25)
    sel, box, point = _focus_input(page)
    if not box:
        log("  未找到输入框坐标或无法获得焦点")
        return False
    sx, sy = point
    for attempt in range(2):
        clear_input()
        type_text(q)
        try:
            typed = page.locator(sel).first.evaluate("e => e.textContent || ''")
        except Exception:
            typed = ''
        if typed.strip() == q:
            break
        log(f"  键入校验失败，重试 {typed[:60]!r}")
        sel2, box2 = input_box(page)
        if not box2:
            return False
        ix = box2['x'] + box['width'] / 2
        iy = box2['y'] + box2['height'] / 2
        sx, sy = page_to_screen(page, ix, iy)
        click_at(sx, sy)
    else:
        log("  键入校验失败，放弃本条")
        return False
    log(f"  输入框={sel} 页面框=({box['x']:.0f},{box['y']:.0f},"
        f"{box['width']:.0f}x{box['height']:.0f}) 点击=({sx:.0f},{sy:.0f}) 内容={q!r}")
    time.sleep(random.uniform(0.15, 0.35))
    press_enter()
    return True


def send_button_box(page):
    """DOM 只读：定位发送按钮。"""
    for sel in ('button[aria-label="发送消息"]',
                'button[aria-label="发送"]',
                'button[data-testid="send-button"]'):
        try:
            box = page.locator(sel).first.bounding_box(timeout=1500)
            if box and box.get('width', 0) > 5 and box.get('height', 0) > 5:
                return box
        except Exception:
            pass
    return None


def _normalize_input_text(text):
    """忽略 contenteditable 的换行/空白/BOM 差异后再校验粘贴结果。"""
    return re.sub(r"\s+", "", str(text or "").replace("\ufeff", ""))


def send_question_cua(page, q, backend):
    """Cua后端：DOM只读坐标 + 后台点击 + 剪贴板粘贴 + 回车。"""
    typed = ''
    sel = None
    for attempt in range(5):
        sel, box = input_box(page)
        if not box:
            log("  未找到输入框坐标")
            return False
        ix = box['x'] + min(box['width'] / 2, 120) + random.uniform(-20, 20)
        iy = box['y'] + box['height'] / 2 + random.uniform(-3, 3)
        backend.click_page(ix, iy)
        if not _input_focused(page, sel):
            log(f"  Cua点击后输入框未获得焦点，重试 {attempt + 1}/5")
        backend.clear_input()
        backend.paste(ix, iy, q)
        try:
            typed = page.locator(sel).first.evaluate("e => e.textContent || ''")
        except Exception:
            typed = ''
        if _normalize_input_text(typed) == _normalize_input_text(q):
            break
        log(f"  Cua粘贴校验失败，重试 {attempt + 1}/5 "
            f"期望{len(q)}字/实际{len(typed)}字 {typed[:80]!r}")
        page.wait_for_timeout(300)
    else:
        return False
    log(f"  Cua输入框={sel} 内容={q!r}")
    time.sleep(random.uniform(0.12, 0.28))
    send_box = send_button_box(page)
    if send_box:
        backend.click_page(
            send_box['x'] + send_box['width'] / 2,
            send_box['y'] + send_box['height'] / 2,
        )
    else:
        log("  未找到发送按钮，回退回车发送")
        backend.press_enter(ix, iy)
    return True


def captcha_visible(page):
    """只把可见的 baxia 弹窗当成真实验证码；隐藏残留节点不是新验证码。"""
    dialogs = page.locator('.baxia-dialog')
    for i in range(dialogs.count()):
        try:
            if dialogs.nth(i).is_visible():
                return True
        except Exception:
            continue
    return False


def wait_for_captcha(page, seconds=6):
    """等待可见验证码出现，期间只做 DOM 只读检测。"""
    for _ in range(seconds * 2):
        if captcha_visible(page):
            return True
        page.wait_for_timeout(500)
    return captcha_visible(page)


def open_context(pw):
    """持久化 Edge 上下文；登录态保存在 qw_edge_profile 目录。"""
    ctx = pw.chromium.launch_persistent_context(
        PROFILE_DIR,
        headless=False,
        channel="msedge",
        args=["--start-maximized"],
        no_viewport=True,
    )
    ctx.add_init_script("""
      Object.defineProperty(navigator,'webdriver',{get:()=>undefined});
      window.chrome={runtime:{}};
    """)
    return ctx


def live_page(ctx):
    """持久化上下文恢复的标签页可能已关闭，取一个未关闭的页面。"""
    for p in ctx.pages:
        try:
            if not p.is_closed():
                return p
        except Exception:
            pass
    return ctx.new_page()


def is_logged_in(page):
    """DOM 只读：页面没有精确的“登录”入口即视为已登录。"""
    try:
        return page.get_by_text("登录", exact=True).count() == 0
    except Exception:
        return False


def login_mode(pw, event_callback=None, timeout=300):
    """打开千问页面等待手动登录，登录态保存在持久化目录。返回是否已登录。"""
    ctx = open_context(pw)
    try:
        page = live_page(ctx)
        page.goto("https://www.qianwen.com/", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)
        dismiss_overlays(page)
        emit_event(event_callback, "status",
                   message="请在打开的 Edge 窗口登录千问，登录成功后自动继续")
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if page.is_closed():
                    return False
                if is_logged_in(page):
                    emit_event(event_callback, "status", message="已检测到千问登录状态")
                    log("登录模式完成 已登录=True")
                    return True
            except Exception:
                return False
            page.wait_for_timeout(2000)
        emit_event(event_callback, "warning", message="等待登录超时，请重试")
        log("登录模式完成 已登录=False（超时）")
        return False
    except Exception as e:
        log(f"登录模式异常 {str(e)[:120]}")
        emit_event(event_callback, "error", message=f"登录失败：{str(e)[:160]}")
        return False
    finally:
        try:
            ctx.close()
        except Exception:
            pass


def new_conversation(page, backend):
    """DOM 只读定位“新对话”，优先用 Cua 后台点击，缺失时用系统点击。"""
    try:
        box = page.get_by_text("新对话", exact=True).first.bounding_box(timeout=4000)
        if not box or box.get('width', 0) < 5:
            return False
        cx = box['x'] + box['width'] / 2
        cy = box['y'] + box['height'] / 2
        if backend is not None:
            backend.click_page(cx, cy)
        else:
            page.bring_to_front()
            sx, sy = page_to_screen(page, cx, cy)
            click_at(sx, sy)
        page.wait_for_timeout(3000)
        log("  已新建对话")
        return True
    except Exception as e:
        log(f"  新建对话失败 {str(e)[:600]}")
        return False


def _decode_loose_string(value):
    """解析协议字段值；字段里含未转义引号时退化为普通反转义。"""
    try:
        return json.loads('"' + value.replace("\r", "\\r").replace("\n", "\\n") + '"')
    except Exception:
        return (value.replace('\\"', '"').replace("\\n", "\n")
                .replace("\\t", "\t").replace("\\\\", "\\"))


def _loose_string_before(text, key, next_key):
    pattern = (r'"' + re.escape(key) + r'"\s*:\s*"(.*?)"\s*,\s*"'
               + re.escape(next_key) + r'"')
    m = re.search(pattern, text, re.S)
    return _decode_loose_string(m.group(1)) if m else ""


def parse_loose_protocol(block):
    """兜底解析千问偶发的未转义引号 JSON，只提取协议字段。"""
    status_m = re.search(r'"status"\s*:\s*"(done|continue|error)"', block)
    if not status_m:
        return None
    obj = {
        "thought": _loose_string_before(block, "thought", "status"),
        "status": status_m.group(1),
        "command": None,
        "answer": _loose_string_before(block, "answer", "notes"),
        "notes": "",
    }
    notes_m = re.search(r'"notes"\s*:\s*"(.*)"\s*}\s*$', block, re.S)
    if notes_m:
        obj["notes"] = _decode_loose_string(notes_m.group(1))
    cmd_m = re.search(r'"command"\s*:\s*(\{.*?\})', block, re.S)
    if cmd_m:
        cmd_block = cmd_m.group(1)
        shell_m = re.search(r'"shell"\s*:\s*"([^"]*)"', cmd_block)
        script_m = re.search(r'"script"\s*:\s*"(.*)"\s*[,}]\s*$', cmd_block, re.S)
        if shell_m and script_m:
            obj["command"] = {
                "shell": shell_m.group(1),
                "script": _decode_loose_string(script_m.group(1)),
            }
    return obj


def extract_protocol_json(text):
    """从页面文本中解析最后一个符合命令协作协议的 JSON 对象。"""
    # IDE 自己发出的消息以固定前缀开头，不能当成千问的回答
    text = re.sub(r"【(?:IDE新任务|命令执行结果)】[^\r\n]*", "", text)
    candidates = list(re.findall(r"```(?:json)?\s*(.*?)\s*```", text, re.S))
    # 扫描花括号，支持 command 这种嵌套对象
    for start, ch in enumerate(text):
        if ch != "{":
            continue
        depth = 0
        in_str = False
        esc = False
        for end in range(start, len(text)):
            c = text[end]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        candidates.append(text[start:end + 1])
                        break
    for block in reversed(candidates):
        try:
            obj = json.loads(block)
        except Exception:
            obj = parse_loose_protocol(block)
        if not obj:
            continue
        if not isinstance(obj, dict):
            continue
        status = str(obj.get("status", ""))
        if status not in ("done", "continue", "error"):
            continue
        if (obj.get("thought") == "需要查看项目文件"
                and isinstance(obj.get("command"), dict)
                and obj["command"].get("script") == "dir"):
            continue  # 前置提示语里的示例，不是真实回答
        cmd = obj.get("command")
        if isinstance(cmd, dict) and cmd.get("shell") in ("cmd", "powershell", "pwsh"):
            command = {"shell": cmd["shell"], "script": str(cmd.get("script", ""))}
        else:
            command = None
        return {
            "thought": str(obj.get("thought", "")),
            "status": status,
            "command": command,
            "answer": str(obj.get("answer", "")),
            "notes": str(obj.get("notes", "")),
        }
    return None


def _agent_captcha_check(page, tracks, backend, event_callback=None):
    if not wait_for_captcha(page, seconds=4):
        return True
    log("  Agent流程触发验证码")
    return try_pass_captcha(page, tracks, max_attempts=5, backend=backend,
                            event_callback=event_callback)


def execute_command(command, cwd=None):
    """在指定目录内执行千问请求的 CMD/PowerShell 命令。"""
    cwd = cwd or BASE_DIR
    shell = str(command.get("shell", "cmd")).lower()
    script = str(command.get("script", ""))
    script_path = None
    if shell == "cmd":
        # 写成 .cmd 文件执行，避免 list2cmdline 把内部双引号变成 cmd 不认的 \"。
        fd, script_path = tempfile.mkstemp(prefix="qwen_cmd_", suffix=".cmd")
        with os.fdopen(fd, "w", encoding="mbcs", errors="replace") as f:
            f.write("@echo off\r\n" + script + "\r\n")
        args = ["cmd", "/d", "/c", script_path]
    elif shell in ("powershell", "pwsh"):
        fd, script_path = tempfile.mkstemp(prefix="qwen_ps_", suffix=".ps1")
        with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
            f.write(script)
        args = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path]
    else:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": f"不支持的 shell: {shell}",
        }
    try:
        p = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True,
            timeout=180, encoding="utf-8", errors="replace",
            **_no_window_kwargs(),
        )
        return {
            "exit_code": p.returncode,
            "stdout": p.stdout[-12000:],
            "stderr": p.stderr[-4000:],
        }
    except subprocess.TimeoutExpired:
        return {"exit_code": -2, "stdout": "", "stderr": "命令执行超时（180秒）"}
    except Exception as e:
        return {"exit_code": -3, "stdout": "", "stderr": str(e)[:2000]}
    finally:
        if script_path:
            try:
                os.remove(script_path)
            except OSError:
                pass


def emit_event(callback, kind, **data):
    if not callback:
        return
    try:
        callback({"type": kind, **data})
    except Exception:
        pass


def _clip_for_prompt(text, limit):
    """限制发回千问的命令输出长度，避免输入框拒绝超长粘贴。"""
    s = str(text or "")
    if len(s) <= limit:
        return s
    head = int(limit * 0.6)
    tail = limit - head
    marker = f"\n...[已省略 {len(s) - limit} 字符]...\n"
    return s[:head] + marker + s[-tail:]


def command_result_message(command, result, stdout_limit=600, stderr_limit=200):
    stdout = str(result.get("stdout", "") or "")
    stderr = str(result.get("stderr", "") or "")
    compact_result = {
        "exit_code": result.get("exit_code"),
        "stdout": _clip_for_prompt(stdout, stdout_limit),
        "stdout_truncated": len(stdout) > stdout_limit,
        "stderr": _clip_for_prompt(stderr, stderr_limit),
        "stderr_truncated": len(stderr) > stderr_limit,
        "hint": "结果已压缩；如需更多内容请继续发更精确的命令",
    }
    payload = json.dumps(
        {"command": command, "result": compact_result}, ensure_ascii=False)
    return (
        "【命令执行结果】"
        + json.dumps({
            "thought": "这是 IDE 返回的命令执行结果，不是用户新问题；请继续原任务",
            "status": "continue",
            "command": None,
            "answer": "",
            "notes": payload,
        }, ensure_ascii=False)
    )


def wait_for_protocol_json(page, previous=None, timeout=90):
    """等待一个新的协议 JSON，避免把旧回答当成当前回合结果。"""
    for _ in range(timeout):
        try:
            body = page.locator('body').inner_text(timeout=2000)
            obj = extract_protocol_json(body)
        except Exception:
            obj = None
        if obj and obj != previous:
            return obj
        page.wait_for_timeout(1000)
    return None


def run_agent_task(task, cwd=None, event_callback=None):
    """一个任务对应一个新对话，返回解析后的 JSON 结果。"""
    cwd = cwd or BASE_DIR
    tracks = load_tracks() if os.path.exists(TRACKS_FILE) else []
    log(f"=== AGENT TASK START === {task[:80]!r}")
    emit_event(event_callback, "status", message="启动千问 Agent", cwd=cwd)

    def fail(message):
        r = {"status": "error", "answer": "", "notes": message}
        emit_event(event_callback, "error", message=message)
        return r

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return fail("未安装 Playwright：请先执行 pip install playwright")

    with sync_playwright() as pw:
        ctx = open_context(pw)
        page = live_page(ctx)
        page.goto("https://www.qianwen.com/", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(8000)
        dismiss_overlays(page)
        if not is_logged_in(page):
            # 允许未登录使用，但提示风控风险
            msg = "未登录千问：可能触发风控导致拒答或不稳定，登录后更稳定"
            log("  " + msg)
            emit_event(event_callback, "warning", message=msg)

        # Cua 可用时走后台投递；不可用时退回系统输入（同样是真实鼠标事件）
        backend = None
        try:
            backend = CuaBackend(page)
            backend.attach()
        except Exception as e:
            log(f"  Cua后端不可用，改用系统输入：{str(e)[:160]}")
            emit_event(event_callback, "warning",
                       message="Cua Driver 不可用，已切换为系统输入模式")

        def send(q):
            if backend is not None:
                return send_question_cua(page, q, backend)
            return send_question(page, q)

        if not new_conversation(page, backend):
            ctx.close()
            return fail("无法新建对话（若页面要求登录，请先点「登录千问」）")
        emit_event(event_callback, "status", message="已新建对话")

        setup_prompt = AGENT_SETUP_PROMPT + f"\nIDE 当前执行目录：{cwd}。"
        if not send(setup_prompt):
            ctx.close()
            return fail("格式约定发送失败（若页面要求登录，请先点「登录千问」）")
        page.wait_for_timeout(4000)
        if not _agent_captcha_check(page, tracks, backend, event_callback):
            ctx.close()
            return fail("格式约定阶段验证码失败")
        emit_event(event_callback, "status", message="协议约定已发送")

        ack = None
        try:
            ack = extract_protocol_json(page.locator('body').inner_text(timeout=2000))
        except Exception:
            pass

        task_msg = "【IDE新任务】" + task
        if not send(task_msg):
            ctx.close()
            return fail("任务发送失败（若页面要求登录，请先点「登录千问」）")
        page.wait_for_timeout(4000)
        if not _agent_captcha_check(page, tracks, backend, event_callback):
            ctx.close()
            return fail("任务阶段验证码失败")
        emit_event(event_callback, "status", message="任务已发送")

        previous = ack
        result = {"status": "error", "answer": "", "notes": "未解析到约定JSON输出"}
        for step in range(12):
            parsed = wait_for_protocol_json(page, previous, timeout=180)
            if not parsed:
                result = {"status": "error", "answer": "",
                          "notes": f"第{step + 1}轮未收到新的协议JSON"}
                break
            previous = parsed
            log(f"  Agent轮次{step + 1} status={parsed['status']} "
                f"command={bool(parsed['command'])} thought={parsed['thought'][:60]!r}")
            if parsed["thought"]:
                emit_event(event_callback, "thought", text=parsed["thought"])

            if parsed["status"] in ("done", "error"):
                result = parsed
                emit_event(event_callback, "done" if parsed["status"] == "done" else "error",
                           result=parsed)
                break

            cmd = parsed["command"]
            if not cmd:
                nudge = (
                    "【命令执行结果】"
                    + json.dumps({
                        "thought": "IDE未收到命令；请按协议继续给出 command 或 done",
                        "status": "continue", "command": None,
                        "answer": "", "notes": "",
                    }, ensure_ascii=False)
                )
                if not send(nudge):
                    result = {"status": "error", "answer": "", "notes": "协议催促发送失败"}
                    break
                continue

            emit_event(event_callback, "command", shell=cmd["shell"],
                       script=cmd["script"], cwd=cwd)
            res = execute_command(cmd, cwd=cwd)
            emit_event(event_callback, "result", command=cmd, result=res)
            log(f"  执行命令 {cmd['shell']}: {cmd['script'][:80]!r} "
                f"exit={res['exit_code']}")
            if not _agent_captcha_check(page, tracks, backend, event_callback):
                result = {"status": "error", "answer": "", "notes": "命令结果回传前验证码失败"}
                break
            result_msg = command_result_message(cmd, res)
            if not send(result_msg):
                log("  命令结果粘贴失败，改用极简摘要重试")
                result_msg = command_result_message(
                    cmd, res, stdout_limit=200, stderr_limit=80)
                if not send(result_msg):
                    result = {"status": "error", "answer": "", "notes": "命令结果回传失败"}
                    break
            page.wait_for_timeout(2000)
            if not _agent_captcha_check(page, tracks, backend, event_callback):
                result = {"status": "error", "answer": "", "notes": "命令结果阶段验证码失败"}
                break

        try:
            ensure_data_dir()
            page.screenshot(path=os.path.join(DATA_DIR, "agent_result.png"))
        except Exception:
            pass
        ctx.close()
    log(f"=== AGENT TASK END status={result.get('status')} ===")
    if result.get("status") == "error":
        emit_event(event_callback, "error", result=result)
    return result


def probe_environment():
    """插件环境探测：返回 Playwright / Edge / Cua / 登录态的可用情况。"""
    import importlib.util
    import glob

    def has_module(name):
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            return False

    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    edge = next((p for p in edge_paths if os.path.isfile(p)), "")
    profile_done = bool(glob.glob(os.path.join(PROFILE_DIR, "Default", "*")))
    return {
        "playwright": has_module("playwright"),
        "playwright_browsers": False,  # 使用系统 Edge（channel=msedge），无需下载浏览器
        "edge": edge,
        "cua": CUA_EXE if cua_available() else "",
        "profile": PROFILE_DIR,
        "logged_in_before": profile_done,
        "tracks": os.path.isfile(TRACKS_FILE),
    }
