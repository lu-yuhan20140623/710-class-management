// 事件总线 / 系统时间调试 / 版本信息（对应 Python core/plugin_events.py、core/time_debug.py、core/version.py）。
//
// 事件订阅的替换约定：C++ 侧没有 Python 回调对象，订阅方改为「动作名」。
//   core.events.on    {event, action}          记录「事件 event 触发时调用动作 action」，同一 action 去重
//   core.events.off   {event, action}          取消订阅（对应 Python off）
//   core.events.emit  {event, payload}         把事件与 payload 记入待派发队列，返回本次事件的订阅者动作名数组；
//                                              由宿主（Python / Kotlin）按返回的数组逐个 dispatch，并各自捕获异常，
//                                              以免一个订阅方出错影响其他订阅方
//   core.events.clear {}                       清空全部订阅
#include "tt/api.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#include "tt/fs.hpp"
#include "tt/http.hpp"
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

#ifndef TT_APP_VERSION
#define TT_APP_VERSION "0.0.0"
#endif

std::mutex g_file_mutex;    // time_modified.marker / version.json
std::mutex g_events_mutex;  // 事件订阅表与待派发队列

const std::size_t kMaxPendingEvents = 256;  // 队列只保留最近若干条，避免长期运行无限增长

// ---------- 通用返回 ----------

Json pair(bool ok, const std::string& message) {
    Json out = Json::array();
    out.push_back(Json(ok));
    out.push_back(Json(message));
    return out;
}

// ---------- 时间格式化 ----------

std::string format_datetime(const std::tm& value) {
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02d %02d:%02d:%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return buffer;
}

std::string format_iso(const std::tm& value) {
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02dT%02d:%02d:%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return buffer;
}

std::string format_slash(const std::tm& value) {
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d/%02d/%02d %02d:%02d:%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return buffer;
}

bool local_tm(std::tm* out) {
    const std::time_t now = std::time(nullptr);
#ifdef _WIN32
    return localtime_s(out, &now) == 0;
#else
    return localtime_r(&now, out) != nullptr;
#endif
}

bool utc_tm(std::time_t stamp, std::tm* out) {
#ifdef _WIN32
    return gmtime_s(out, &stamp) == 0;
#else
    return gmtime_r(&stamp, out) != nullptr;
#endif
}

std::string now_local_text() {
    std::tm value{};
    if (!local_tm(&value)) return "";
    return format_datetime(value);
}

std::string now_local_iso() {
    std::tm value{};
    if (!local_tm(&value)) return "";
    return format_iso(value);
}

// 解析 "YYYY-MM-DD HH:MM:SS"（也接受 'T' 分隔、缺省分/秒）
bool parse_datetime(const std::string& text, std::tm* out) {
    std::string normalized = text;
    for (char& ch : normalized) {
        if (ch == 'T') ch = ' ';
    }
    int year = 0;
    int month = 0;
    int day = 0;
    int hour = 0;
    int minute = 0;
    int second = 0;
    const int count = std::sscanf(normalized.c_str(), "%d-%d-%d %d:%d:%d", &year, &month, &day, &hour,
                                  &minute, &second);
    if (count < 3) return false;
    if (month < 1 || month > 12 || day < 1 || day > 31) return false;
    if (hour < 0 || hour > 23 || minute < 0 || minute > 59 || second < 0 || second > 60) return false;
    std::tm value{};
    value.tm_year = year - 1900;
    value.tm_mon = month - 1;
    value.tm_mday = day;
    value.tm_hour = hour;
    value.tm_min = minute;
    value.tm_sec = second;
    *out = value;
    return true;
}

// 毫秒 epoch → 北京时间（UTC+8）文本
std::string beijing_from_epoch(long long milliseconds) {
    const std::time_t stamp = static_cast<std::time_t>(milliseconds / 1000 + 8 * 3600);
    std::tm value{};
    if (!utc_tm(stamp, &value)) return "";
    return format_datetime(value);
}

