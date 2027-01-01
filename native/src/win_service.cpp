// win/backend_service.py、net/ball_bridge.py 的 C++ 实现。
//
// 进程保活：对应 Python 的 subprocess.Popen + poll()，这里持有 CreateProcessW 返回的进程句柄，
// 用 GetExitCodeProcess 判断存活，重启间隔 5 秒（OVERLAY_RESTART_GAP / BALL_RESTART_GAP）。
// 子进程只按「打包模式」拉起：安装目录（data_root）下的 ClassSchedule_Overlay.exe /
// ClassSchedule_Ball.exe / ClassSchedule_Homework.exe，不再有 pythonw 开发分支。
// 终止子进程用 TerminateProcess（Python 用 taskkill /F /T；这三个子进程都不再派生子进程）。
//
// 零 IPC 协作文件：.backend.pid、homework_shown.json、.open_score.request、.show_ball.request、
// .ball.pid 都在 data_root() 下，路径与内容格式与 Python 完全一致。
// 所有动作仅在 Windows 实现，其他平台统一抛 ApiError("unsupported", ...)。
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "tt/api.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace tt {
namespace {

const char kOverlayExe[] = "ClassSchedule_Overlay.exe";
const char kBallExe[] = "ClassSchedule_Ball.exe";
const char kHomeworkExe[] = "ClassSchedule_Homework.exe";

constexpr double kRestartGap = 5.0;   // 重启最短间隔，避免反复闪窗
constexpr long long kUpdateLoopSeconds = 6 * 3600;

std::mutex g_file_mutex;   // 各类状态文件
std::mutex g_child_mutex;  // 子进程槽位

std::string trim(const std::string& text) {
    const char* kSpace = " \t\n\r\f\v";
    const std::size_t begin = text.find_first_not_of(kSpace);
    if (begin == std::string::npos) return std::string();
    const std::size_t end = text.find_last_not_of(kSpace);
    return text.substr(begin, end - begin + 1);
}

double now_seconds() {
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch();
    return std::chrono::duration<double>(stamp).count();
}

std::string app_dir() { return data_root(); }

std::string pid_file() { return fs::data_file(".backend.pid"); }
std::string backend_log_file() { return fs::data_file("backend.log"); }
std::string homework_shown_file() { return fs::data_file("homework_shown.json"); }
std::string open_score_request_file() { return fs::data_file(".open_score.request"); }
std::string show_ball_request_file() { return fs::data_file(".show_ball.request"); }
std::string ball_pid_file() { return fs::data_file(".ball.pid"); }

// Python 的 log()：带时间戳写 backend.log（同时进 native 日志）
void service_log(const std::string& message) {
    const std::time_t now = std::time(nullptr);
    std::tm value{};
#ifdef _WIN32
    if (localtime_s(&value, &now) != 0) return;
#else
    if (localtime_r(&now, &value) == nullptr) return;
#endif
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02d %02d:%02d:%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    const std::string line = std::string("[") + buffer + "] " + message;
    log_info(line);
    try {
        fs::append_text(backend_log_file(), line + "\n");
    } catch (const std::exception&) {
        // 日志失败不影响业务
    }
}

#ifdef _WIN32

std::wstring utf8_to_wide(const std::string& text) {
    if (text.empty()) return std::wstring();
    const int size = ::MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                           nullptr, 0);
    std::wstring wide(static_cast<std::size_t>(size), L'\0');
    ::MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()), wide.data(), size);
    return wide;
}

// ---------------- 通用 Win32 辅助 ----------------

// 进程是否还活着：不发送信号，不会误杀
bool pid_alive(long long pid) {
    if (pid <= 0) return false;
    constexpr DWORD kQueryLimited = 0x1000;  // PROCESS_QUERY_LIMITED_INFORMATION
    HANDLE handle = ::OpenProcess(kQueryLimited, FALSE, static_cast<DWORD>(pid));
    if (handle == nullptr) return false;
    DWORD code = 0;
    const bool ok = ::GetExitCodeProcess(handle, &code) != 0;
    ::CloseHandle(handle);
    return ok && code == 259;  // STILL_ACTIVE
}

