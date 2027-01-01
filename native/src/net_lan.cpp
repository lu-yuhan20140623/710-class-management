// net/lan_server.py 的 C++ 实现：老师电脑上常驻的局域网 HTTP 服务。
//
// 手机 / 家长端 / 悬浮球通过 HTTP 读取快照、配对授权、审批确认、家长登录，
// 并通过 /api/events 的 SSE 长连接接收实时推送。
// 自己实现最小 HTTP/1.1 服务端：Windows 走 winsock2，Android 走 POSIX socket；
// 一个 accept 线程 + 每连接一个线程，停止时关闭监听 / 客户端 socket 唤醒阻塞并 join。
//
// 业务数据一律通过 tt::dispatch 调用已有动作（课表、积分、作业），
// 对方动作未注册（unknown_action）时降级为空数据，不影响服务本身。
#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <deque>
#include <initializer_list>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "tt/api.hpp"
#include "tt/crypto.hpp"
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
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>
#endif

namespace tt {
namespace {

// ===================== 常量 =====================

constexpr int kDefaultPort = 8765;
constexpr int kHeartbeatSeconds = 12;
constexpr double kPairTtl = 180.0;              // 配对请求有效期（秒）
constexpr double kApprovalTtl = 120.0;          // 审批请求有效期（秒）
constexpr double kParentTokenTtl = 12 * 3600.0; // 家长 token 有效期（秒）
constexpr std::size_t kMaxHeaderBytes = 32 * 1024;
constexpr std::size_t kMaxBodyBytes = 64 * 1024 * 1024;  // 作业图片走 base64，需要放宽
constexpr std::size_t kSubscriberQueue = 8;              // 慢客户端最多积压 8 条，超过丢最旧

const char* const kVERSION_FALLBACK = "4.1.0";
const char* const kWEEKDAY_NAMES[7] = {"星期一", "星期二", "星期三", "星期四",
                                       "星期五", "星期六", "星期日"};
const char* const kWatchedFiles[] = {
    "class_data.txt",      "student_data.txt",   "group_data.txt", "hygiene_data.txt",
    "overrides.json",      "disabled_ranges.json", "settings.json", "homework_data.json",
};

// ===================== 通用文本 / JSON 工具 =====================

std::string trim(const std::string& text) {
    const char* kSpace = " \t\n\r\f\v";
    const std::size_t begin = text.find_first_not_of(kSpace);
    if (begin == std::string::npos) return std::string();
    const std::size_t end = text.find_last_not_of(kSpace);
    return text.substr(begin, end - begin + 1);
}

std::string lower_ascii(const std::string& text) {
    std::string out = text;
    for (char& ch : out) {
        if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    }
    return out;
}

std::string upper_ascii(const std::string& text) {
    std::string out = text;
    for (char& ch : out) {
        if (ch >= 'a' && ch <= 'z') ch = static_cast<char>(ch - 'a' + 'A');
    }
    return out;
}

bool starts_with(const std::string& text, const std::string& prefix) {
    return text.size() >= prefix.size() && text.compare(0, prefix.size(), prefix) == 0;
}

// 按码点截断（Python 的 str[:n]）
std::string truncate_chars(const std::string& text, std::size_t count) {
    std::size_t chars = 0;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if ((static_cast<unsigned char>(text[i]) & 0xC0) != 0x80) {
            if (chars == count) return text.substr(0, i);
            ++chars;
        }
    }
    return text;
}

Json make_object(std::initializer_list<std::pair<std::string, Json>> items) {
    Json out = Json::object();
    for (const auto& item : items) out.set(item.first, item.second);
    return out;
}

// Python 的 dict.get(key, default)：键存在但为 null 时返回 null
Json field(const Json& obj, const std::string& key, Json fallback) {
    const Json* found = obj.find(key);
    return found ? *found : std::move(fallback);
}

bool truthy(const Json& value) {
    switch (value.type()) {
        case Json::Type::Null: return false;
        case Json::Type::Bool: return value.as_bool();
        case Json::Type::Number: return value.as_double() != 0.0;
        case Json::Type::String: return !value.as_string().empty();
        case Json::Type::Array:
        case Json::Type::Object: return value.size() != 0;
    }
    return false;
}

// Python 的 str()：null 取调用方给的文本
std::string text_of(const Json& value) { return value.as_string(""); }

Json number_json(double value) {
    if (std::isfinite(value) && value == static_cast<double>(static_cast<long long>(value))) {
        return Json(static_cast<long long>(value));
    }
    return Json(value);
}

// ===================== 时间工具 =====================

std::tm tm_from_time_t(std::time_t stamp) {
    std::tm value{};
#ifdef _WIN32
    localtime_s(&value, &stamp);
#else
    localtime_r(&stamp, &value);
#endif
    return value;
}

std::tm local_now_tm() { return tm_from_time_t(std::time(nullptr)); }

std::string format_tm(const std::tm& value, const char* fmt) {
    char buffer[64];
    if (std::strftime(buffer, sizeof(buffer), fmt, &value) == 0) return std::string();
    return std::string(buffer);
}

std::string now_text() { return format_tm(local_now_tm(), "%Y-%m-%d %H:%M:%S"); }

std::string today_text() { return format_tm(local_now_tm(), "%Y-%m-%d"); }

double epoch_seconds() {
    using namespace std::chrono;
    const auto since = system_clock::now().time_since_epoch();
    return duration_cast<duration<double>>(since).count();
}

long long epoch_millis() {
    using namespace std::chrono;
    const auto since = system_clock::now().time_since_epoch();
    return duration_cast<milliseconds>(since).count();
}

int weekday_index(const std::tm& value) { return (value.tm_wday + 6) % 7; }  // 周一为 0

// 平移到当天中午 12:00，并用 mktime 归一化跨月/跨年
std::tm noon_of(std::tm value, int day_offset) {
    value.tm_mday += day_offset;
    value.tm_hour = 12;
    value.tm_min = 0;
    value.tm_sec = 0;
    value.tm_isdst = -1;
    std::mktime(&value);
    return value;
}

// "2026-11-16 08:12:34" → "11-16 08:12"；解析失败原样返回
std::string short_time(const std::string& text) {
    int year = 0;
    int month = 0;
    int day = 0;
    int hour = 0;
    int minute = 0;
    int second = 0;
    if (std::sscanf(text.c_str(), "%d-%d-%d %d:%d:%d", &year, &month, &day, &hour, &minute,
                    &second) != 6) {
        return text;
    }
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%02d-%02d %02d:%02d", month, day, hour, minute);
    return std::string(buffer);
}

// datetime / time → "HH:MM"；null 保持 null
Json clock_text(const Json& value) {
    if (!value.is_string()) return Json();
    const std::string text = value.as_string();
    const std::size_t space = text.find(' ');
    if (space != std::string::npos && text.size() >= space + 6) {
        return Json(text.substr(space + 1, 5));
    }
    if (text.size() >= 5 && text[2] == ':') return Json(text.substr(0, 5));
    return Json();
}

// 卫生每天中午 / 积分每周一中午的重置说明
std::string next_reset_text(const std::tm& now) {
    const std::tm last_noon = noon_of(now, now.tm_hour >= 12 ? 0 : -1);
    const std::tm next_hygiene = noon_of(last_noon, 1);
    std::tm monday_noon = noon_of(now, -weekday_index(now));
    if (weekday_index(now) == 0 && now.tm_hour < 12) monday_noon = noon_of(monday_noon, -7);
    const std::tm next_points = noon_of(monday_noon, 7);
    return "卫生每天中午 12:00 重置（下次 " + format_tm(next_hygiene, "%m-%d %H:%M") +
           "） · 积分每周一中午 12:00 重置（下次 " + format_tm(next_points, "%m-%d %H:%M") + "）";
}

// ===================== 业务数据（通过 dispatch 取） =====================

bool try_dispatch(const std::string& action, const Json& args, Json* out) {
    if (!has_action(action)) return false;
    try {
        Json value = dispatch(action, args);
        if (out) *out = std::move(value);
        return true;
    } catch (const ApiError& exc) {
        if (exc.code() != "unknown_action") {
            log_warn("LAN 调用 " + action + " 失败：" + exc.what());
        }
        return false;
    } catch (const std::exception& exc) {
        log_warn("LAN 调用 " + action + " 失败：" + exc.what());
        return false;
    }
}

std::string version_text() {
    Json info;
    if (try_dispatch("core.version.info", Json::object(), &info)) {
        const std::string version = text_of(info["version"]);
        if (!version.empty()) return version;
    }
    return kVERSION_FALLBACK;
}

std::string class_name() {
    Json classes;
    if (try_dispatch("store.score.load_classes", Json::object(), &classes) &&
        classes.is_array()) {
        for (const Json& item : classes.elements()) {
            const std::string name = trim(text_of(item));
            if (!name.empty()) return name;
        }
    }
    Json raw;
    if (Json::try_parse(fs::read_text(fs::data_file("class_data.txt"), ""), &raw, nullptr) &&
        raw.is_array()) {
        for (const Json& item : raw.elements()) {
            const std::string name = trim(text_of(item));
            if (!name.empty()) return name;
        }
    }
    Json def;
    if (try_dispatch("store.score.default_class", Json::object(), &def)) {
        const std::string name = text_of(def);
        if (!name.empty()) return name;
    }
    return "课程表";
}

// 学生 / 小组 / 卫生数据：优先走 store.score 的动作，未就绪时直接读同名数据文件
Json score_data(const std::string& action, const std::string& filename) {
    Json value;
    if (try_dispatch(action, Json::object(), &value) && value.is_object()) return value;
    Json raw;
    if (!Json::try_parse(fs::read_text(fs::data_file(filename), ""), &raw, nullptr)) {
        return Json::object();
    }
    return raw.is_object() ? raw : Json::object();
}

long long record_delta(const Json& rec) {
    const long long score =
        static_cast<long long>(std::fabs(rec["score"].as_double(0.0)));  // 记录分值取绝对值
    return text_of(rec["operate"]) == "扣分" ? -score : score;
}

long long student_total(const Json& info) {
    if (!info.is_object()) return 0;
    Json value;
    if (try_dispatch("store.score.student_total", make_object({{"info", info}}), &value)) {
        return value.as_int(0);
    }
    long long total = 0;
    for (const Json& rec : info["records"].elements()) {
        if (rec.is_object()) total += record_delta(rec);
    }
    return total;
}

long long group_total(const Json& group, const Json& stu) {
    if (!group.is_object()) return 0;
    Json value;
    if (try_dispatch("store.score.group_total",
                     make_object({{"group", group}, {"stu", stu}}), &value)) {
        return value.as_int(0);
    }
    long long total = 0;
    for (const Json& rec : group["record"].elements()) {
        if (rec.is_object()) total += record_delta(rec);
    }
    for (const Json& rec : group["records"].elements()) {
        if (rec.is_object()) total += record_delta(rec);
    }
    for (const Json& sid : group["members"].elements()) {
        const Json* info = stu.find(text_of(sid));
        if (info && info->is_object() && !info->empty()) total += student_total(*info);
    }
    return total;
}

Json student_group_map(const Json& groups, const Json& stu) {
    Json out = Json::object();
    for (const auto& entry : groups.items()) {
        for (const Json& sid : entry.second["members"].elements()) {
            const std::string key = text_of(sid);
            if (key.empty() || out.contains(key)) continue;
            if (stu.contains(key)) out.set(key, Json(entry.first));
        }
    }
    return out;
}

std::vector<std::string> group_names(const std::string& cls) {
    const Json groups = score_data("store.score.load_groups", "group_data.txt");
    std::vector<std::string> names;
    const Json& block = groups[cls];
    if (block.is_object()) {
        for (const auto& entry : block.items()) names.push_back(entry.first);
    }
    return names;
}

Json current_period() {
    Json info;
    if (try_dispatch("store.schedule.find_current_period", Json::object(), &info) &&
        info.is_object()) {
        return info;
    }
    return Json::object();
}

// ===================== 视图组装 =====================

Json state_view(const Json& info) {
    const std::tm now = local_now_tm();
    const int day = static_cast<int>(info["day"].as_int(-1));

    Json seconds_to_end;
    if (info["state"].as_string("") == "in_class" && !info["current_end"].is_null()) {
        const Json end_clock = clock_text(info["current_end"]);
        int hour = 0;
        int minute = 0;
        if (end_clock.is_string() &&
            std::sscanf(end_clock.as_string().c_str(), "%d:%d", &hour, &minute) == 2) {
            const long long target = hour * 3600LL + minute * 60LL;
            const long long current = now.tm_hour * 3600LL + now.tm_min * 60LL + now.tm_sec;
            seconds_to_end = Json(target > current ? target - current : 0);
        }
    }

    Json out = Json::object();
    out.set("state", Json(info["state"].as_string("")));
    out.set("weekday", Json(day >= 0 && day < 7 ? kWEEKDAY_NAMES[day] : "周末"));
    out.set("day", Json(day));
    out.set("current_period", field(info, "current_period", Json()));
    out.set("current_name", Json(info["current_name"].as_string("")));
    out.set("current_subject", Json(info["current_subject"].as_string("")));
    out.set("current_start", clock_text(info["current_start"]));
    out.set("current_end", clock_text(info["current_end"]));
    out.set("seconds_to_current_end", seconds_to_end);
    out.set("next_period", field(info, "next_period", Json()));
    out.set("next_name", Json(info["next_name"].as_string("")));
    out.set("next_subject", Json(info["next_subject"].as_string("")));
    out.set("next_start", clock_text(info["next_start"]));
    out.set("next_end", clock_text(info["next_end"]));
    out.set("seconds_to_next", Json(info["seconds_to_next"].as_int(0)));
    out.set("is_counting", Json(info["is_counting"].as_bool(false)));
    out.set("is_prebell", Json(info["is_prebell"].as_bool(false)));
    out.set("seconds_to_prebell", Json(info["seconds_to_prebell"].as_int(0)));
    out.set("disabled", Json(info["disabled"].as_bool(false)));
    out.set("disabled_note", field(info, "disabled_note", Json("")));
    out.set("school_end", clock_text(info["school_end"]));
    out.set("server_epoch_ms", Json(epoch_millis()));
    out.set("server_time", Json(now_text()));
    return out;
}

Json schedule_view() {
    try_dispatch("store.schedule.reload_config", Json::object(), nullptr);
    Json overrides;
    if (!try_dispatch("store.schedule.get_all_overrides", Json::object(), &overrides)) {
        overrides = Json::object();
    }
    Json config;
    if (!try_dispatch("store.schedule.config", Json::object(), &config)) config = Json::object();

    Json periods = Json::array();
    std::vector<std::pair<long long, std::string>> block_ids;
    for (const Json& block : config["blocks"].elements()) {
        if (!block.is_object()) continue;
        Json item = Json::object();
        item.set("id", block["id"]);
        item.set("name", block["name"]);
        item.set("start", block["start"]);
        item.set("end", block["end"]);
        periods.push_back(item);
        block_ids.emplace_back(block["id"].as_int(0), block["id"].as_string(""));
    }

    // 星期按数值升序，保证手机端渲染顺序稳定
    const Json& schedule_map = config["schedule"];
    std::vector<long long> days;
    for (const auto& entry : schedule_map.items()) {
        days.push_back(std::atoll(entry.first.c_str()));
    }
    std::sort(days.begin(), days.end());

    Json cells = Json::array();
    for (long long day : days) {
        const std::string day_key = std::to_string(day);
        const Json& row = schedule_map[day_key];
        for (const auto& block : block_ids) {
            std::string subject;
            const std::string override_key = day_key + "-" + block.second;
            if (overrides.is_object()) {
                const Json* found = overrides.find(override_key);
                if (found && truthy(*found)) subject = text_of(*found);
            }
            if (subject.empty()) subject = text_of(row[block.second]);
            if (subject.empty()) continue;
            cells.push_back(make_object({{"day_index", Json(day)},
                                         {"period_id", Json(block.first)},
                                         {"subject", Json(subject)},
                                         {"classroom", Json("")}}));
        }
    }

    Json out = Json::object();
    out.set("periods", periods);
    out.set("extra_slots", Json::array());
    out.set("schedule", cells);
    out.set("extra_schedule", Json::array());
    return out;
}

Json group_scores(const std::string& cls) {
    const Json students = score_data("store.score.load_students", "student_data.txt");
    const Json groups = score_data("store.score.load_groups", "group_data.txt");
    const Json stu = students[cls].is_object() ? students[cls] : Json::object();
    const Json group_map = groups[cls].is_object() ? groups[cls] : Json::object();

    std::vector<Json> rows;
    for (const auto& entry : group_map.items()) {
        const Json& group = entry.second;
        if (!group.is_object()) continue;

        std::vector<std::string> members;
        for (const Json& sid : group["members"].elements()) {
            if (sid.is_string() && stu.contains(sid.as_string())) members.push_back(sid.as_string());
        }

        const std::string leader_sid = text_of(group["leader"]);
        std::vector<Json> records;
        Json member_rows = Json::array();
        for (const auto& sid : members) {
            const Json info = stu[sid].is_object() ? stu[sid] : Json::object();
            member_rows.push_back(make_object({{"sid", Json(sid)},
                                              {"name", field(info, "name", Json(""))},
                                              {"total", Json(student_total(info))},
                                              {"leader", Json(sid == leader_sid)}}));
            for (const Json& rec : info["records"].elements()) {
                if (!rec.is_object()) continue;
                records.push_back(make_object(
                    {{"time", Json(short_time(text_of(rec["time"])))},
                     {"reason", field(rec, "reason", Json(""))},
                     {"delta", number_json(static_cast<double>(record_delta(rec)))},
                     {"member", field(info, "name", Json(""))}}));
            }
        }
        std::stable_sort(records.begin(), records.end(), [](const Json& a, const Json& b) {
            return a["time"].as_string("") > b["time"].as_string("");
        });

        std::string leader = leader_sid;
        const Json* leader_info = stu.find(leader_sid);
        if (leader_info && leader_info->is_object()) {
            const std::string name = text_of((*leader_info)["name"]);
            if (!name.empty()) leader = name;
        }

        Json kept = Json::array();
        for (std::size_t i = 0; i < records.size() && i < 50; ++i) kept.push_back(records[i]);

        rows.push_back(make_object({{"name", Json(entry.first)},
                                   {"leader", Json(leader)},
                                   {"total", Json(group_total(group, stu))},
                                   {"records", kept},
                                   {"members", member_rows}}));
    }
    std::stable_sort(rows.begin(), rows.end(), [](const Json& a, const Json& b) {
        return a["total"].as_double(0.0) > b["total"].as_double(0.0);
    });

    Json out = Json::array();
    for (const Json& row : rows) out.push_back(row);
    return out;
}

Json student_rows(const std::string& cls) {
    const Json students = score_data("store.score.load_students", "student_data.txt");
    const Json groups = score_data("store.score.load_groups", "group_data.txt");
    const Json stu = students[cls].is_object() ? students[cls] : Json::object();
    const Json group_map = groups[cls].is_object() ? groups[cls] : Json::object();

    Json group_of;
    if (!try_dispatch("store.score.student_group_map",
                      make_object({{"groups", group_map}, {"stu", stu}}), &group_of) ||
        !group_of.is_object()) {
        group_of = student_group_map(group_map, stu);
    }

    std::vector<Json> rows;
    for (const auto& entry : stu.items()) {
        const Json info = entry.second.is_object() ? entry.second : Json::object();
        rows.push_back(make_object({{"sid", Json(entry.first)},
                                   {"name", Json(text_of(info["name"]))},
                                   {"group", Json(text_of(group_of[entry.first]))},
                                   {"total", Json(student_total(info))}}));
    }
    std::sort(rows.begin(), rows.end(), [](const Json& a, const Json& b) {
        const std::string left = a["group"].as_string("");
        const std::string right = b["group"].as_string("");
        if (left != right) return left < right;
        return a["sid"].as_string("") < b["sid"].as_string("");
    });

    Json out = Json::array();
    for (const Json& row : rows) out.push_back(row);
    return out;
}

Json hygiene_view(const std::string& cls) {
    const Json data = score_data("store.score.load_hygiene", "hygiene_data.txt");
    const Json block = data[cls].is_object() ? data[cls] : Json::object();
    const Json raw = field(block, "records", Json::array());

    std::vector<std::pair<std::string, long long>> by_group;
    for (const auto& name : group_names(cls)) by_group.emplace_back(name, 0);
    std::vector<std::pair<std::string, long long>> by_reason;
    const auto bump = [](std::vector<std::pair<std::string, long long>>& table,
                         const std::string& key, long long add) {
        for (auto& item : table) {
            if (item.first == key) {
                item.second += add;
                return;
            }
        }
        table.emplace_back(key, add);
    };

    std::vector<Json> records;
    long long total = 0;
    for (const Json& rec : raw.elements()) {
        if (!rec.is_object()) continue;
        const long long score =
            static_cast<long long>(std::fabs(rec["score"].as_double(0.0)));
        const std::string gname = truthy(rec["group"]) ? text_of(rec["group"]) : "未分组";
        const std::string reason = truthy(rec["reason"]) ? text_of(rec["reason"]) : "未填写";
        bump(by_group, gname, score);
        bump(by_reason, reason, 1);
        total += score;
        records.push_back(make_object(
            {{"group", Json(gname)},
             {"member", field(rec, "name", Json(""))},
             {"reason", Json(reason)},
             {"score", Json(score)},
             {"time", Json(short_time(text_of(rec["time"])))},
             {"date", field(rec, "date", Json(""))},
             {"by", Json(truthy(rec["by"]) ? text_of(rec["by"]) : "未记录")},
             {"by_sid", field(rec, "by_sid", Json(""))}}));
    }
    std::stable_sort(records.begin(), records.end(), [](const Json& a, const Json& b) {
        return a["time"].as_string("") > b["time"].as_string("");
    });

    const auto to_pairs = [](std::vector<std::pair<std::string, long long>> table) {
        std::stable_sort(table.begin(), table.end(),
                         [](const std::pair<std::string, long long>& a,
                            const std::pair<std::string, long long>& b) {
                             return a.second > b.second;
                         });
        Json out = Json::array();
        for (const auto& item : table) {
            Json pair_value = Json::array();
            pair_value.push_back(Json(item.first));
            pair_value.push_back(Json(item.second));
            out.push_back(pair_value);
        }
        return out;
    };

    Json kept = Json::array();
    for (std::size_t i = 0; i < records.size() && i < 300; ++i) kept.push_back(records[i]);

    Json out = Json::object();
    out.set("total_records", Json(static_cast<long long>(records.size())));
    out.set("total_deduct", Json(total));
    out.set("by_group", to_pairs(by_group));
    out.set("by_reason", to_pairs(by_reason));
    out.set("records", kept);
    return out;
}

// ===================== 配对 / 审批（内存表） =====================

struct PairItem {
    std::string id;
    std::string device_id;
    std::string name;
    std::string ip;
    std::string status;
    double created = 0.0;
};

std::mutex g_pair_mutex;
std::vector<PairItem> g_pairs;
long long g_pair_seq = 0;

void cleanup_pairs() {
    const double now = epoch_seconds();
    std::lock_guard<std::mutex> guard(g_pair_mutex);
    for (auto it = g_pairs.begin(); it != g_pairs.end();) {
        if (it->status == "pending" && now - it->created > kPairTtl) it->status = "expired";
        if (now - it->created > kPairTtl * 5) {
            it = g_pairs.erase(it);
            continue;
        }
        ++it;
    }
}

struct ApprovalItem {
    std::string id;
    std::string kind;
    std::string title;
    std::string detail;
    std::string status;
    double created = 0.0;
};

std::mutex g_approval_mutex;
std::vector<ApprovalItem> g_approvals;
long long g_approval_seq = 0;

void cleanup_approvals() {
    const double now = epoch_seconds();
    std::lock_guard<std::mutex> guard(g_approval_mutex);
    for (auto it = g_approvals.begin(); it != g_approvals.end();) {
        if (it->status == "pending" && now - it->created > kApprovalTtl) it->status = "expired";
        if (now - it->created > kApprovalTtl * 5) {
            it = g_approvals.erase(it);
            continue;
        }
        ++it;
    }
}

Json pending_approvals() {
    cleanup_approvals();
    std::lock_guard<std::mutex> guard(g_approval_mutex);
    Json out = Json::array();
    for (const auto& item : g_approvals) {
        if (item.status != "pending") continue;
        out.push_back(make_object({{"id", Json(item.id)},
                                   {"kind", Json(item.kind)},
                                   {"title", Json(item.title)},
                                   {"detail", Json(item.detail)}}));
    }
    return out;
}

std::string new_request_id(long long seq) {
    return std::to_string(static_cast<long long>(epoch_seconds())) + "-" + std::to_string(seq);
}

// ===================== 家长端状态 =====================

std::mutex g_parent_mutex;
Json g_parent_accounts = Json::array();
Json g_parent_class;
std::map<std::string, Json> g_parent_tokens;
bool g_parent_loaded = false;

std::string parent_file_path() { return fs::data_file("parent_accounts.json"); }

void load_parent_state_locked() {
    Json data;
    if (!Json::try_parse(fs::read_text(parent_file_path(), ""), &data, nullptr) ||
        !data.is_object()) {
        data = Json::object();
    }
    Json accounts = Json::array();
    const Json& raw_accounts = data["accounts"];
    if (raw_accounts.is_array()) {
        for (const Json& item : raw_accounts.elements()) {
            if (item.is_object()) accounts.push_back(item);
        }
    }
    g_parent_accounts = accounts;
    const Json& cls = data["class"];
    Json result = Json::object();
    result.set("classId", Json(cls.is_object() ? text_of(cls["classId"]) : std::string()));
    result.set("className", Json(cls.is_object() ? text_of(cls["className"]) : std::string()));
    g_parent_class = result;
}

void save_parent_state_locked() {
    Json data = Json::object();
    data.set("accounts", g_parent_accounts);
    data.set("class", g_parent_class);
    try {
        fs::write_text(parent_file_path(), data.dump(2));
    } catch (const std::exception& exc) {
        log_warn(std::string("写入家长账号状态失败：") + exc.what());
    }
}

void ensure_parent_loaded() {
    std::lock_guard<std::mutex> guard(g_parent_mutex);
    if (g_parent_loaded) return;
    load_parent_state_locked();
    g_parent_loaded = true;
}

Json parent_class_info() {
    ensure_parent_loaded();
    std::lock_guard<std::mutex> guard(g_parent_mutex);
    Json out = Json::object();
    out.set("classId", Json(text_of(g_parent_class["classId"])));
    out.set("className", Json(text_of(g_parent_class["className"])));
    return out;
}

void set_parent_context(const std::string& class_id, const std::string& class_name_value,
                        const Json& accounts) {
    Json clean = Json::array();
    if (accounts.is_array()) {
        for (const Json& item : accounts.elements()) {
            if (!item.is_object()) continue;
            const std::string account_id = trim(text_of(item["accountId"]));
            const std::string sid = trim(text_of(item["sid"]));
            const std::string key_hash = trim(text_of(item["keyHash"]));
            if (account_id.empty() || sid.empty() || key_hash.empty()) continue;
            clean.push_back(make_object({{"accountId", Json(account_id)},
                                         {"sid", Json(sid)},
                                         {"studentName", Json(text_of(item["studentName"]))},
                                         {"keyHash", Json(key_hash)}}));
        }
    }
    Json cls = Json::object();
    cls.set("classId", Json(class_id));
    cls.set("className", Json(class_name_value));

    ensure_parent_loaded();
    std::lock_guard<std::mutex> guard(g_parent_mutex);
    if (clean.dump() == g_parent_accounts.dump() && cls.dump() == g_parent_class.dump()) return;
    g_parent_accounts = clean;
    g_parent_class = cls;
    save_parent_state_locked();
}

Json parent_login(const std::string& class_id, const std::string& sid, const std::string& key) {
    ensure_parent_loaded();
    std::string expected;
    std::string class_title;
    std::vector<Json> accounts;
    {
        std::lock_guard<std::mutex> guard(g_parent_mutex);
        expected = upper_ascii(text_of(g_parent_class["classId"]));
        class_title = text_of(g_parent_class["className"]);
        if (g_parent_accounts.is_array()) {
            for (const Json& item : g_parent_accounts.elements()) accounts.push_back(item);
        }
    }
    if (expected.empty()) {
        return make_object({{"ok", Json(false)}, {"error", Json("电脑还没有同步班级，请先联网")}});
    }
    if (upper_ascii(trim(class_id)) != expected) {
        return make_object({{"ok", Json(false)}, {"error", Json("班级 ID 不正确")}});
    }

    // 只保留字母与数字（中文等非 ASCII 字节同样保留），再求 SHA-256
    std::string normalized;
    for (unsigned char ch : key) {
        if (ch < 0x80) {
            if (std::isalnum(ch) != 0) normalized.push_back(static_cast<char>(std::toupper(ch)));
        } else {
            normalized.push_back(static_cast<char>(ch));
        }
    }
    if (normalized.empty()) {
        return make_object({{"ok", Json(false)}, {"error", Json("请输入密钥")}});
    }
    const std::string digest = crypto::sha256_hex(normalized);

    for (const Json& account : accounts) {
        if (text_of(account["sid"]) != sid) continue;
        if (text_of(account["keyHash"]) != digest) continue;
        const std::string token = crypto::random_hex(18);
        {
            std::lock_guard<std::mutex> guard(g_parent_mutex);
            const double now = epoch_seconds();
            for (auto it = g_parent_tokens.begin(); it != g_parent_tokens.end();) {
                if (it->second["expires"].as_double(0.0) < now) {
                    it = g_parent_tokens.erase(it);
                } else {
                    ++it;
                }
            }
            Json info = Json::object();
            info.set("sid", Json(sid));
            info.set("accountId", Json(text_of(account["accountId"])));
            info.set("studentName", Json(text_of(account["studentName"])));
            info.set("expires", Json(now + kParentTokenTtl));
            g_parent_tokens[token] = info;
        }
        return make_object({{"ok", Json(true)},
                           {"token", Json(token)},
                           {"classId", Json(expected)},
                           {"className", Json(class_title)},
                           {"sid", Json(sid)},
                           {"studentName", Json(text_of(account["studentName"]))}});
    }

    std::this_thread::sleep_for(std::chrono::milliseconds(150));  // 防止暴力猜密钥
    return make_object({{"ok", Json(false)}, {"error", Json("学生或密钥不正确")}});
}

Json parent_token_info(const std::string& token_in) {
    const std::string token = trim(token_in);
    if (token.empty()) return Json();
    std::lock_guard<std::mutex> guard(g_parent_mutex);
    const auto it = g_parent_tokens.find(token);
    if (it == g_parent_tokens.end()) return Json();
    if (it->second["expires"].as_double(0.0) < epoch_seconds()) {
        g_parent_tokens.erase(it);
        return Json();
    }
    Json out = Json::object();
    out.set("sid", Json(text_of(it->second["sid"])));
    out.set("accountId", Json(text_of(it->second["accountId"])));
    out.set("studentName", Json(text_of(it->second["studentName"])));
    out.set("expires", it->second["expires"]);
    return out;
}

// ===================== 局域网设备授权（lan_devices.json） =====================

std::mutex g_device_mutex;

std::string devices_path() { return fs::data_file("lan_devices.json"); }

Json load_devices() {
    Json data;
    if (!Json::try_parse(fs::read_text(devices_path(), ""), &data, nullptr)) {
        return Json::object();
    }
    return data.is_object() ? data : Json::object();
}

void save_devices(const Json& data) {
    try {
        fs::write_text(devices_path(), data.dump(2));
    } catch (const std::exception& exc) {
        log_warn(std::string("写入设备白名单失败：") + exc.what());
    }
}

Json authorized_devices() {
    std::lock_guard<std::mutex> guard(g_device_mutex);
    const Json data = load_devices();
    Json out = Json::array();
    for (const auto& entry : data.items()) {
        Json item = Json::object();
        item.set("device_id", Json(entry.first));
        if (entry.second.is_object()) {
            for (const auto& field_item : entry.second.items()) {
                item.set(field_item.first, field_item.second);
            }
        }
        out.push_back(item);
    }
    return out;
}

std::string normalize_device_id(const std::string& device_id) {
    return lower_ascii(trim(device_id));
}

bool is_authorized(const std::string& device_id) {
    const std::string key = normalize_device_id(device_id);
    if (key.empty()) return false;
    std::lock_guard<std::mutex> guard(g_device_mutex);
    return load_devices().contains(key);
}

void touch_device(const std::string& device_id) {
    const std::string key = normalize_device_id(device_id);
    if (key.empty()) return;
    std::lock_guard<std::mutex> guard(g_device_mutex);
    Json data = load_devices();
    if (!data.contains(key)) return;
    Json item = data[key].is_object() ? data[key] : Json::object();
    item.set("last_seen", Json(now_text()));
    data.set(key, item);
    save_devices(data);
}

Json authorize_device(const std::string& device_id, const std::string& name,
                      const std::string& ip) {
    const std::string key = normalize_device_id(device_id);
    const std::string now = now_text();
    Json item;
    {
        std::lock_guard<std::mutex> guard(g_device_mutex);
        Json data = load_devices();
        item = data[key].is_object() ? data[key] : Json::object();
        if (item.empty()) item.set("added_at", Json(now));
        item.set("name", Json(!name.empty() ? name : text_of(field(item, "name", Json("")))));
        item.set("ip", Json(!ip.empty() ? ip : text_of(field(item, "ip", Json("")))));
        item.set("last_seen", Json(now));
        data.set(key, item);
        save_devices(data);
    }
    Json out = Json::object();
    out.set("device_id", Json(key));
    for (const auto& entry : item.items()) out.set(entry.first, entry.second);
    return out;
}

bool remove_device(const std::string& device_id) {
    const std::string key = normalize_device_id(device_id);
    std::lock_guard<std::mutex> guard(g_device_mutex);
    Json data = load_devices();
    if (!data.contains(key)) return false;
    data.remove_key(key);
    save_devices(data);
    return true;
}

Json submit_pair(const std::string& device_id_in, const std::string& name, const std::string& ip) {
    const std::string device_id = normalize_device_id(device_id_in);
    cleanup_pairs();
    std::lock_guard<std::mutex> guard(g_pair_mutex);
    for (const auto& item : g_pairs) {
        if (item.device_id == device_id && item.status == "pending") {
            return make_object({{"id", Json(item.id)}, {"status", Json("pending")}});
        }
    }
    ++g_pair_seq;
    PairItem item;
    item.id = new_request_id(g_pair_seq);
    item.device_id = device_id;
    item.name = name;
    item.ip = ip;
    item.status = "pending";
    item.created = epoch_seconds();
    g_pairs.push_back(item);
    return make_object({{"id", Json(item.id)}, {"status", Json("pending")}});
}

Json pending_pairs() {
    cleanup_pairs();
    std::lock_guard<std::mutex> guard(g_pair_mutex);
    Json out = Json::array();
    for (const auto& item : g_pairs) {
        if (item.status != "pending") continue;
        out.push_back(make_object({{"id", Json(item.id)},
                                   {"device_id", Json(item.device_id)},
                                   {"name", Json(item.name)},
                                   {"ip", Json(item.ip)}}));
    }
    return out;
}

Json pair_status(const std::string& rid) {
    cleanup_pairs();
    std::lock_guard<std::mutex> guard(g_pair_mutex);
    for (const auto& item : g_pairs) {
        if (item.id == rid) {
            return make_object({{"status", Json(item.status)}, {"device_id", Json(item.device_id)}});
        }
    }
    return make_object({{"status", Json("missing")}, {"device_id", Json("")}});
}

bool decide_pair(const std::string& rid, bool approve) {
    cleanup_pairs();
    std::string device_id;
    std::string name;
    std::string ip;
    {
        std::lock_guard<std::mutex> guard(g_pair_mutex);
        bool found = false;
        for (auto& item : g_pairs) {
            if (item.id != rid) continue;
            if (item.status != "pending") return false;
            item.status = approve ? "approved" : "denied";
            device_id = item.device_id;
            name = item.name;
            ip = item.ip;
            found = true;
            break;
        }
        if (!found) return false;
    }
    if (approve) authorize_device(device_id, name, ip);
    return true;
}

Json submit_approval(const std::string& kind, const std::string& title,
                     const std::string& detail) {
    cleanup_approvals();
    std::lock_guard<std::mutex> guard(g_approval_mutex);
    ++g_approval_seq;
    ApprovalItem item;
    item.id = new_request_id(g_approval_seq);
    item.kind = kind;
    item.title = title;
    item.detail = detail;
    item.status = "pending";
    item.created = epoch_seconds();
    g_approvals.push_back(item);
    return make_object({{"id", Json(item.id)},
                        {"expires_in", Json(static_cast<long long>(kApprovalTtl))}});
}

bool decide_approval(const std::string& rid, bool approve) {
    cleanup_approvals();
    std::lock_guard<std::mutex> guard(g_approval_mutex);
    for (auto& item : g_approvals) {
        if (item.id != rid) continue;
        if (item.status != "pending") return false;
        item.status = approve ? "approved" : "rejected";
        return true;
    }
    return false;
}

std::string approval_status(const std::string& rid) {
    cleanup_approvals();
    std::lock_guard<std::mutex> guard(g_approval_mutex);
    for (const auto& item : g_approvals) {
        if (item.id == rid) return item.status;
    }
    return "missing";
}

// ===================== 快照 =====================

Json snapshot();

Json parent_students(const std::string& class_id) {
    ensure_parent_loaded();
    std::string expected;
    {
        std::lock_guard<std::mutex> guard(g_parent_mutex);
        expected = upper_ascii(text_of(g_parent_class["classId"]));
    }
    Json out = Json::array();
    if (expected.empty() || upper_ascii(trim(class_id)) != expected) return out;
    const Json rows = student_rows(class_name());
    for (const Json& row : rows.elements()) {
        out.push_back(make_object({{"sid", row["sid"]}, {"name", row["name"]}}));
    }
    return out;
}

Json parent_snapshot(const std::string& sid) {
    const Json full = snapshot();
    const std::string cls = text_of(full["class_name"]);
    const Json students = full["students"];
    Json me;
    for (const Json& student : students.elements()) {
        if (text_of(student["sid"]) == sid) {
            me = student;
            break;
        }
    }
    if (me.is_null()) {
        me = make_object({{"sid", Json(sid)},
                          {"name", Json("")},
                          {"group", Json("")},
                          {"total", Json(0)}});
    }
    const std::string name = text_of(me["name"]);
    const std::string group = text_of(me["group"]);

    std::vector<Json> ranked;
    for (const Json& item : full["groups"].elements()) ranked.push_back(item);
    std::stable_sort(ranked.begin(), ranked.end(), [](const Json& a, const Json& b) {
        return a["total"].as_double(0.0) > b["total"].as_double(0.0);
    });

    long long group_rank = 0;
    Json own_group;
    for (std::size_t i = 0; i < ranked.size(); ++i) {
        const Json& item = ranked[i];
        if (text_of(item["name"]) != group) continue;
        group_rank = static_cast<long long>(i) + 1;
        own_group = make_object({{"name", field(item, "name", Json(""))},
                                 {"total", field(item, "total", Json(0))},
                                 {"rank", Json(group_rank)},
                                 {"leader", field(item, "leader", Json(""))},
                                 {"members", field(item, "members", Json::array())},
                                 {"records", field(item, "records", Json::array())}});
    }

    // 隐私：其他小组的积分、组长和排名一律不下发，只保留自己小组
    Json group_rows = Json::array();
    if (own_group.is_object()) {
        group_rows.push_back(make_object({{"name", own_group["name"]},
                                          {"total", own_group["total"]},
                                          {"rank", own_group["rank"]},
                                          {"leader", own_group["leader"]}}));
    }

    const Json hygiene = full["hygiene"];
    std::vector<Json> hygiene_records;
    for (const Json& rec : hygiene["records"].elements()) {
        const bool same_group = text_of(rec["group"]) == group;
        const bool me_record = !name.empty() && text_of(rec["member"]) == name;
        if (same_group || me_record) hygiene_records.push_back(rec);
    }

    std::vector<std::pair<std::string, long long>> by_reason;
    long long total_deduct = 0;
    for (const Json& rec : hygiene_records) {
        const std::string reason = truthy(rec["reason"]) ? text_of(rec["reason"]) : "未填写";
        total_deduct += static_cast<long long>(std::fabs(rec["score"].as_double(0.0)));
        bool found = false;
        for (auto& item : by_reason) {
            if (item.first == reason) {
                ++item.second;
                found = true;
                break;
            }
        }
        if (!found) by_reason.emplace_back(reason, 1);
    }
    std::stable_sort(by_reason.begin(), by_reason.end(),
                     [](const std::pair<std::string, long long>& a,
                        const std::pair<std::string, long long>& b) {
                         return a.second > b.second;
                     });
    Json reason_list = Json::array();
    for (const auto& item : by_reason) {
        Json pair_value = Json::array();
        pair_value.push_back(Json(item.first));
        pair_value.push_back(Json(item.second));
        reason_list.push_back(pair_value);
    }

    std::vector<std::pair<std::string, long long>> hygiene_pairs;
    for (const Json& pair_value : hygiene["by_group"].elements()) {
        if (!pair_value.is_array() || pair_value.size() < 2) continue;
        hygiene_pairs.emplace_back(text_of(pair_value[0]), pair_value[1].as_int(0));
    }
    // 卫生排名：扣分从少到多，第 1 名扣分最少
    std::stable_sort(hygiene_pairs.begin(), hygiene_pairs.end(),
                     [](const std::pair<std::string, long long>& a,
                        const std::pair<std::string, long long>& b) {
                         return a.second < b.second;
                     });
    long long hygiene_rank = 0;
    for (std::size_t i = 0; i < hygiene_pairs.size(); ++i) {
        if (hygiene_pairs[i].first == group) {
            hygiene_rank = static_cast<long long>(i) + 1;
            break;
        }
    }
    Json hygiene_by_group = Json::array();
    for (const auto& item : hygiene_pairs) {
        if (item.first != group) continue;
        Json pair_value = Json::array();
        pair_value.push_back(Json(item.first));
        pair_value.push_back(Json(item.second));
        hygiene_by_group.push_back(pair_value);
    }

    Json my_records = Json::array();
    if (own_group.is_object() && !name.empty()) {
        for (const Json& rec : own_group["records"].elements()) {
            if (text_of(rec["member"]) != name) continue;
            my_records.push_back(rec);
            if (my_records.size() >= 60) break;
        }
    }

    Json hygiene_out = Json::object();
    hygiene_out.set("total_records", Json(static_cast<long long>(hygiene_records.size())));
    hygiene_out.set("total_deduct", Json(total_deduct));
    hygiene_out.set("by_group", hygiene_by_group);
    hygiene_out.set("group_rank", Json(hygiene_rank));
    hygiene_out.set("by_reason", reason_list);
    Json kept_records = Json::array();
    for (std::size_t i = 0; i < hygiene_records.size() && i < 100; ++i) {
        kept_records.push_back(hygiene_records[i]);
    }
    hygiene_out.set("records", kept_records);

    Json student = Json::object();
    student.set("sid", Json(sid));
    student.set("name", Json(name));
    student.set("group", Json(group));
    student.set("group_rank", Json(group_rank));
    student.set("total", field(me, "total", Json(0)));
    student.set("records", my_records);

    Json out = Json::object();
    out.set("type", Json("snapshot"));
    out.set("app", Json("class-schedule"));
    out.set("parent_view", Json(true));
    out.set("version", field(full, "version", Json("")));
    out.set("class_name", Json(cls));
    out.set("server_time", field(full, "server_time", Json("")));
    out.set("epoch_ms", field(full, "epoch_ms", Json(0)));
    out.set("state", field(full, "state", Json::object()));
    out.set("reset_hint", field(full, "reset_hint", Json("")));
    out.set("periods", field(full, "periods", Json::array()));
    out.set("extra_slots", field(full, "extra_slots", Json::array()));
    out.set("schedule", field(full, "schedule", Json::array()));
    out.set("extra_schedule", field(full, "extra_schedule", Json::array()));
    out.set("student", student);
    out.set("groups", group_rows);
    out.set("group", own_group.is_object() ? own_group : Json());
    out.set("hygiene", hygiene_out);
    out.set("homework", Json::object());
    return out;
}

Json snapshot() {
    const std::tm now = local_now_tm();
    const std::string cls = class_name();
    const Json current = current_period();
    const Json schedule = schedule_view();

    Json homework;
    if (!try_dispatch("store.homework.snapshot_view", Json::object(), &homework) ||
        !homework.is_object()) {
        homework = Json::object();
    }

    Json out = Json::object();
    out.set("type", Json("snapshot"));
    out.set("app", Json("class-schedule"));
    out.set("version", Json(version_text()));
    out.set("class_name", Json(cls));
    out.set("server_time", Json(format_tm(now, "%Y-%m-%d %H:%M:%S")));
    out.set("epoch_ms", Json(epoch_millis()));
    out.set("state", state_view(current));
    out.set("reset_hint", Json(next_reset_text(now)));
    out.set("periods", schedule["periods"]);
    out.set("extra_slots", schedule["extra_slots"]);
    out.set("schedule", schedule["schedule"]);
    out.set("extra_schedule", schedule["extra_schedule"]);
    out.set("students", student_rows(cls));
    out.set("groups", group_scores(cls));
    out.set("hygiene", hygiene_view(cls));
    out.set("approvals", pending_approvals());
    out.set("homework", homework);
    return out;
}

// ===================== socket 基础 =====================

#ifdef _WIN32
using socket_t = SOCKET;
using socklen_type = int;
constexpr socket_t kInvalidSocket = INVALID_SOCKET;
#else
using socket_t = int;
using socklen_type = socklen_t;
constexpr socket_t kInvalidSocket = -1;
#endif

void ensure_sockets() {
#ifdef _WIN32
    static std::once_flag flag;
    std::call_once(flag, []() {
        WSADATA data;
        ::WSAStartup(MAKEWORD(2, 2), &data);
    });
#endif
}

int last_socket_error() {
#ifdef _WIN32
    return ::WSAGetLastError();
#else
    return errno;
#endif
}

std::string socket_error_text(int code) {
#ifdef _WIN32
    return "Winsock 错误 " + std::to_string(code);
#else
    return std::string(std::strerror(code));
#endif
}

void close_socket(socket_t sock) {
    if (sock == kInvalidSocket) return;
#ifdef _WIN32
    ::closesocket(sock);
#else
    ::close(sock);
#endif
}

// 只 shutdown 不 close：真正释放由持有连接的线程负责，避免句柄被关闭两次
void shutdown_socket(socket_t sock) {
    if (sock == kInvalidSocket) return;
#ifdef _WIN32
    ::shutdown(sock, SD_BOTH);
#else
    ::shutdown(sock, SHUT_RDWR);
#endif
}

bool send_all(socket_t sock, const std::string& data) {
    std::size_t sent = 0;
    while (sent < data.size()) {
        const std::size_t rest = data.size() - sent;
        const int chunk = static_cast<int>(rest > 65536 ? 65536 : rest);
#ifdef _WIN32
        const int result = ::send(sock, data.data() + sent, chunk, 0);
#else
        const ssize_t result = ::send(sock, data.data() + sent, static_cast<std::size_t>(chunk),
                                      MSG_NOSIGNAL);
#endif
        if (result <= 0) return false;
        sent += static_cast<std::size_t>(result);
    }
    return true;
}

std::string host_name() {
    ensure_sockets();
    char buffer[256] = {0};
    if (::gethostname(buffer, sizeof(buffer) - 1) != 0) return "PC";
    const std::string text(buffer);
    return text.empty() ? "PC" : text;
}

std::string lan_ip() {
    ensure_sockets();
    socket_t sock = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (sock != kInvalidSocket) {
        sockaddr_in target{};
        target.sin_family = AF_INET;
        target.sin_port = htons(80);
        ::inet_pton(AF_INET, "223.5.5.5", &target.sin_addr);
        // UDP connect 只用于选路，不会真的发包
        if (::connect(sock, reinterpret_cast<sockaddr*>(&target), sizeof(target)) == 0) {
            sockaddr_in local{};
            socklen_type length = sizeof(local);
            if (::getsockname(sock, reinterpret_cast<sockaddr*>(&local), &length) == 0) {
                char text[64] = {0};
                ::inet_ntop(AF_INET, &local.sin_addr, text, sizeof(text));
                const std::string ip(text);
                if (!ip.empty() && !starts_with(ip, "127.")) {
                    close_socket(sock);
                    return ip;
                }
            }
        }
        close_socket(sock);
    }

    const std::string name = host_name();
    addrinfo hints{};
    hints.ai_family = AF_INET;
    addrinfo* result = nullptr;
    if (::getaddrinfo(name.c_str(), nullptr, &hints, &result) == 0 && result != nullptr) {
        char text[64] = {0};
        ::inet_ntop(AF_INET, &reinterpret_cast<sockaddr_in*>(result->ai_addr)->sin_addr, text,
                    sizeof(text));
        ::freeaddrinfo(result);
        const std::string ip(text);
        if (!ip.empty() && !starts_with(ip, "127.")) return ip;
    }
    return "127.0.0.1";
}

bool is_loopback_ip(const std::string& ip) {
    if (ip.empty()) return false;
    if (ip == "::1" || ip == "::ffff:127.0.0.1") return true;
    return starts_with(ip, "127.");
}

// ===================== 服务状态 / SSE 订阅者 =====================

struct Subscriber {
    std::mutex mutex;
    std::condition_variable cv;
    std::deque<std::pair<std::string, Json>> queue;
    bool closed = false;
};

std::atomic<bool> g_running{false};
std::mutex g_sub_mutex;
std::vector<std::shared_ptr<Subscriber>> g_subscribers;

std::size_t subscriber_count() {
    std::lock_guard<std::mutex> guard(g_sub_mutex);
    return g_subscribers.size();
}

void publish(const std::string& event, const Json& payload) {
    std::vector<std::shared_ptr<Subscriber>> targets;
    {
        std::lock_guard<std::mutex> guard(g_sub_mutex);
        targets = g_subscribers;
    }
    for (const auto& sub : targets) {
        std::lock_guard<std::mutex> guard(sub->mutex);
        if (sub->closed) continue;
        // 慢客户端直接丢弃最旧的一条，避免拖住其他手机
        while (sub->queue.size() >= kSubscriberQueue) sub->queue.pop_front();
        sub->queue.emplace_back(event, payload);
        sub->cv.notify_all();
    }
}

void unsubscribe(const std::shared_ptr<Subscriber>& sub) {
    std::lock_guard<std::mutex> guard(g_sub_mutex);
    g_subscribers.erase(std::remove(g_subscribers.begin(), g_subscribers.end(), sub),
                        g_subscribers.end());
}

void close_subscribers() {
    std::lock_guard<std::mutex> guard(g_sub_mutex);
    for (const auto& sub : g_subscribers) {
        std::lock_guard<std::mutex> item_guard(sub->mutex);
        sub->closed = true;
        sub->cv.notify_all();
    }
}

std::string sse_message(const std::string& event, const Json& payload) {
    return "event: " + event + "\ndata: " + payload.dump() + "\n\n";
}

// ===================== 变化监听（数据文件 + 课节状态） =====================

std::string fingerprint() {
    const Json info = current_period();
    std::string key = text_of(info["state"]);
    key += '|';
    key += info["current_period"].dump();
    key += '|';
    key += info["next_period"].dump();
    key += info["is_counting"].as_bool(false) ? "|1" : "|0";
    key += info["is_prebell"].as_bool(false) ? "|1" : "|0";
    key += info["disabled"].as_bool(false) ? "|1" : "|0";
    for (const char* name : kWatchedFiles) {
        key += '|';
        key += name;
        key += ':';
        key += std::to_string(fs::mtime_ms(fs::data_file(name)));
    }
    return key;
}

std::mutex g_watch_mutex;
std::condition_variable g_watch_cv;

void watch_loop() {
    std::string last_key;
    double last_push = 0.0;
    while (g_running.load()) {
        try {
            const std::string key = fingerprint();
            const double now = epoch_seconds();
            if (key != last_key || now - last_push >= 60.0) {
                last_key = key;
                publish("snapshot", snapshot());
                last_push = now;
            }
        } catch (const std::exception& exc) {
            log_warn(std::string("LAN 监听循环异常：") + exc.what());
        }
        std::unique_lock<std::mutex> lock(g_watch_mutex);
        g_watch_cv.wait_for(lock, std::chrono::milliseconds(1000),
                            []() { return !g_running.load(); });
    }
}

// ===================== 连接线程管理 =====================

struct ConnSlot {
    std::thread thread;
    std::shared_ptr<std::atomic<bool>> done;
};

std::mutex g_conn_mutex;
std::vector<ConnSlot> g_conns;
std::map<long long, socket_t> g_client_socks;
long long g_next_conn_id = 1;

// ===================== HTTP 响应 =====================

const char* status_text(int code) {
    switch (code) {
        case 200: return "OK";
        case 204: return "No Content";
        case 400: return "Bad Request";
        case 401: return "Unauthorized";
        case 403: return "Forbidden";
        case 404: return "Not Found";
        case 500: return "Internal Server Error";
        case 501: return "Not Implemented";
        default: return "Unknown";
    }
}

std::string http_date() {
    const std::time_t stamp = std::time(nullptr);
    std::tm value{};
#ifdef _WIN32
    gmtime_s(&value, &stamp);
#else
    gmtime_r(&stamp, &value);
#endif
    char buffer[48];
    if (std::strftime(buffer, sizeof(buffer), "%a, %d %b %Y %H:%M:%S GMT", &value) == 0) {
        return std::string();
    }
    return std::string(buffer);
}

bool send_body(socket_t sock, int status, const std::string& content_type,
               const std::string& body, const std::string& extra_headers) {
    std::string head;
    head += "HTTP/1.1 " + std::to_string(status) + " " + status_text(status) + "\r\n";
    head += "Server: ClassScheduleLAN/1.0\r\n";
    const std::string date = http_date();
    if (!date.empty()) head += "Date: " + date + "\r\n";
    if (!content_type.empty()) head += "Content-Type: " + content_type + "\r\n";
    head += "Content-Length: " + std::to_string(body.size()) + "\r\n";
    head += extra_headers;
    head += "Access-Control-Allow-Origin: *\r\n";
    head += "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n";
    head += "Access-Control-Allow-Headers: *\r\n";
    head += "Connection: close\r\n\r\n";
    if (!send_all(sock, head)) return false;
    return body.empty() || send_all(sock, body);
}

bool send_json(socket_t sock, const Json& value, int status = 200) {
    return send_body(sock, status, "application/json; charset=utf-8", value.dump(),
                     "Cache-Control: no-store\r\n");
}

bool send_html(socket_t sock, const std::string& text) {
    return send_body(sock, 200, "text/html; charset=utf-8", text, std::string());
}

Json error_body(const std::string& error) {
    return make_object({{"ok", Json(false)}, {"error", Json(error)}});
}

Json not_found_body(const std::string& path) {
    return make_object({{"ok", Json(false)}, {"error", Json("not found")}, {"path", Json(path)}});
}

// ===================== 请求解析 =====================

struct Request {
    std::string method;
    std::string path;   // 已去掉首尾多余斜杠，根为 "/"
    std::string query;
    std::string client_ip;
    std::map<std::string, std::string> headers;  // 键为小写
    std::string body;