// ---------- 修改标记（time_modified.marker） ----------

std::string marker_path() { return fs::data_file("time_modified.marker"); }

void mark_modified() {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    try {
        fs::write_text(marker_path(), now_local_iso());
    } catch (const std::exception& exc) {
        log_warn(std::string("写入时间修改标记失败：") + exc.what());
    }
}

void clear_marker() {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    fs::remove(marker_path());
}

bool time_was_modified() {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    return fs::exists(marker_path());
}

// ---------- 系统时间 ----------

#ifdef _WIN32
Json set_system_time(const std::string& target) {
    std::tm value{};
    if (!parse_datetime(target, &value)) return pair(false, "时间格式不正确：" + target);
    SYSTEMTIME stamp{};
    stamp.wYear = static_cast<WORD>(value.tm_year + 1900);
    stamp.wMonth = static_cast<WORD>(value.tm_mon + 1);
    stamp.wDayOfWeek = 0;
    stamp.wDay = static_cast<WORD>(value.tm_mday);
    stamp.wHour = static_cast<WORD>(value.tm_hour);
    stamp.wMinute = static_cast<WORD>(value.tm_min);
    stamp.wSecond = static_cast<WORD>(value.tm_sec);
    stamp.wMilliseconds = 0;
    if (!::SetLocalTime(&stamp)) {
        return pair(false, "设置系统时间失败（需要管理员权限），错误码 " +
                               std::to_string(static_cast<int>(::GetLastError())));
    }
    mark_modified();
    return pair(true, "系统时间已设为 " + format_slash(value));
}
#else
Json set_system_time(const std::string&) { return pair(false, "当前平台不支持修改系统时间"); }
#endif

// 从网络获取北京时间（UTC+8）；失败返回空串
std::string fetch_network_time() {
    const std::map<std::string, std::string> headers{{"User-Agent", "Mozilla/5.0"}};

    // 源 1：淘宝时间戳接口（毫秒 epoch）。tt::http::Response 不含响应头，只看响应体
    {
        const http::Response resp = http::request(
            "GET", "http://api.m.taobao.com/rest/api3.do?api=mtop.common.getTimestamp", "", headers, 5000);
        Json data;
        if (resp.ok() && Json::try_parse(resp.body, &data, nullptr)) {
            const std::string text = data["data"]["t"].as_string("");
            const long long millis = text.empty() ? 0 : std::atoll(text.c_str());
            if (millis > 0) return beijing_from_epoch(millis);
        }
    }

    // 源 2：返回 JSON 的授时接口。响应头 Date 字段拿不到，因此用响应体里的时间字符串
    {
        const http::Response resp =
            http::request("GET", "https://quan.suning.com/getSysTime.do", "", headers, 5000);
        Json data;
        if (resp.ok() && Json::try_parse(resp.body, &data, nullptr)) {
            std::string text = data["sysTime2"].as_string("");
            if (text.size() >= 19) {
                text = text.substr(0, 19);
                std::replace(text.begin(), text.end(), 'T', ' ');
                return text;
            }
        }
    }

    return "";
}

Json do_time_was_modified(const Json&) { return Json(time_was_modified()); }

Json do_mark_modified(const Json&) {
    mark_modified();
    return Json();
}

Json do_clear_marker(const Json&) {
    clear_marker();
    return Json();
}

Json do_set_system_time(const Json& args) {
    return set_system_time(arg_string(args, "target", ""));
}

Json do_get_network_time(const Json&) {
    const std::string net = fetch_network_time();
    return net.empty() ? Json() : Json(net);
}

Json do_restore_beijing_time(const Json&) {
    const std::string net = fetch_network_time();
    if (!net.empty()) {
        const Json result = set_system_time(net);
        if (result[0].as_bool()) {
            clear_marker();
            return result;
        }
        return pair(false, "网络时间获取成功但设置失败：" + result[1].as_string(""));
    }
    // 网络不可用时退回本机时间（此时本机时区通常已是东八区）
    const Json result = set_system_time(now_local_text());
    if (result[0].as_bool()) {
        clear_marker();
        return result;
    }
    return pair(false, "网络时间不可用且本机设置失败：" + result[1].as_string(""));
}