std::string main_title() {
    try {
        const Json title = dispatch("store.score.window_title", Json::object());
        if (title.is_string() && !title.as_string().empty()) return title.as_string();
    } catch (const std::exception&) {
        // 主窗口标题取不到时退回默认标题
    }
    return "课程表";
}

std::intptr_t main_window_handle() {
    const std::wstring title = utf8_to_wide(main_title());
    const HWND hwnd = ::FindWindowW(nullptr, title.c_str());
    return reinterpret_cast<std::intptr_t>(hwnd);
}

bool activate_main_window() {
    const std::intptr_t handle = main_window_handle();
    if (handle == 0) return false;
    const HWND hwnd = reinterpret_cast<HWND>(handle);
    ::ShowWindow(hwnd, 9);  // SW_RESTORE
    ::SetForegroundWindow(hwnd);
    return true;
}

// ---------------- 子进程槽位（overlay / homework / ball） ----------------

struct ChildSlot {
    HANDLE handle = nullptr;
    DWORD pid = 0;
    double last_try = 0.0;
};

ChildSlot g_overlay;
ChildSlot g_homework;
ChildSlot g_ball;

bool child_alive(const ChildSlot& slot) {
    if (slot.handle == nullptr) return false;
    DWORD code = 0;
    if (::GetExitCodeProcess(slot.handle, &code) == 0) return false;
    return code == 259;  // STILL_ACTIVE
}

DWORD child_exit_code(const ChildSlot& slot) {
    DWORD code = 0;
    if (slot.handle == nullptr || ::GetExitCodeProcess(slot.handle, &code) == 0) return 0;
    return code;
}

void release_slot(ChildSlot* slot) {
    if (slot->handle != nullptr) ::CloseHandle(slot->handle);
    slot->handle = nullptr;
    slot->pid = 0;
}

// 隐藏控制台窗口拉起子进程，工作目录为安装目录
bool spawn_child(ChildSlot* slot, const char* exe_name) {
    const std::string exe = fs::join(app_dir(), exe_name);
    const std::wstring wide_exe = utf8_to_wide(exe);
    std::wstring command = L"\"" + wide_exe + L"\"";
    const std::wstring cwd = utf8_to_wide(app_dir());
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION info{};
    const BOOL ok = ::CreateProcessW(wide_exe.c_str(), command.data(), nullptr, nullptr, FALSE,
                                     CREATE_NO_WINDOW, nullptr, cwd.empty() ? nullptr : cwd.c_str(),
                                     &startup, &info);
    if (!ok) return false;
    ::CloseHandle(info.hThread);
    slot->handle = info.hProcess;
    slot->pid = info.dwProcessId;
    return true;
}

void ensure_child(ChildSlot* slot, const char* exe_name, const char* label) {
    if (child_alive(*slot)) return;
    if (slot->handle != nullptr) {
        service_log(std::string(label) + " 进程已退出（code=" +
                    std::to_string(child_exit_code(*slot)) + "），准备重启");
        release_slot(slot);
    }
    const double now = now_seconds();
    if (now - slot->last_try < kRestartGap) return;
    slot->last_try = now;
    if (spawn_child(slot, exe_name)) {
        service_log(std::string(label) + " 已启动  PID=" + std::to_string(slot->pid));
    } else {
        service_log(std::string("spawn ") + label + " 失败: 错误码 " +
                    std::to_string(static_cast<int>(::GetLastError())));
    }
}

void kill_child(ChildSlot* slot, const char* label) {
    if (slot->handle == nullptr) return;
    const DWORD pid = slot->pid;
    ::TerminateProcess(slot->handle, 1);
    ::WaitForSingleObject(slot->handle, 2000);
    release_slot(slot);
    service_log(std::string(label) + " 已终止  PID=" + std::to_string(pid));
}

// ---------------- 作业弹窗状态 ----------------