    std::string header(const std::string& name) const {
        const auto it = headers.find(name);
        return it == headers.end() ? std::string() : it->second;
    }
};

class ConnReader {
public:
    explicit ConnReader(socket_t sock) : sock_(sock) {}

    bool read_line(std::string* line) {
        for (;;) {
            const std::size_t pos = buffer_.find('\n');
            if (pos != std::string::npos) {
                *line = buffer_.substr(0, pos);
                buffer_.erase(0, pos + 1);
                if (!line->empty() && line->back() == '\r') line->pop_back();
                return true;
            }
            if (buffer_.size() > kMaxHeaderBytes) return false;
            if (!fill()) return false;
        }
    }

    bool read_exact(std::size_t count, std::string* out) {
        while (buffer_.size() < count) {
            if (!fill()) return false;
        }
        *out = buffer_.substr(0, count);
        buffer_.erase(0, count);
        return true;
    }

private:
    bool fill() {
        char chunk[8192];
#ifdef _WIN32
        const int got = ::recv(sock_, chunk, static_cast<int>(sizeof(chunk)), 0);
#else
        const ssize_t got = ::recv(sock_, chunk, sizeof(chunk), 0);
#endif
        if (got <= 0) return false;
        buffer_.append(chunk, static_cast<std::size_t>(got));
        return true;
    }