Json do_auto_restore_if_needed(const Json&) {
    if (!time_was_modified()) return Json();
    const Json result = do_restore_beijing_time(Json::object());
    return Json(result[1].as_string(""));
}

// ---------- 事件总线 ----------

std::vector<Json> g_pending_events;                               // 待派发队列
std::map<std::string, std::vector<std::string>> g_subscriptions;   // 事件 → 动作名列表

Json do_events_on(const Json& args) {
    const std::string event = arg_string(args, "event");
    const std::string action = arg_string(args, "action");
    std::lock_guard<std::mutex> guard(g_events_mutex);
    std::vector<std::string>& targets = g_subscriptions[event];
    if (std::find(targets.begin(), targets.end(), action) == targets.end()) {
        targets.push_back(action);
    }
    return Json(action);
}

Json do_events_off(const Json& args) {
    const std::string event = arg_string(args, "event");
    const std::string action = arg_string(args, "action");
    std::lock_guard<std::mutex> guard(g_events_mutex);
    const auto it = g_subscriptions.find(event);
    if (it == g_subscriptions.end()) return Json();
    std::vector<std::string>& targets = it->second;
    targets.erase(std::remove(targets.begin(), targets.end(), action), targets.end());
    if (targets.empty()) g_subscriptions.erase(it);
    return Json();
}

Json do_events_emit(const Json& args) {
    const std::string event = arg_string(args, "event");
    const Json* payload = args.find("payload");
    Json record = Json::object();
    record.set("event", Json(event));
    record.set("payload", payload && !payload->is_null() ? *payload : Json::object());

    std::vector<std::string> targets;
    {
        std::lock_guard<std::mutex> guard(g_events_mutex);
        const auto it = g_subscriptions.find(event);
        if (it != g_subscriptions.end()) targets = it->second;
        g_pending_events.push_back(record);
        if (g_pending_events.size() > kMaxPendingEvents) {
            g_pending_events.erase(g_pending_events.begin());
        }
    }

    Json out = Json::array();
    for (const auto& name : targets) out.push_back(Json(name));
    return out;
}

Json do_events_clear(const Json&) {
    std::lock_guard<std::mutex> guard(g_events_mutex);
    g_subscriptions.clear();
    return Json();
}

// ---------- 版本信息 ----------

Json do_version_info(const Json&) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    Json data;
    const std::string text = fs::read_text(fs::data_file("version.json"), "");
    if (!Json::try_parse(text, &data, nullptr) || !data.is_object()) {
        // 开发态（未打包）没有 version.json，用构建时写入的版本号兜底
        Json out = Json::object();
        out.set("version", Json(std::string(TT_APP_VERSION)));
        return out;
    }
    Json out = Json::object();
    out.set("version", Json(data["version"].as_string("")));
    out.set("render_version", Json(data["render_version"].as_string("")));
    return out;
}

}  // namespace

void register_core_misc() {
    // 事件总线
    register_action("core.events.on", do_events_on);
    register_action("core.events.off", do_events_off);
    register_action("core.events.emit", do_events_emit);
    register_action("core.events.clear", do_events_clear);

    // 系统时间调试
    register_action("core.time.time_was_modified", do_time_was_modified);
    register_action("core.time.auto_restore_if_needed", do_auto_restore_if_needed);
    register_action("core.time.set_system_time", do_set_system_time);
    register_action("core.time.get_network_time", do_get_network_time);
    register_action("core.time.restore_beijing_time", do_restore_beijing_time);
    register_action("core.time._mark_modified", do_mark_modified);
    register_action("core.time._clear_marker", do_clear_marker);

    // 版本信息
    register_action("core.version.info", do_version_info);
}

}  // namespace tt