// "HH:MM" → 当日分钟数
int parse_hm(const std::string& text) {
    int hour = 0;
    int minute = 0;
    if (std::sscanf(text.c_str(), "%d:%d", &hour, &minute) != 2) return -1;
    if (hour < 0 || hour > 24 || minute < 0 || minute > 59) return -1;
    return hour * 60 + minute;
}

int now_minutes() {
    const std::time_t now = std::time(nullptr);
    std::tm value{};
    if (localtime_s(&value, &now) != 0) return -1;
    return value.tm_hour * 60 + value.tm_min;
}

std::string today_text() {
    const std::time_t now = std::time(nullptr);
    std::tm value{};
    if (localtime_s(&value, &now) != 0) return std::string();
    char buffer[16];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02d", value.tm_year + 1900, value.tm_mon + 1,
                  value.tm_mday);
    return buffer;
}

// 晚辅开始时间（schedule_core.EVENING_START，取不到时退回 SCHOOL_END）
int evening_start_minutes() {
    int school_end = -1;
    int evening = -1;
    try {
        const Json config = dispatch("store.schedule.config", Json::object());
        for (const Json& block : config["blocks"].elements()) {
            const int start = parse_hm(block["start"].as_string(""));
            const int end = parse_hm(block["end"].as_string(""));
            if (start > school_end) school_end = start;
            if (end > school_end) school_end = end;
            if (evening < 0 && start >= 0 &&
                block["name"].as_string("").find("晚辅") != std::string::npos) {
                evening = start;
            }
        }
    } catch (const std::exception&) {
        // 配置读取失败时按 0 点处理（当天允许弹作业）
    }
    if (evening >= 0) return evening;
    return school_end >= 0 ? school_end : 0;
}

bool homework_shown_today(const std::string& day) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    const std::string text = fs::read_text(homework_shown_file(), "");
    if (text.empty()) return false;
    Json data;
    if (!Json::try_parse(text, &data, nullptr) || !data.is_object()) return false;
    return data["date"].as_string("") == day;
}

void mark_homework_shown(const std::string& day) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    Json data = Json::object();
    data.set("date", Json(day));
    try {
        fs::write_text(homework_shown_file(), data.dump());  // 与 json.dump 一致：紧凑格式
    } catch (const std::exception&) {
        // 写不进去就下次再弹，不影响主流程
    }
}

bool has_homework_today() {
    try {
        const Json items = dispatch("store.homework.today_items", Json::object());
        return items.is_array() && items.size() > 0;
    } catch (const std::exception&) {
        return false;
    }
}

// ---------------- win.service 动作 ----------------

Json do_write_pid(const Json&) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    try {
        fs::write_text(pid_file(), std::to_string(::GetCurrentProcessId()));
    } catch (const std::exception&) {
        // Python 同样静默
    }
    return Json();
}

Json do_clean_pid(const Json&) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    try {
        if (!fs::exists(pid_file())) return Json();
        if (trim(fs::read_text(pid_file(), "")) == std::to_string(::GetCurrentProcessId())) {
            fs::remove(pid_file());
        }
    } catch (const std::exception&) {
        // 忽略
    }
    return Json();
}

Json do_is_already_running(const Json&) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    try {
        if (!fs::exists(pid_file())) return Json(false);
        const std::string text = trim(fs::read_text(pid_file(), ""));
        if (text.empty()) return Json(false);
        for (char ch : text) {
            if (ch < '0' || ch > '9') return Json(false);  // Python 的 int() 失败
        }
        return Json(pid_alive(std::atoll(text.c_str())));
    } catch (const std::exception&) {
        return Json(false);
    }
}

Json do_ensure_overlay(const Json&) {
    std::lock_guard<std::mutex> guard(g_child_mutex);
    ensure_child(&g_overlay, kOverlayExe, "overlay");
    return Json();
}

Json do_kill_overlay(const Json&) {
    std::lock_guard<std::mutex> guard(g_child_mutex);
    kill_child(&g_overlay, "overlay");
    return Json();
}