    socket_t sock_;
    std::string buffer_;
};

std::string url_decode(const std::string& text) {
    const auto hex_value = [](char ch) -> int {
        if (ch >= '0' && ch <= '9') return ch - '0';
        if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
        if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
        return -1;
    };
    std::string out;
    for (std::size_t i = 0; i < text.size(); ++i) {
        const char ch = text[i];
        if (ch == '+') {
            out.push_back(' ');
            continue;
        }
        if (ch == '%' && i + 2 < text.size()) {
            const int high = hex_value(text[i + 1]);
            const int low = hex_value(text[i + 2]);
            if (high >= 0 && low >= 0) {
                out.push_back(static_cast<char>(high * 16 + low));
                i += 2;
                continue;
            }
        }
        out.push_back(ch);
    }
    return out;
}

// 与 urllib.parse.parse_qs 一致：默认丢弃空值，取同名第一个
std::string query_first(const std::string& query, const std::string& key) {
    std::size_t pos = 0;
    while (pos <= query.size()) {
        const std::size_t amp = query.find('&', pos);
        const std::string pair_text =
            query.substr(pos, amp == std::string::npos ? std::string::npos : amp - pos);
        const std::size_t equal = pair_text.find('=');
        const std::string name =
            url_decode(equal == std::string::npos ? pair_text : pair_text.substr(0, equal));
        const std::string value =
            equal == std::string::npos ? std::string() : url_decode(pair_text.substr(equal + 1));
        if (name == key && !value.empty()) return value;
        if (amp == std::string::npos) break;
        pos = amp + 1;
    }
    return std::string();
}

// ===================== 路由 =====================

// 定义在下方（服务生命周期 / 首页），这里先声明
std::string lan_pc_id();
extern const char kIndexHtml[];

std::string device_id_of(const Request& request) {
    return normalize_device_id(request.header("x-device-id"));
}

bool check_allowance(socket_t sock, const Request& request) {
    if (is_loopback_ip(request.client_ip)) return true;
    const std::string& path = request.path;
    if (path == "/" || path == "/index.html" || path == "/api/ping") return true;
    if (starts_with(path, "/api/pair")) return true;
    // 家长端的凭据是密钥（登录换 token），不占用教师设备白名单
    if (starts_with(path, "/api/parent")) return true;
    const std::string device_id = device_id_of(request);
    if (is_authorized(device_id)) {
        touch_device(device_id);
        return true;
    }
    send_json(sock, make_object({{"ok", Json(false)},
                                 {"error", Json("unauthorized")},
                                 {"hint", Json("请先在手机端输入电脑 ID 完成配对")}}),
              403);
    return false;
}

bool serve_image(socket_t sock, const std::string& name) {
    Json resolved;
    if (!try_dispatch("store.homework.image_path", make_object({{"rel", Json(name)}}), &resolved) ||
        !resolved.is_string()) {
        send_json(sock, error_body("not found"), 404);
        return true;
    }
    std::string body;
    try {
        body = fs::read_bytes(resolved.as_string());
    } catch (const std::exception&) {
        send_json(sock, error_body("read failed"), 500);
        return true;
    }
    const std::string ext = lower_ascii(fs::extension(resolved.as_string()));
    std::string content_type = "application/octet-stream";
    if (ext == ".png") content_type = "image/png";
    else if (ext == ".jpg" || ext == ".jpeg") content_type = "image/jpeg";
    else if (ext == ".gif") content_type = "image/gif";
    else if (ext == ".webp") content_type = "image/webp";
    return send_body(sock, 200, content_type, body, "Cache-Control: max-age=3600\r\n");
}

bool serve_events(socket_t sock, const Request& request) {
    (void)request;
    std::string head;
    head += "HTTP/1.1 200 OK\r\n";
    head += "Server: ClassScheduleLAN/1.0\r\n";
    const std::string date = http_date();
    if (!date.empty()) head += "Date: " + date + "\r\n";
    head += "Content-Type: text/event-stream; charset=utf-8\r\n";
    head += "Cache-Control: no-cache\r\n";
    head += "Connection: keep-alive\r\n";
    head += "X-Accel-Buffering: no\r\n";
    head += "Access-Control-Allow-Origin: *\r\n";
    head += "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n";
    head += "Access-Control-Allow-Headers: *\r\n\r\n";
    if (!send_all(sock, head)) return false;

    auto subscriber = std::make_shared<Subscriber>();
    {
        std::lock_guard<std::mutex> guard(g_sub_mutex);
        g_subscribers.push_back(subscriber);
    }
    // 先发一份全量，之后数据变化 / 状态切换时主动推送
    if (!send_all(sock, sse_message("snapshot", snapshot())) ||
        !send_all(sock, ": connected\n\n")) {
        unsubscribe(subscriber);
        return false;
    }

    while (g_running.load()) {
        std::string chunk;
        {
            std::unique_lock<std::mutex> lock(subscriber->mutex);
            subscriber->cv.wait_for(lock, std::chrono::seconds(kHeartbeatSeconds), [&]() {
                return subscriber->closed || !g_running.load() || !subscriber->queue.empty();
            });
            if (subscriber->closed) break;
            if (!subscriber->queue.empty()) {
                const auto item = subscriber->queue.front();
                subscriber->queue.pop_front();
                chunk = sse_message(item.first, item.second);
            }
        }
        if (chunk.empty()) chunk = ": ping\n\n";
        if (!send_all(sock, chunk)) break;
    }
    unsubscribe(subscriber);
    return true;
}

void handle_get(socket_t sock, const Request& request) {
    if (!check_allowance(sock, request)) return;
    const std::string& path = request.path;

    if (path == "/" || path == "/index.html") {
        send_html(sock, kIndexHtml);
        return;
    }
    if (path == "/api/ping") {
        send_json(sock, make_object({{"ok", Json(true)},
                                     {"app", Json("class-schedule")},
                                     {"version", Json(version_text())},
                                     {"class_name", Json(class_name())},
                                     {"time", Json(now_text())},
                                     {"pair_required", Json(true)},
                                     {"pair", Json("/api/pair")},
                                     {"snapshot", Json("/api/snapshot")},
                                     {"events", Json("/api/events")}}));
        return;
    }
    if (path == "/api/pair/pending") {
        if (!is_loopback_ip(request.client_ip)) {
            send_json(sock, error_body("forbidden"), 403);
        } else {
            Json out = Json::object();
            out.set("ok", Json(true));
            out.set("items", pending_pairs());
            send_json(sock, out);
        }
        return;
    }
    if (path == "/api/pair/status") {
        const std::string rid = query_first(request.query, "id");
        const Json info = pair_status(rid);
        if (!is_loopback_ip(request.client_ip) && text_of(info["device_id"]) != device_id_of(request)) {
            send_json(sock, error_body("forbidden"), 403);
        } else {
            Json out = Json::object();
            out.set("ok", Json(true));
            for (const auto& entry : info.items()) out.set(entry.first, entry.second);
            send_json(sock, out);
        }
        return;
    }
    if (path == "/api/lan/devices") {
        if (!is_loopback_ip(request.client_ip)) {
            send_json(sock, error_body("forbidden"), 403);
        } else {
            send_json(sock, make_object({{"ok", Json(true)},
                                         {"pc_id", Json(lan_pc_id())},
                                         {"items", authorized_devices()}}));
        }
        return;
    }
    if (path == "/api/snapshot") {
        send_json(sock, snapshot());
        return;
    }
    if (path == "/api/parent/class") {
        const Json info = parent_class_info();
        Json out = Json::object();
        out.set("ok", Json(true));
        for (const auto& entry : info.items()) out.set(entry.first, entry.second);
        send_json(sock, out);
        return;
    }
    if (path == "/api/parent/students") {
        const std::string class_id = query_first(request.query, "class_id");
        const Json rows = parent_students(class_id);
        Json out = Json::object();
        out.set("ok", Json(rows.size() != 0));
        out.set("students", rows);
        if (rows.size() == 0) out.set("error", Json("班级 ID 不正确或电脑未同步班级"));
        send_json(sock, out);
        return;
    }
    if (path == "/api/parent/snapshot") {
        const std::string token = query_first(request.query, "token");
        const Json info = parent_token_info(token);
        if (info.is_null()) {
            send_json(sock, error_body("登录已过期，请重新登录"), 401);
        } else {
            send_json(sock, parent_snapshot(text_of(info["sid"])));
        }
        return;
    }
    if (path == "/api/state") {
        const Json view = state_view(current_period());
        Json out = Json::object();
        out.set("type", Json("state"));
        for (const auto& entry : view.items()) out.set(entry.first, entry.second);
        send_json(sock, out);
        return;
    }
    if (path == "/api/schedule") {
        const Json schedule = schedule_view();
        Json out = Json::object();
        out.set("type", Json("schedule"));
        out.set("class_name", Json(class_name()));
        out.set("periods", schedule["periods"]);
        out.set("extra_slots", schedule["extra_slots"]);
        out.set("schedule", schedule["schedule"]);
        out.set("extra_schedule", schedule["extra_schedule"]);
        send_json(sock, out);
        return;
    }
    if (path == "/api/scores") {
        const std::string cls = class_name();
        send_json(sock, make_object({{"type", Json("scores")},
                                     {"class_name", Json(cls)},
                                     {"groups", group_scores(cls)}}));
        return;
    }
    if (path == "/api/hygiene") {
        const std::string cls = class_name();
        const Json hygiene = hygiene_view(cls);
        Json out = Json::object();
        out.set("type", Json("hygiene"));
        out.set("class_name", Json(cls));
        out.set("total_records", hygiene["total_records"]);
        out.set("total_deduct", hygiene["total_deduct"]);
        out.set("by_group", hygiene["by_group"]);
        out.set("by_reason", hygiene["by_reason"]);
        out.set("records", hygiene["records"]);
        send_json(sock, out);
        return;
    }
    if (path == "/api/events") {
        serve_events(sock, request);
        return;
    }
    if (path == "/api/approvals/pending") {
        Json out = Json::object();
        out.set("items", pending_approvals());
        send_json(sock, out);
        return;
    }
    if (path == "/api/homework") {
        const std::string day = query_first(request.query, "date");
        Json items;
        if (!day.empty()) {
            if (!try_dispatch("store.homework.items_for", make_object({{"day", Json(day)}}),
                              &items)) {
                items = Json::array();
            }
        } else if (!try_dispatch("store.homework.today_items", Json::object(), &items)) {
            items = Json::array();
        }
        Json out = Json::object();
        out.set("type", Json("homework"));
        out.set("date", Json(day.empty() ? today_text() : day));
        out.set("items", items);
        send_json(sock, out);
        return;
    }
    if (starts_with(path, "/homework_images/")) {
        serve_image(sock, fs::filename(path));
        return;
    }
    if (path == "/api/approvals/status") {
        const std::string rid = query_first(request.query, "id");
        send_json(sock, make_object({{"id", Json(rid)}, {"status", Json(approval_status(rid))}}));
        return;
    }
    send_json(sock, not_found_body(path), 404);
}

void handle_post(socket_t sock, const Request& request) {
    // 只允许电脑本机发起确认请求，防止同网段他人伪造“重置密钥”弹窗骚扰手机
    if (request.path == "/api/approvals" && !is_loopback_ip(request.client_ip)) {
        send_json(sock, error_body("forbidden"), 403);
        return;
    }
    if (!check_allowance(sock, request)) return;

    Json payload;
    if (!request.body.empty()) {
        if (!Json::try_parse(request.body, &payload, nullptr)) {
            send_json(sock, error_body("bad request"), 400);
            return;
        }
    }
    if (!payload.is_object()) payload = Json::object();

    const std::string& path = request.path;
    if (path == "/api/parent/login") {
        const Json result = parent_login(text_of(payload["class_id"]), text_of(payload["sid"]),
                                         text_of(payload["key"]));
        send_json(sock, result, result["ok"].as_bool(false) ? 200 : 403);
        return;
    }
    if (path == "/api/pair") {
        const std::string device_id = trim(text_of(payload["device_id"]));
        const std::string name = truncate_chars(trim(text_of(payload["name"])), 32);
        const std::string pc_id = trim(text_of(payload["pc_id"]));
        if (device_id.empty()) {
            send_json(sock, error_body("缺少设备 ID"), 400);
        } else if (pc_id.empty()) {
            send_json(sock, error_body("请填写电脑 ID"), 400);
        } else if (lower_ascii(pc_id) != lower_ascii(lan_pc_id())) {
            send_json(sock, error_body("电脑 ID 不正确"), 403);
        } else if (is_authorized(device_id)) {
            send_json(sock, make_object({{"ok", Json(true)}, {"status", Json("approved")}}));
        } else {
            const Json result = submit_pair(device_id, name, request.client_ip);
            Json out = Json::object();
            out.set("ok", Json(true));
            for (const auto& entry : result.items()) out.set(entry.first, entry.second);
            send_json(sock, out);
        }
        return;
    }
    if (path == "/api/pair/decide") {
        if (!is_loopback_ip(request.client_ip)) {
            send_json(sock, error_body("forbidden"), 403);
        } else {
            const bool ok = decide_pair(text_of(payload["id"]), truthy(payload["approve"]));
            send_json(sock, make_object({{"ok", Json(ok)}}), ok ? 200 : 404);
        }
        return;
    }
    if (path == "/api/lan/devices/remove") {
        if (!is_loopback_ip(request.client_ip)) {
            send_json(sock, error_body("forbidden"), 403);
        } else {
            const bool ok = remove_device(text_of(payload["device_id"]));
            send_json(sock, make_object({{"ok", Json(ok)}}), ok ? 200 : 404);
        }
        return;
    }
    if (path == "/api/approvals") {
        const std::string kind = truthy(payload["kind"]) ? text_of(payload["kind"]) : "reset";
        const std::string title = truthy(payload["title"]) ? text_of(payload["title"]) : "重置密钥";
        const Json result = submit_approval(kind, title, text_of(payload["detail"]));
        Json out = Json::object();
        out.set("ok", Json(true));
        for (const auto& entry : result.items()) out.set(entry.first, entry.second);
        send_json(sock, out);
        return;
    }
    if (path == "/api/approvals/decide") {
        const bool ok = decide_approval(text_of(payload["id"]), truthy(payload["approve"]));
        send_json(sock, make_object({{"ok", Json(ok)}}), ok ? 200 : 404);
        return;
    }
    if (path == "/api/homework") {
        const Json images = truthy(payload["images"]) ? payload["images"] : Json::array();
        Json args = Json::object();
        args.set("day", Json(text_of(payload["date"])));
        args.set("subject", Json(text_of(payload["subject"])));
        args.set("content", Json(text_of(payload["content"])));
        args.set("images", images);
        args.set("source", Json("web"));
        args.set("author", Json(truthy(payload["author"]) ? text_of(payload["author"]) : "网页端"));
        Json result;
        if (!try_dispatch("store.homework.add_homework", args, &result) || !result.is_array()) {
            send_json(sock, make_object({{"ok", Json(false)},
                                         {"message", Json("作业模块不可用")},
                                         {"item", Json()}}),
                      400);
            return;
        }
        const bool ok = result[0].as_bool(false);
        if (ok) publish("snapshot", snapshot());
        send_json(sock, make_object({{"ok", Json(ok)},
                                     {"message", result[1]},
                                     {"item", result[2]}}),
                  ok ? 200 : 400);
        return;
    }
    send_json(sock, not_found_body(path), 404);
}

void handle_client(socket_t sock, const std::string& client_ip) {
    ConnReader reader(sock);
    std::string line;
    if (!reader.read_line(&line)) return;

    const std::size_t first_space = line.find(' ');
    if (first_space == std::string::npos) return;
    const std::size_t second_space = line.find(' ', first_space + 1);
    Request request;
    request.method = line.substr(0, first_space);
    const std::string target = line.substr(
        first_space + 1, second_space == std::string::npos ? std::string::npos
                                                          : second_space - first_space - 1);
    request.client_ip = client_ip;

    while (reader.read_line(&line)) {
        if (line.empty()) break;
        const std::size_t colon = line.find(':');
        if (colon == std::string::npos) continue;
        std::string name = lower_ascii(trim(line.substr(0, colon)));
        if (name.empty()) continue;
        request.headers[name] = trim(line.substr(colon + 1));
    }

    const std::size_t question = target.find('?');
    std::string raw_path = question == std::string::npos ? target : target.substr(0, question);
    request.query = question == std::string::npos ? std::string() : target.substr(question + 1);
    while (raw_path.size() > 1 && raw_path.back() == '/') raw_path.pop_back();
    request.path = raw_path.empty() ? "/" : raw_path;

    if (request.method == "POST") {
        const std::string length_text = request.header("content-length");
        long long length = 0;
        if (!length_text.empty()) {
            char* end = nullptr;
            length = std::strtoll(length_text.c_str(), &end, 10);
            if (end == length_text.c_str() || length < 0) {
                send_json(sock, error_body("bad request"), 400);
                return;
            }
        }
        if (length > static_cast<long long>(kMaxBodyBytes)) {
            send_json(sock, error_body("bad request"), 400);
            return;
        }
        if (length > 0 && !reader.read_exact(static_cast<std::size_t>(length), &request.body)) {
            return;
        }
    }

    try {
        if (request.method == "OPTIONS") {
            send_body(sock, 204, std::string(), std::string(), std::string());
        } else if (request.method == "GET") {
            handle_get(sock, request);
        } else if (request.method == "POST") {
            handle_post(sock, request);
        } else {
            send_json(sock, make_object({{"ok", Json(false)},
                                         {"error", Json("unsupported method")},
                                         {"path", Json(request.path)}}),
                      501);
        }
    } catch (const std::exception& exc) {
        send_json(sock, error_body(exc.what()), 500);
    }
}

// ===================== 服务生命周期 =====================

struct ServerState {
    std::mutex mutex;
    socket_t listen_sock = kInvalidSocket;
    std::thread accept_thread;
    std::thread watch_thread;
    int port = kDefaultPort;
};

ServerState g_server;

bool is_running() { return g_running.load(); }

int configured_port() {
    Json data;
    if (!Json::try_parse(fs::read_text(fs::data_file("settings.json"), ""), &data, nullptr) ||
        !data.is_object()) {
        return kDefaultPort;
    }
    const Json& raw = data["lan_port"];
    long long port = kDefaultPort;
    if (raw.is_number()) {
        port = raw.as_int(kDefaultPort);
    } else if (raw.is_string()) {
        char* end = nullptr;
        const std::string text = trim(raw.as_string());
        const long long parsed = std::strtoll(text.c_str(), &end, 10);
        if (text.empty() || end == text.c_str() || *end != '\0') return kDefaultPort;
        port = parsed;
    }
    if (port < 1024 || port > 65535) return kDefaultPort;
    return static_cast<int>(port);
}

std::string base_url() {
    const int port = is_running() ? g_server.port : configured_port();
    return "http://" + lan_ip() + ":" + std::to_string(port);
}

Json status_json() {
    Json out = Json::object();
    out.set("running", Json(is_running()));
    out.set("ip", Json(lan_ip()));
    out.set("port", Json(g_server.port));
    out.set("url", Json(base_url()));
    out.set("clients", Json(static_cast<long long>(subscriber_count())));
    return out;
}

std::string lan_pc_id() {
    Json config;
    if (try_dispatch("net.cloud.config", Json::object(), &config) && config.is_object()) {
        const std::string device_id = trim(text_of(config["device_id"]));
        if (!device_id.empty()) return device_id;
    }
    return "LAN-" + host_name();
}

socket_t create_listener(const std::string& host, int port, int* error_code,
                         std::string* error_text) {
    ensure_sockets();
    socket_t sock = ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock == kInvalidSocket) {
        *error_code = last_socket_error();
        *error_text = socket_error_text(*error_code);
        return kInvalidSocket;
    }
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(static_cast<unsigned short>(port));
    if (host.empty() || host == "0.0.0.0" || host == "*") {
        address.sin_addr.s_addr = htonl(INADDR_ANY);
    } else if (::inet_pton(AF_INET, host.c_str(), &address.sin_addr) != 1) {
        address.sin_addr.s_addr = htonl(INADDR_ANY);
    }
    if (::bind(sock, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0) {
        *error_code = last_socket_error();
        *error_text = socket_error_text(*error_code);
        close_socket(sock);
        return kInvalidSocket;
    }
    if (::listen(sock, SOMAXCONN) != 0) {
        *error_code = last_socket_error();
        *error_text = socket_error_text(*error_code);
        close_socket(sock);
        return kInvalidSocket;
    }
    return sock;
}

void run_connection(socket_t sock, std::string ip, long long id,
                    std::shared_ptr<std::atomic<bool>> done) {
    try {
        handle_client(sock, ip);
    } catch (const std::exception& exc) {
        log_warn(std::string("局域网连接处理异常：") + exc.what());
    }
    {
        std::lock_guard<std::mutex> guard(g_conn_mutex);
        g_client_socks.erase(id);
    }
    shutdown_socket(sock);
    close_socket(sock);
    done->store(true);
}

void start_connection(socket_t client, const std::string& ip) {
    std::lock_guard<std::mutex> guard(g_conn_mutex);
    // 顺手回收已结束的线程对象，避免长期运行不断累积
    for (auto it = g_conns.begin(); it != g_conns.end();) {
        if (it->done->load()) {
            if (it->thread.joinable()) it->thread.join();
            it = g_conns.erase(it);
        } else {
            ++it;
        }
    }
    const long long id = g_next_conn_id++;
    g_client_socks[id] = client;
    auto done = std::make_shared<std::atomic<bool>>(false);
    ConnSlot slot;
    slot.thread = std::thread(run_connection, client, ip, id, done);
    slot.done = done;
    g_conns.push_back(std::move(slot));
}

void accept_loop(socket_t listener) {
    while (g_running.load()) {
        sockaddr_in address{};
        socklen_type length = sizeof(address);
        socket_t client = ::accept(listener, reinterpret_cast<sockaddr*>(&address), &length);
        if (client == kInvalidSocket) {
            if (!g_running.load()) break;
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
            continue;
        }
        if (!g_running.load()) {
            close_socket(client);
            break;
        }
        char ip[64] = {0};
        ::inet_ntop(AF_INET, &address.sin_addr, ip, sizeof(ip));
        start_connection(client, std::string(ip));
    }
}

void stop_connections() {
    {
        std::lock_guard<std::mutex> guard(g_conn_mutex);
        for (const auto& entry : g_client_socks) shutdown_socket(entry.second);
    }
    for (int i = 0; i < 300; ++i) {
        {
            std::lock_guard<std::mutex> guard(g_conn_mutex);
            bool all_done = true;
            for (const auto& slot : g_conns) {
                if (!slot.done->load()) {
                    all_done = false;
                    break;
                }
            }
            if (all_done) break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    std::lock_guard<std::mutex> guard(g_conn_mutex);
    for (auto& slot : g_conns) {
        if (slot.thread.joinable()) slot.thread.join();
    }
    g_conns.clear();
    g_client_socks.clear();
}

void stop() {
    socket_t listener = kInvalidSocket;
    std::thread accept_thread;
    std::thread watch_thread;
    {
        std::lock_guard<std::mutex> guard(g_server.mutex);
        if (g_server.listen_sock == kInvalidSocket) return;
        listener = g_server.listen_sock;
        g_server.listen_sock = kInvalidSocket;
        g_running.store(false);
        accept_thread = std::move(g_server.accept_thread);
        watch_thread = std::move(g_server.watch_thread);
    }

    shutdown_socket(listener);
    close_socket(listener);
    {
        std::lock_guard<std::mutex> lock(g_watch_mutex);
        g_watch_cv.notify_all();
    }
    close_subscribers();
    if (accept_thread.joinable()) accept_thread.join();
    if (watch_thread.joinable()) watch_thread.join();
    stop_connections();
}

Json start(const Json& args) {
    const long long port_arg = arg_int(args, "port", 0);
    const std::string host = arg_string(args, "host", "0.0.0.0");

    std::lock_guard<std::mutex> guard(g_server.mutex);
    if (g_server.listen_sock != kInvalidSocket) {
        Json out = Json::array();
        out.push_back(Json(true));
        out.push_back(Json("局域网服务已启动"));
        out.push_back(Json(base_url()));
        return out;
    }
    const int port = port_arg > 0 ? static_cast<int>(port_arg) : configured_port();
    g_server.port = port;

    int error_code = 0;
    std::string error_text;
    socket_t listener = create_listener(host, port, &error_code, &error_text);
    if (listener == kInvalidSocket) {
        Json out = Json::array();
        out.push_back(Json(false));
#ifdef _WIN32
        const bool in_use = error_code == 10048 || error_code == 48 || error_code == 98;
#else
        const bool in_use = error_code == 98 || error_code == 48 || error_code == 10048;
#endif
        if (in_use) {
            out.push_back(Json("端口 " + std::to_string(port) + " 已被占用（可能后台服务正在提供）"));
        } else {
            out.push_back(Json("启动失败：" + error_text));
        }
        out.push_back(Json(base_url()));
        return out;
    }

    g_server.listen_sock = listener;
    g_running.store(true);
    g_server.accept_thread = std::thread(accept_loop, listener);
    if (!g_server.watch_thread.joinable()) {
        g_server.watch_thread = std::thread(watch_loop);
    }

    Json out = Json::array();
    out.push_back(Json(true));
    out.push_back(Json("局域网服务已启动"));
    out.push_back(Json(base_url()));
    return out;
}

// ===================== 首页 =====================

const char kIndexHtml[] = R"HTML(<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>课程表 · 局域网数据</title>
<style>
body{margin:0;background:#F3F7FD;color:#2C3A52;font-family:"Microsoft YaHei UI",sans-serif;line-height:1.8}
.wrap{max-width:680px;margin:0 auto;padding:36px 22px}
h1{font-size:24px;margin:0 0 6px;color:#2C3A52}
h2{font-size:17px;margin:0 0 12px;color:#2C3A52}
p{color:#5E6E88;font-size:14px}
.card{background:#FFFFFF;border:1px solid #D8E3F2;border-radius:18px;padding:18px 20px;margin-top:18px;box-shadow:0 4px 16px rgba(63,130,232,.08)}
a{color:#3F82E8;text-decoration:none}
code{background:#E8F0FB;border-radius:8px;padding:2px 7px;font-family:Consolas,monospace;font-size:13px;color:#2C3A52}
label{display:block;color:#5E6E88;font-size:13px;margin:10px 0 4px}
input,select,textarea{width:100%;box-sizing:border-box;background:#FFFFFF;color:#2C3A52;border:1px solid #D8E3F2;border-radius:12px;padding:9px 11px;font-size:14px;font-family:inherit}
textarea{min-height:84px;resize:vertical}
button{margin-top:14px;background:#3F82E8;color:#FFFFFF;border:0;border-radius:12px;padding:10px 18px;font-size:15px;font-weight:bold;cursor:pointer}
button:disabled{opacity:.6;cursor:default}
.hint{font-size:12px;color:#94A2B8;margin-top:6px}
.preview{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.preview img{width:84px;height:84px;object-fit:cover;border-radius:12px;border:1px solid #D8E3F2}
.item{border-top:1px solid #E8F0FB;padding:10px 0}
.item:first-child{border-top:0}
.item .sub{color:#3F82E8;font-weight:bold;font-size:14px}
.item .body{font-size:14px;white-space:pre-wrap;word-break:break-word}
.item .imgs{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.item .imgs img{width:64px;height:64px;object-fit:cover;border-radius:10px;border:1px solid #D8E3F2}
.status{font-size:13px;margin-top:10px}
</style></head><body><div class="wrap">
<h1>课程表 · 局域网数据接口</h1>
<p>电脑端服务运行正常。手机和电脑连接同一个 Wi-Fi 后，可直接读取下面的地址。</p>
<div class="card">
<p><a href="/api/snapshot">/api/snapshot</a> · 完整数据（课表、状态、积分、卫生、作业）</p>
<p><a href="/api/state">/api/state</a> · 当前课节与倒计时</p>
<p><a href="/api/schedule">/api/schedule</a> · 本周课表</p>
<p><a href="/api/scores">/api/scores</a> · 小组积分</p>
<p><a href="/api/hygiene">/api/hygiene</a> · 卫生扣分</p>
<p><a href="/api/homework">/api/homework</a> · 今日作业</p>
<p><a href="/api/events">/api/events</a> · SSE 实时推送</p>
<p><a href="/api/approvals/pending">/api/approvals/pending</a> · 待手机确认的重置请求</p>
</div>

<div class="card">
<h2>布置作业</h2>
<label>日期</label>
<input id="date" type="date">
<label>科目</label>
<input id="subject" list="subjects" placeholder="如：数学">
<datalist id="subjects">
<option>语文</option><option>数学</option><option>英语</option><option>生物</option>
<option>历史</option><option>地理</option><option>道法</option><option>音乐</option>
<option>美术</option><option>体育</option><option>信息</option><option>劳动</option>
</datalist>
<label>作业内容</label>
<textarea id="content" placeholder="填写今天的作业（最多 2000 字）"></textarea>
<label>图片（可选，最多 4 张）</label>
<input id="files" type="file" accept="image/*" multiple>
<div class="preview" id="preview"></div>
<button id="submit">布置作业</button>
<div class="status" id="status"></div>
<p class="hint">布置后会自动同步到已绑定的手机，并在晚辅结束后于电脑上弹出展示。</p>
</div>

<div class="card">
<h2>今天的作业</h2>
<div id="todayList"><p>加载中…</p></div>
</div>

<p style="margin-top:18px">提示：手机 App 可先请求 <code>/api/ping</code> 判断电脑是否在线，再订阅 <code>/api/events</code> 接收实时数据。</p>
</div>
<script>
(function(){
  var images = [];
  var dateEl = document.getElementById('date');
  var statusEl = document.getElementById('status');
  var previewEl = document.getElementById('preview');
  var filesEl = document.getElementById('files');
  var btn = document.getElementById('submit');
  var today = new Date();
  var pad = function(n){return (n<10?'0':'')+n;};
  dateEl.value = today.getFullYear()+'-'+pad(today.getMonth()+1)+'-'+pad(today.getDate());

  function renderPreview(){
    previewEl.innerHTML = '';
    images.forEach(function(src){
      var img = document.createElement('img');
      img.src = src;
      previewEl.appendChild(img);
    });
  }
  filesEl.addEventListener('change', function(){
    images = [];
    var picked = Array.prototype.slice.call(filesEl.files, 0, 4);
    var pending = picked.length;
    if (!pending) { renderPreview(); return; }
    picked.forEach(function(file){
      var reader = new FileReader();
      reader.onload = function(){
        images.push(String(reader.result || ''));
        pending -= 1;
        if (pending === 0) renderPreview();
      };
      reader.onerror = function(){ pending -= 1; if (pending === 0) renderPreview(); };
      reader.readAsDataURL(file);
    });
  });

  function esc(text){
    return String(text == null ? '' : text).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }

  function loadToday(){
    fetch('/api/homework').then(function(r){ return r.json(); }).then(function(data){
      var box = document.getElementById('todayList');
      var items = data.items || [];
      if (!items.length) { box.innerHTML = '<p>今天还没有布置作业。</p>'; return; }
      box.innerHTML = items.map(function(it){
        var imgs = (it.images || []).map(function(src){
          return '<img src="/'+esc(src)+'">';
        }).join('');
        return '<div class="item"><div class="sub">'+esc(it.subject||'作业')+'</div>'+
          '<div class="body">'+esc(it.content||'')+'</div>'+
          (imgs ? '<div class="imgs">'+imgs+'</div>' : '')+'</div>';
      }).join('');
    }).catch(function(){ document.getElementById('todayList').innerHTML = '<p>读取失败。</p>'; });
  }

  btn.addEventListener('click', function(){
    var subject = document.getElementById('subject').value.trim();
    var content = document.getElementById('content').value.trim();
    if (!content && images.length === 0) { statusEl.textContent = '请填写作业内容或选择图片'; return; }
    btn.disabled = true;
    statusEl.textContent = '正在提交…';
    fetch('/api/homework', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({
        date: dateEl.value,
        subject: subject,
        content: content,
        images: images,
        author: '网页端'
      })
    }).then(function(r){ return r.json(); }).then(function(data){
      btn.disabled = false;
      if (data.ok) {
        statusEl.textContent = '✓ 已布置';
        document.getElementById('content').value = '';
        filesEl.value = '';
        images = [];
        renderPreview();
        loadToday();
      } else {
        statusEl.textContent = '✗ ' + (data.message || '提交失败');
      }
    }).catch(function(err){
      btn.disabled = false;
      statusEl.textContent = '✗ 提交失败：' + err;
    });
  });

  loadToday();
})();
</script>
</body></html>)HTML";

}  // namespace

// ===================== 动作注册 =====================

void register_net_lan() {
    register_action("net.lan.start", [](const Json& args) { return start(args); });
    register_action("net.lan.stop", [](const Json&) {
        stop();
        return Json();
    });
    register_action("net.lan.status", [](const Json&) { return status_json(); });
    register_action("net.lan.snapshot", [](const Json&) { return snapshot(); });

    register_action("net.lan.set_parent_context", [](const Json& args) {
        set_parent_context(arg_string(args, "class_id", ""), arg_string(args, "class_name", ""),
                           field(args, "accounts", Json::array()));
        return Json();
    });
    register_action("net.lan.parent_class_info", [](const Json&) { return parent_class_info(); });
    register_action("net.lan.class_name", [](const Json&) { return Json(class_name()); });
    register_action("net.lan.roster_rows", [](const Json&) { return student_rows(class_name()); });
    register_action("net.lan.parent_students", [](const Json& args) {
        return parent_students(arg_string(args, "class_id", ""));
    });
    register_action("net.lan.parent_login", [](const Json& args) {
        return parent_login(arg_string(args, "class_id", ""), arg_string(args, "sid", ""),
                            arg_string(args, "key", ""));
    });
    register_action("net.lan.parent_token_info", [](const Json& args) {
        return parent_token_info(arg_string(args, "token", ""));
    });
    register_action("net.lan.parent_snapshot", [](const Json& args) {
        return parent_snapshot(arg_string(args, "sid", ""));
    });

    register_action("net.lan.lan_pc_id", [](const Json&) { return Json(lan_pc_id()); });
    register_action("net.lan.authorized_devices", [](const Json&) { return authorized_devices(); });
    register_action("net.lan.is_authorized", [](const Json& args) {
        return Json(is_authorized(arg_string(args, "device_id", "")));
    });
    register_action("net.lan.touch_device", [](const Json& args) {
        touch_device(arg_string(args, "device_id", ""));
        return Json();
    });
    register_action("net.lan.authorize_device", [](const Json& args) {
        return authorize_device(arg_string(args, "device_id", ""), arg_string(args, "name", ""),
                                arg_string(args, "ip", ""));
    });
    register_action("net.lan.remove_device", [](const Json& args) {
        return Json(remove_device(arg_string(args, "device_id", "")));
    });

    register_action("net.lan.submit_pair", [](const Json& args) {
        return submit_pair(arg_string(args, "device_id", ""), arg_string(args, "name", ""),
                           arg_string(args, "ip", ""));
    });
    register_action("net.lan.pending_pairs", [](const Json&) { return pending_pairs(); });
    register_action("net.lan.pair_status", [](const Json& args) {
        return pair_status(arg_string(args, "rid", arg_string(args, "id", "")));
    });
    register_action("net.lan.decide_pair", [](const Json& args) {
        return Json(decide_pair(arg_string(args, "rid", arg_string(args, "id", "")),
                                arg_bool(args, "approve", false)));
    });

    register_action("net.lan.submit_approval", [](const Json& args) {
        return submit_approval(arg_string(args, "kind", "reset"), arg_string(args, "title", "重置密钥"),
                               arg_string(args, "detail", ""));
    });
    register_action("net.lan.pending_approvals", [](const Json&) { return pending_approvals(); });
    register_action("net.lan.decide_approval", [](const Json& args) {
        return Json(decide_approval(arg_string(args, "rid", arg_string(args, "id", "")),
                                    arg_bool(args, "approve", false)));
    });
    register_action("net.lan.approval_status", [](const Json& args) {
        return Json(approval_status(arg_string(args, "rid", arg_string(args, "id", ""))));
    });

    register_action("net.lan.configured_port", [](const Json&) { return Json(configured_port()); });
    register_action("net.lan.lan_ip", [](const Json&) { return Json(lan_ip()); });
    register_action("net.lan.base_url", [](const Json&) { return Json(base_url()); });
}

}  // namespace tt