Json do_ensure_ball(const Json&) {
    std::lock_guard<std::mutex> guard(g_child_mutex);
    ensure_child(&g_ball, kBallExe, "ball");
    return Json();
}

Json do_kill_ball(const Json&) {
    std::lock_guard<std::mutex> guard(g_child_mutex);
    kill_child(&g_ball, "ball");
    return Json();
}

Json do_ensure_homework(const Json& args) {
    const Json info = arg_json(args, "info");
    std::lock_guard<std::mutex> guard(g_child_mutex);
    if (info["day"].as_int(-1) < 0 || info["disabled"].as_bool(false)) return Json();
    const int minutes = now_minutes();
    if (minutes >= 0 && minutes < evening_start_minutes()) return Json();
    const std::string day = today_text();
    if (homework_shown_today(day)) return Json();
    if (!has_homework_today()) return Json();   // 没有作业就不弹
    if (child_alive(g_homework)) return Json();
    mark_homework_shown(day);
    if (spawn_child(&g_homework, kHomeworkExe)) {
        service_log("作业窗口已启动  PID=" + std::to_string(g_homework.pid));
    } else {
        service_log("spawn 作业窗口失败: 错误码 " +
                    std::to_string(static_cast<int>(::GetLastError())));
    }
    return Json();
}

Json do_kill_homework(const Json&) {
    std::lock_guard<std::mutex> guard(g_child_mutex);
    kill_child(&g_homework, "作业窗口");
    return Json();
}

bool g_update_worker_started = false;    // 只启动一次（对应 Python 每次 main() 起一个线程）
std::atomic<bool> g_update_worker_active{false};

// 开机检查一次，之后每 6 小时检查；只检查不下载，下载由主界面显示进度
void update_worker_loop() {
    bool first = true;
    while (g_update_worker_active.load()) {
        try {
            Json args = Json::object();
            args.set("force", Json(first));
            const Json manifest = dispatch("update.check", args);
            if (manifest.is_object()) {
                service_log("发现新版本 " + manifest["version"].as_string(""));
            }
        } catch (const std::exception& exc) {
            service_log(std::string("更新检查异常: ") + exc.what());
        }
        first = false;
        // 分段睡眠，便于宿主退出时尽快结束
        for (long long waited = 0; waited < kUpdateLoopSeconds && g_update_worker_active.load();
             ++waited) {
            std::this_thread::sleep_for(std::chrono::seconds(1));
        }
        if (!g_update_worker_active.load()) break;
    }
}

Json do_start_update_worker(const Json&) {
    std::lock_guard<std::mutex> guard(g_child_mutex);
    if (g_update_worker_started) return Json();
    g_update_worker_started = true;
    g_update_worker_active.store(true);
    std::thread(update_worker_loop).detach();
    return Json();
}

// ---------------- win.ball 动作 ----------------

Json do_main_window_handle(const Json&) {
    return Json(static_cast<long long>(main_window_handle()));
}

Json do_request_open_score(const Json& args) {
    const bool readonly = arg_bool(args, "readonly", false);
    if (main_window_handle() == 0) return Json(false);
    {
        std::lock_guard<std::mutex> guard(g_file_mutex);
        try {
            fs::write_text(open_score_request_file(), readonly ? "readonly" : "edit");
        } catch (const std::exception&) {
            return Json(false);
        }
    }
    activate_main_window();
    return Json(true);
}

Json do_take_open_score_request(const Json&) {
    std::string mode;
    {
        std::lock_guard<std::mutex> guard(g_file_mutex);
        try {
            if (!fs::exists(open_score_request_file())) return Json("");
            mode = trim(fs::read_text(open_score_request_file(), ""));
        } catch (const std::exception&) {
            return Json("");
        }
        fs::remove(open_score_request_file());
    }
    return Json(mode == "readonly" ? "readonly" : "edit");
}

Json do_pid_alive(const Json& args) {
    return Json(pid_alive(arg_int(args, "pid", 0)));
}

// 调用方需持有 g_file_mutex
long long read_ball_pid() {
    const std::string text = trim(fs::read_text(ball_pid_file(), ""));
    if (text.empty()) return 0;
    for (char ch : text) {
        if (ch < '0' || ch > '9') return 0;  // Python 的 int() 失败
    }
    return std::atoll(text.c_str());
}

bool ball_running_now() {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    return pid_alive(read_ball_pid());
}

Json do_ball_pid(const Json&) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    return Json(read_ball_pid());
}

Json do_ball_running(const Json&) { return Json(ball_running_now()); }

Json do_request_show_ball(const Json&) {
    if (!ball_running_now()) return Json(false);
    std::lock_guard<std::mutex> guard(g_file_mutex);
    try {
        fs::write_text(show_ball_request_file(), "show");
    } catch (const std::exception&) {
        return Json(false);
    }
    return Json(true);
}

Json do_take_show_ball_request(const Json&) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    if (!fs::exists(show_ball_request_file())) return Json(false);
    fs::remove(show_ball_request_file());
    return Json(true);
}

Json do_activate_main_window(const Json&) { return Json(activate_main_window()); }

#else  // 非 Windows：文件类动作也一并置为 unsupported，避免半套语义

void register_unsupported(const char* name) {
    register_action(name, [name](const Json&) -> Json {
        throw ApiError("unsupported", std::string(name) + " 仅 Windows 支持");
    });
}

#endif  // _WIN32

}  // namespace

void register_win_service() {
#ifdef _WIN32
    // ---------- backend_service ----------
    register_action("win.service.write_pid", do_write_pid);
    register_action("win.service.clean_pid", do_clean_pid);
    register_action("win.service.is_already_running", do_is_already_running);
    register_action("win.service.ensure_overlay", do_ensure_overlay);
    register_action("win.service.kill_overlay", do_kill_overlay);
    register_action("win.service.ensure_homework", do_ensure_homework);
    register_action("win.service.kill_homework", do_kill_homework);
    register_action("win.service.ensure_ball", do_ensure_ball);
    register_action("win.service.kill_ball", do_kill_ball);
    register_action("win.service.start_update_worker", do_start_update_worker);
    register_action("win.service._homework_shown_today", [](const Json& args) {
        return Json(homework_shown_today(arg_string(args, "day", "")));
    });
    register_action("win.service._mark_homework_shown", [](const Json& args) {
        mark_homework_shown(arg_string(args, "day", ""));
        return Json();
    });

    // ---------- ball_bridge ----------
    register_action("win.ball.main_window_handle", do_main_window_handle);
    register_action("win.ball.request_open_score", do_request_open_score);
    register_action("win.ball.take_open_score_request", do_take_open_score_request);
    register_action("win.ball.pid_alive", do_pid_alive);
    register_action("win.ball.ball_pid", do_ball_pid);
    register_action("win.ball.ball_running", do_ball_running);
    register_action("win.ball.request_show_ball", do_request_show_ball);
    register_action("win.ball.take_show_ball_request", do_take_show_ball_request);
    register_action("win.ball.activate_main_window", do_activate_main_window);
#else
    const char* const names[] = {
        "win.service.write_pid",
        "win.service.clean_pid",
        "win.service.is_already_running",
        "win.service.ensure_overlay",
        "win.service.kill_overlay",
        "win.service.ensure_homework",
        "win.service.kill_homework",
        "win.service.ensure_ball",
        "win.service.kill_ball",
        "win.service.start_update_worker",
        "win.service._homework_shown_today",
        "win.service._mark_homework_shown",
        "win.ball.main_window_handle",
        "win.ball.request_open_score",
        "win.ball.take_open_score_request",
        "win.ball.pid_alive",
        "win.ball.ball_pid",
        "win.ball.ball_running",
        "win.ball.request_show_ball",
        "win.ball.take_show_ball_request",
        "win.ball.activate_main_window",
    };
    for (const char* name : names) register_unsupported(name);
#endif
}

}  // namespace tt
