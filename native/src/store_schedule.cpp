// 课程表数据层：时间表 / 课表 / 调课 / 禁用时间段 / 课节判断。
// 对应 store/schedule_core.py；数据文件与 Python 版逐字兼容。
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <map>
#include <string>
#include <vector>

#include "tt/api.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"

namespace tt {
namespace {

// ---------- 时间：日期用「1970-01-01 起的第几天」，时刻用当天秒数 ----------
struct Dt {
    long long day = 0;
    int sec = 0;
};

bool operator==(const Dt& a, const Dt& b) { return a.day == b.day && a.sec == b.sec; }
bool operator!=(const Dt& a, const Dt& b) { return !(a == b); }
bool operator<(const Dt& a, const Dt& b) {
    if (a.day != b.day) return a.day < b.day;
    return a.sec < b.sec;
}
bool operator<=(const Dt& a, const Dt& b) { return !(b < a); }
bool operator>(const Dt& a, const Dt& b) { return b < a; }

long long days_from_civil(int y, unsigned m, unsigned d) {
    y -= m <= 2;
    const long long era = (y >= 0 ? y : y - 399) / 400;
    const unsigned yoe = static_cast<unsigned>(y - era * 400);
    const unsigned doy = (153u * (m + (m > 2 ? -3u : 9u)) + 2u) / 5u + d - 1u;
    const unsigned doe = yoe * 365u + yoe / 4u - yoe / 100u + doy;
    return era * 146097 + static_cast<long long>(doe) - 719468;
}

void civil_from_days(long long z, int* y, unsigned* m, unsigned* d) {
    z += 719468;
    const long long era = (z >= 0 ? z : z - 146096) / 146097;
    const unsigned doe = static_cast<unsigned>(z - era * 146097);
    const unsigned yoe = (doe - doe / 1460u + doe / 36524u - doe / 146096u) / 365u;
    int year = static_cast<int>(yoe) + static_cast<int>(era) * 400;
    const unsigned doy = doe - (365u * yoe + yoe / 4u - yoe / 100u);
    const unsigned mp = (5u * doy + 2u) / 153u;
    *d = doy - (153u * mp + 2u) / 5u + 1u;
    *m = mp + (mp < 10u ? 3u : static_cast<unsigned>(-9));
    *y = year + (*m <= 2u ? 1 : 0);
}

Dt add_seconds(Dt t, long long delta) {
    long long total = static_cast<long long>(t.sec) + delta;
    long long day = t.day;
    while (total < 0) {
        total += 86400;
        --day;
    }
    while (total >= 86400) {
        total -= 86400;
        ++day;
    }
    t.day = day;
    t.sec = static_cast<int>(total);
    return t;
}

Dt add_minutes(Dt t, int minutes) { return add_seconds(t, static_cast<long long>(minutes) * 60); }

// Python 的 datetime.weekday()：周一为 0
int weekday_of(const Dt& t) {
    long long mod = t.day % 7;
    if (mod < 0) mod += 7;
    return static_cast<int>((mod + 3) % 7);
}

Dt local_now() {
    std::time_t stamp = std::time(nullptr);
    std::tm tm_value{};
#ifdef _WIN32
    localtime_s(&tm_value, &stamp);
#else
    localtime_r(&stamp, &tm_value);
#endif
    Dt out;
    out.day = days_from_civil(tm_value.tm_year + 1900, static_cast<unsigned>(tm_value.tm_mon + 1),
                              static_cast<unsigned>(tm_value.tm_mday));
    out.sec = tm_value.tm_hour * 3600 + tm_value.tm_min * 60 + tm_value.tm_sec;
    return out;
}

// ---------- 文本辅助 ----------
std::string trim(const std::string& text) {
    const char* kSpace = " \t\r\n\f\v";
    std::size_t begin = text.find_first_not_of(kSpace);
    if (begin == std::string::npos) return "";
    std::size_t end = text.find_last_not_of(kSpace);
    return text.substr(begin, end - begin + 1);
}

bool all_digits(const std::string& text) {
    if (text.empty()) return false;
    for (char ch : text) {
        if (ch < '0' || ch > '9') return false;
    }
    return true;
}

std::vector<std::string> split_char(const std::string& text, char sep) {
    std::vector<std::string> out;
    std::size_t pos = 0;
    while (true) {
        std::size_t next = text.find(sep, pos);
        if (next == std::string::npos) {
            out.push_back(text.substr(pos));
            break;
        }
        out.push_back(text.substr(pos, next - pos));
        pos = next + 1;
    }
    return out;
}

// "%H:%M" → 当天秒数
bool parse_hm(const std::string& text, int* out) {
    std::string value = trim(text);
    std::size_t pos = value.find(':');
    if (pos == std::string::npos) return false;
    std::string hour_text = value.substr(0, pos);
    std::string minute_text = value.substr(pos + 1);
    if (!all_digits(hour_text) || !all_digits(minute_text)) return false;
    if (hour_text.size() > 2 || minute_text.size() > 2) return false;
    int hour = std::stoi(hour_text);
    int minute = std::stoi(minute_text);
    if (hour > 23 || minute > 59) return false;
    *out = hour * 3600 + minute * 60;
    return true;
}

// "YYYY-MM-DDTHH:MM"（也接受空格分隔的带秒写法）→ Dt
bool parse_datetime(const std::string& text, bool require_time, Dt* out) {
    std::string value = trim(text);
    std::string date_part = value;
    std::string time_part;
    std::size_t sp = value.find_first_of(" T");
    if (sp != std::string::npos) {
        date_part = value.substr(0, sp);
        time_part = value.substr(sp + 1);
    }
    std::vector<std::string> date_fields = split_char(date_part, '-');
    if (date_fields.size() != 3) return false;
    if (date_fields[0].size() != 4 || !all_digits(date_fields[0])) return false;
    for (int i = 1; i < 3; ++i) {
        if (date_fields[i].empty() || date_fields[i].size() > 2 || !all_digits(date_fields[i])) {
            return false;
        }
    }
    int year = std::stoi(date_fields[0]);
    unsigned month = static_cast<unsigned>(std::stoul(date_fields[1]));
    unsigned day = static_cast<unsigned>(std::stoul(date_fields[2]));
    if (month < 1 || month > 12 || day < 1 || day > 31) return false;

    int seconds = 0;
    if (time_part.empty()) {
        if (require_time) return false;
    } else {
        std::vector<std::string> time_fields = split_char(time_part, ':');
        if (time_fields.size() < 2 || time_fields.size() > 3) return false;
        int parts[3] = {0, 0, 0};
        for (std::size_t i = 0; i < time_fields.size(); ++i) {
            if (!all_digits(time_fields[i]) || time_fields[i].size() > 2) return false;
            parts[i] = std::stoi(time_fields[i]);
        }
        if (parts[0] > 23 || parts[1] > 59 || parts[2] > 59) return false;
        seconds = parts[0] * 3600 + parts[1] * 60 + parts[2];
    }

    out->day = days_from_civil(year, month, day);
    out->sec = seconds;
    return true;
}

std::string format_hm(int seconds) {
    char buf[16];
    std::snprintf(buf, sizeof(buf), "%02d:%02d", seconds / 3600, (seconds / 60) % 60);
    return std::string(buf);
}

std::string format_datetime(const Dt& t, bool with_seconds) {
    int year = 0;
    unsigned month = 0;
    unsigned day = 0;
    civil_from_days(t.day, &year, &month, &day);
    char buf[32];
    if (with_seconds) {
        std::snprintf(buf, sizeof(buf), "%04d-%02u-%02u %02d:%02d:%02d", year, month, day,
                      t.sec / 3600, (t.sec / 60) % 60, t.sec % 60);
    } else {
        std::snprintf(buf, sizeof(buf), "%04d-%02u-%02uT%02d:%02d", year, month, day,
                      t.sec / 3600, (t.sec / 60) % 60);
    }
    return std::string(buf);
}

// ---------- JSON 辅助 ----------
Json load_json_file(const std::string& path, Json fallback) {
    if (!fs::exists(path)) return fallback;
    std::string text = fs::read_text(path, "");
    Json parsed;
    if (!Json::try_parse(text, &parsed, nullptr)) return fallback;
    return parsed;
}

void save_json_file(const std::string& path, const Json& data) {
    fs::write_text(path, data.dump(2));
}

std::string overrides_path() { return fs::data_file("overrides.json"); }
std::string disabled_path() { return fs::data_file("disabled_ranges.json"); }
std::string timetable_path() { return fs::data_file("timetable_config.json"); }

// 近似 Python 的 str()：数字/布尔取 JSON 文本，null 用调用方给的文本
std::string py_str(const Json& value, const std::string& null_text) {
    return value.as_string(null_text);
}

// 近似 Python 的 int()：bool / 整数 / 数字串可转换，其它失败
bool to_int(const Json& value, long long* out) {
    if (value.is_bool()) {
        *out = value.as_bool() ? 1 : 0;
        return true;
    }
    if (value.is_number()) {
        *out = value.as_int();
        return true;
    }
    if (value.is_string()) {
        std::string text = trim(value.as_string());
        if (text.empty()) return false;
        char* end = nullptr;
        long long parsed = std::strtoll(text.c_str(), &end, 10);
        if (!end || end == text.c_str() || *end != '\0') return false;
        *out = parsed;
        return true;
    }
    return false;
}

bool truthy(const Json& value) {
    switch (value.type()) {
        case Json::Type::Null: return false;
        case Json::Type::Bool: return value.as_bool();
        case Json::Type::Number: return value.as_double() != 0.0;
        case Json::Type::String: return !value.as_string().empty();
        case Json::Type::Array: return !value.elements().empty();
        case Json::Type::Object: return !value.items().empty();
    }
    return false;
}

int clamp_minutes(long long value) {
    if (value < 0) return 0;
    if (value > 30) return 30;
    return static_cast<int>(value);
}

// ---------- 时间块 / 课表结构 ----------
struct Prebell {
    bool enabled = true;
    int ahead_minutes = 2;
    int countdown_lead_minutes = 2;
};

struct Block {
    int id = 0;
    std::string name;
    int start = 0;  // 当天秒数
    int end = 0;
    Prebell prebell;
};

const std::vector<Block>& base_blocks() {
    struct DefaultTime {
        int id;
        const char* name;
        int h1, m1, h2, m2;
    };
    static const DefaultTime kTimes[] = {
        {1, "第1节", 8, 0, 8, 45},   {2, "第2节", 9, 0, 9, 45},
        {3, "第3节", 10, 15, 11, 0}, {4, "第4节", 11, 10, 11, 50},
        {5, "午间小练", 12, 25, 12, 50}, {6, "第5节", 13, 45, 14, 30},
        {7, "第6节", 14, 45, 15, 30}, {8, "第7节", 15, 45, 16, 30},
        {9, "晚辅", 17, 10, 18, 10},
    };
    static const std::vector<Block> kBase = [] {
        std::vector<Block> out;
        for (const DefaultTime& item : kTimes) {
            Block block;
            block.id = item.id;
            block.name = item.name;
            block.start = item.h1 * 3600 + item.m1 * 60;
            block.end = item.h2 * 3600 + item.m2 * 60;
            out.push_back(block);
        }
        return out;
    }();
    return kBase;
}

const std::map<int, std::map<int, std::string>>& base_schedule() {
    static const std::map<int, std::map<int, std::string>> kBase = {
        {0, {{1, "语文"}, {2, "数学"}, {3, "生物"}, {4, "英语"}, {5, "数学"},
             {6, "体育"}, {7, "道法"}, {8, "地理"}}},
        {1, {{1, "历史"}, {2, "语文"}, {3, "英语"}, {4, "信息"}, {5, "数学"},
             {6, "英语/心理"}, {7, "数学"}, {8, "班会"}}},
        {2, {{1, "数学"}, {2, "英语"}, {3, "音乐"}, {4, "生物"}, {5, "英语"},
             {6, "体育"}, {7, "语文"}, {8, "选修课"}}},
        {3, {{1, "英语"}, {2, "语文"}, {3, "数学"}, {4, "地理"}, {5, "语文"},
             {6, "历史"}, {7, "语文"}, {8, "劳动"}}},
        {4, {{1, "语文"}, {2, "英语"}, {3, "体育"}, {4, "道法"}, {5, "数学"},
             {6, "数学"}, {7, "数学"}, {8, "美术"}}},
    };
    return kBase;
}

// Python 的 `value or fallback`：假值取 fallback，否则转字符串
std::string text_or(const Json& value, const std::string& fallback) {
    if (!truthy(value)) return fallback;
    return py_str(value, fallback);
}

Prebell read_prebell(const Json& raw) {
    Prebell data;
    const Json& custom = raw["prebell"];
    if (custom.is_object()) {
        if (custom.contains("enabled")) data.enabled = truthy(custom["enabled"]);
        long long value = 0;
        if (custom.contains("ahead_minutes") && to_int(custom["ahead_minutes"], &value)) {
            data.ahead_minutes = clamp_minutes(value);
        }
        if (custom.contains("countdown_lead_minutes") &&
            to_int(custom["countdown_lead_minutes"], &value)) {
            data.countdown_lead_minutes = clamp_minutes(value);
        }
    }
    return data;
}

Prebell prebell_of(const Json& item, const Prebell& defaults) {
    Prebell out;
    out.enabled = item.contains("prebell_enabled") ? truthy(item["prebell_enabled"])
                                                   : defaults.enabled;
    long long value = 0;
    if (item.contains("prebell_ahead_minutes") && to_int(item["prebell_ahead_minutes"], &value)) {
        out.ahead_minutes = clamp_minutes(value);
    } else {
        out.ahead_minutes = defaults.ahead_minutes;
    }
    if (item.contains("countdown_lead_minutes") && to_int(item["countdown_lead_minutes"], &value)) {
        out.countdown_lead_minutes = clamp_minutes(value);
    } else {
        out.countdown_lead_minutes = defaults.countdown_lead_minutes;
    }
    return out;
}

void sort_blocks(std::vector<Block>& blocks) {
    std::stable_sort(blocks.begin(), blocks.end(), [](const Block& a, const Block& b) {
        if (a.start != b.start) return a.start < b.start;
        return a.id < b.id;
    });
}

// 校验并规范化时间块：名称非空、时间 HH:MM、开始早于结束、id 唯一
std::vector<Block> clean_blocks(const Json& items, const Prebell& defaults) {
    std::vector<Block> cleaned;
    std::vector<int> seen;
    if (!items.is_array()) return cleaned;
    for (const Json& item : items.elements()) {
        if (!item.is_object()) continue;
        std::string name =
            trim(item.contains("name") ? py_str(item["name"], "None") : std::string());
        long long id_value = 0;
        int block_id = 0;
        if (item.contains("id") && to_int(item["id"], &id_value)) {
            block_id = static_cast<int>(id_value);
        }
        int start = 0;
        int end = 0;
        if (!parse_hm(py_str(item["start"], "None"), &start)) continue;
        if (!parse_hm(py_str(item["end"], "None"), &end)) continue;
        if (name.empty() || start >= end || block_id <= 0) continue;
        if (std::find(seen.begin(), seen.end(), block_id) != seen.end()) continue;
        seen.push_back(block_id);
        Block block;
        block.id = block_id;
        block.name = name;
        block.start = start;
        block.end = end;
        block.prebell = prebell_of(item, defaults);
        cleaned.push_back(block);
    }
    sort_blocks(cleaned);
    return cleaned;
}

struct BlocksResult {
    std::vector<Block> blocks;
    int practice_id = -1;  // -1 表示无（对应 Python 的 None）
    int evening_id = -1;
};

// 旧版 periods / practice / evening 结构 → 统一时间块
BlocksResult legacy_blocks(const Json& raw, const Prebell& defaults) {
    Json items = Json::array();
    int max_id = 0;
    const Json& periods = raw["periods"];
    if (periods.is_object()) {
        for (const auto& entry : periods.items()) {
            if (!entry.second.is_object()) continue;
            long long block_id = 0;
            if (!to_int(Json(entry.first), &block_id)) continue;
            Json item = Json::object();
            item.set("id", Json(block_id));
            item.set("name", Json("第" + std::to_string(block_id) + "节"));
            item.set("start", entry.second["start"]);
            item.set("end", entry.second["end"]);
            max_id = std::max(max_id, static_cast<int>(block_id));
            items.push_back(item);
        }
    }

    int next_id = max_id + 1;
    int practice_id = -1;
    int evening_id = -1;

    const Json& practice = raw["practice"];
    if (practice.is_object()) {
        Json item = Json::object();
        item.set("id", Json(static_cast<long long>(next_id)));
        item.set("name", Json(trim(text_or(practice["name"], "午间小练"))));
        item.set("start", practice["start"]);
        item.set("end", practice["end"]);
        items.push_back(item);
        practice_id = next_id;
        ++next_id;
    }

    const Json& evening = raw["evening"];
    if (evening.is_object()) {
        Json item = Json::object();
        item.set("id", Json(static_cast<long long>(next_id)));
        item.set("name", Json(trim(text_or(evening["name"], "晚辅"))));
        item.set("start", evening["start"]);
        item.set("end", evening["end"]);
        items.push_back(item);
        evening_id = next_id;
    }

    BlocksResult out;
    out.blocks = clean_blocks(items, defaults);
    out.practice_id = practice_id;
    out.evening_id = evening_id;
    return out;
}

// 优先读新版 blocks；缺失时从旧配置迁移
BlocksResult read_blocks(const Json& raw) {
    Prebell defaults = read_prebell(raw);
    BlocksResult out;
    out.blocks = clean_blocks(raw["blocks"], defaults);
    if (!out.blocks.empty()) return out;
    return legacy_blocks(raw, defaults);
}

std::map<int, std::map<int, std::string>> read_schedule(const Json& raw, int practice_id) {
    std::map<int, std::map<int, std::string>> schedule = base_schedule();
    const Json& custom = raw["schedule"];
    if (custom.is_object() && !custom.empty()) {
        std::map<int, std::map<int, std::string>> parsed;
        for (const auto& day_entry : custom.items()) {
            const Json& row = day_entry.second;
            if (!row.is_object()) continue;
            long long day_value = 0;
            if (!to_int(Json(day_entry.first), &day_value)) continue;
            std::map<int, std::string> row_out;
            for (const auto& cell : row.items()) {
                if (!all_digits(cell.first)) continue;
                std::string subject = trim(py_str(cell.second, "None"));
                if (subject.empty()) continue;
                row_out[std::stoi(cell.first)] = subject;
            }
            parsed[static_cast<int>(day_value)] = row_out;
        }
        if (!parsed.empty()) schedule = parsed;
    }

    // 旧版午间小练按「星期 → 科目」存储，迁移到对应时间块
    if (practice_id > 0) {
        const Json& practice = raw["practice"];
        const Json* subjects = practice.is_object() ? practice.find("subjects") : nullptr;
        if (subjects && subjects->is_object()) {
            for (const auto& entry : subjects->items()) {
                long long day_value = 0;
                if (!to_int(Json(entry.first), &day_value)) continue;
                std::string text = trim(py_str(entry.second, "None"));
                if (!text.empty()) {
                    schedule[static_cast<int>(day_value)][practice_id] = text;
                }
            }
        }
    }
    return schedule;
}

// ---------- 生效配置（mtime 缓存，避免轮询反复解析） ----------
struct ConfigState {
    std::vector<Block> blocks;
    std::map<int, std::map<int, std::string>> schedule;
    int school_end = 0;
    int evening_start = 0;
    bool cache_set = false;
    bool cache_missing = false;
    long long cache_mtime = 0;
};

int max_end(const std::vector<Block>& blocks) {
    int value = 0;
    for (const Block& block : blocks) value = std::max(value, block.end);
    return value;
}

int evening_start_of(const std::vector<Block>& blocks, int school_end) {
    for (const Block& block : blocks) {
        if (block.name.find("晚辅") != std::string::npos) return block.start;
    }
    return school_end;
}

ConfigState& state() {
    static ConfigState instance = [] {
        ConfigState fresh;
        fresh.blocks = base_blocks();
        fresh.schedule = base_schedule();
        fresh.school_end = max_end(fresh.blocks);
        fresh.evening_start = evening_start_of(fresh.blocks, fresh.school_end);
        return fresh;
    }();
    return instance;
}

bool apply_config(bool force) {
    ConfigState& st = state();
    const std::string path = timetable_path();
    const bool exists = fs::exists(path);
    const long long mtime = exists ? fs::mtime_ms(path) : 0;
    if (!force && st.cache_set && st.cache_missing == !exists &&
        (!exists || st.cache_mtime == mtime)) {
        return false;
    }
    st.cache_set = true;
    st.cache_missing = !exists;
    st.cache_mtime = mtime;

    Json raw = exists ? load_json_file(path, Json::object()) : Json::object();
    if (!raw.is_object()) raw = Json::object();

    BlocksResult loaded = read_blocks(raw);
    std::vector<Block> blocks = loaded.blocks;
    if (blocks.empty()) blocks = base_blocks();
    st.blocks = blocks;
    st.schedule = read_schedule(raw, loaded.practice_id);
    st.school_end = max_end(blocks);
    st.evening_start = evening_start_of(blocks, st.school_end);
    return true;
}

Json serialize_blocks(const std::vector<Block>& blocks) {
    Json out = Json::array();
    for (const Block& block : blocks) {
        Json item = Json::object();
        item.set("id", Json(block.id));
        item.set("name", Json(block.name));
        item.set("start", Json(format_hm(block.start)));
        item.set("end", Json(format_hm(block.end)));
        item.set("prebell_enabled", Json(block.prebell.enabled));
        item.set("prebell_ahead_minutes", Json(block.prebell.ahead_minutes));
        item.set("countdown_lead_minutes", Json(block.prebell.countdown_lead_minutes));
        out.push_back(item);
    }
    return out;
}

// 星期 → 时间块 id → 科目，键按数值升序输出
Json serialize_schedule(const std::map<int, std::map<int, std::string>>& schedule) {
    Json out = Json::object();
    for (const auto& day_entry : schedule) {
        Json row = Json::object();
        for (const auto& cell : day_entry.second) {
            row.set(std::to_string(cell.first), Json(cell.second));
        }
        out.set(std::to_string(day_entry.first), row);
    }
    return out;
}

bool contains_id(const std::vector<int>& ids, int value) {
    return std::find(ids.begin(), ids.end(), value) != ids.end();
}

Json config_payload() {
    apply_config(false);
    Json out = Json::object();
    out.set("blocks", serialize_blocks(state().blocks));
    out.set("schedule", serialize_schedule(state().schedule));
    return out;
}

Json save_config(const Json& blocks_arg, const Json& schedule_arg) {
    std::vector<Block> cleaned;
    std::vector<int> used;
    int next_id = 1;
    if (blocks_arg.is_array()) {
        for (const Json& item : blocks_arg.elements()) {
            if (!item.is_object()) continue;
            std::string name =
                trim(item.contains("name") ? py_str(item["name"], "None") : std::string());
            if (name.empty()) throw ApiError("bad_args", "时间块名称不能为空");
            int start = 0;
            int end = 0;
            if (!parse_hm(py_str(item["start"], "None"), &start) ||
                !parse_hm(py_str(item["end"], "None"), &end)) {
                throw ApiError("bad_args", "「" + name + "」的时间格式应为 HH:MM");
            }
            if (start >= end) {
                throw ApiError("bad_args", "「" + name + "」的结束时间需晚于开始时间");
            }
            long long id_value = 0;
            int block_id = 0;
            if (item.contains("id") && to_int(item["id"], &id_value)) {
                block_id = static_cast<int>(id_value);
            }
            if (block_id <= 0 || contains_id(used, block_id)) block_id = next_id;
            used.push_back(block_id);
            next_id = std::max(next_id, block_id + 1);
            Block block;
            block.id = block_id;
            block.name = name;
            block.start = start;
            block.end = end;
            block.prebell = prebell_of(item, Prebell());
            cleaned.push_back(block);
        }
    }
    if (cleaned.empty()) throw ApiError("bad_args", "时间表至少需要保留一个时间块");
    sort_blocks(cleaned);

    std::map<int, std::map<int, std::string>> clean_schedule;
    if (schedule_arg.is_object()) {
        for (const auto& day_entry : schedule_arg.items()) {
            if (!day_entry.second.is_object()) continue;
            long long day_value = 0;
            if (!to_int(Json(day_entry.first), &day_value)) continue;
            std::map<int, std::string> row_out;
            for (const auto& cell : day_entry.second.items()) {
                long long period_value = 0;
                if (!to_int(Json(cell.first), &period_value)) continue;
                std::string text = trim(py_str(cell.second, "None"));
                if (text.empty()) continue;
                if (!contains_id(used, static_cast<int>(period_value))) continue;
                row_out[static_cast<int>(period_value)] = text;
            }
            if (!row_out.empty()) clean_schedule[static_cast<int>(day_value)] = row_out;
        }
    }

    Json payload = Json::object();
    payload.set("blocks", serialize_blocks(cleaned));
    payload.set("schedule", serialize_schedule(clean_schedule));
    save_json_file(timetable_path(), payload);

    // 删除时间块后同步清理失效的临时调课，避免残留脏数据
    Json overrides = load_json_file(overrides_path(), Json::object());
    if (overrides.is_object()) {
        Json kept = Json::object();
        for (const auto& entry : overrides.items()) {
            std::size_t dash = entry.first.find('-');
            if (dash == std::string::npos) continue;
            long long day_value = 0;
            long long period_value = 0;
            if (!to_int(Json(entry.first.substr(0, dash)), &day_value)) continue;
            if (!to_int(Json(entry.first.substr(dash + 1)), &period_value)) continue;
            if (!contains_id(used, static_cast<int>(period_value))) continue;
            auto day_row = clean_schedule.find(static_cast<int>(day_value));
            if (day_row == clean_schedule.end()) continue;
            if (day_row->second.find(static_cast<int>(period_value)) == day_row->second.end()) {
                continue;
            }
            kept.set(entry.first, entry.second);
        }
        if (kept.dump() != overrides.dump()) save_json_file(overrides_path(), kept);
    }

    apply_config(true);
    return config_payload();
}

Json reset_config() {
    fs::remove(timetable_path());
    apply_config(true);
    return config_payload();
}

// ---------- 调课（单节课替换） ----------
Json load_overrides() { return load_json_file(overrides_path(), Json::object()); }

void save_overrides(const Json& data) { save_json_file(overrides_path(), data); }

Json get_subject(int day, int period) {
    apply_config(false);
    const auto& schedule = state().schedule;
    auto day_row = schedule.find(day);
    if (day_row == schedule.end()) return Json("");
    auto cell = day_row->second.find(period);
    if (cell == day_row->second.end()) return Json("");
    Json overrides = load_overrides();
    const std::string key = std::to_string(day) + "-" + std::to_string(period);
    if (overrides.is_object()) {
        const Json* found = overrides.find(key);
        if (found) return *found;
    }
    return Json(cell->second);
}

void set_override(int day, int period, const Json& subject) {
    Json overrides = load_overrides();
    if (!overrides.is_object()) overrides = Json::object();
    const std::string key = std::to_string(day) + "-" + std::to_string(period);
    if (truthy(subject)) {
        overrides.set(key, subject);
    } else {
        overrides.remove_key(key);
    }
    save_overrides(overrides);
}

// ---------- 禁用（时间段） ----------
// 持久化结构: [{"start":"2026-11-15T08:00","end":"2026-11-17T17:00","note":"期中考试"}, ...]
const char* kDisabledTimeHint = "时间格式应为 YYYY-MM-DDTHH:MM";

struct DisabledRange {
    Dt start;
    Dt end;
    Json note;
};

std::vector<DisabledRange> load_disabled_ranges() {
    Json raw = load_json_file(disabled_path(), Json::array());
    std::vector<DisabledRange> out;
    if (!raw.is_array()) return out;
    for (const Json& item : raw.elements()) {
        if (!item.is_object()) continue;
        DisabledRange range;
        if (!parse_datetime(py_str(item["start"], "None"), true, &range.start)) continue;
        if (!parse_datetime(py_str(item["end"], "None"), true, &range.end)) continue;
        if (!(range.start < range.end)) continue;
        range.note = item.contains("note") ? item["note"] : Json("");
        out.push_back(range);
    }
    std::stable_sort(out.begin(), out.end(),
                     [](const DisabledRange& a, const DisabledRange& b) { return a.start < b.start; });
    return out;
}

void save_disabled_ranges(const std::vector<DisabledRange>& ranges) {
    Json out = Json::array();
    for (const DisabledRange& range : ranges) {
        Json item = Json::object();
        item.set("start", Json(format_datetime(range.start, false)));
        item.set("end", Json(format_datetime(range.end, false)));
        item.set("note", range.note);
        out.push_back(item);
    }
    save_json_file(disabled_path(), out);
}

bool add_disabled_range(const Dt& start, const Dt& end, const Json& note) {
    if (!(start < end)) return false;
    std::vector<DisabledRange> ranges = load_disabled_ranges();
    DisabledRange fresh;
    fresh.start = start;
    fresh.end = end;
    fresh.note = note;
    ranges.push_back(fresh);
    std::stable_sort(ranges.begin(), ranges.end(),
                     [](const DisabledRange& a, const DisabledRange& b) { return a.start < b.start; });

    // 重叠或相邻的范围合并
    std::vector<DisabledRange> merged;
    merged.push_back(ranges[0]);
    for (std::size_t i = 1; i < ranges.size(); ++i) {
        DisabledRange& last = merged.back();
        const DisabledRange& current = ranges[i];
        if (!(last.end < current.start)) {
            if (last.end < current.end) last.end = current.end;
            if (truthy(current.note) && current.note.dump() != last.note.dump()) {
                if (!truthy(last.note)) last.note = current.note;
            }
        } else {
            merged.push_back(current);
        }
    }
    save_disabled_ranges(merged);
    return true;
}

bool remove_disabled_range(int index) {
    std::vector<DisabledRange> ranges = load_disabled_ranges();
    if (index < 0 || static_cast<std::size_t>(index) >= ranges.size()) return false;
    ranges.erase(ranges.begin() + index);
    save_disabled_ranges(ranges);
    return true;
}

Json get_all_disabled_ranges() {
    Json out = Json::array();
    for (const DisabledRange& range : load_disabled_ranges()) {
        Json item = Json::object();
        item.set("start", Json(format_datetime(range.start, true)));
        item.set("end", Json(format_datetime(range.end, true)));
        item.set("note", range.note);
        out.push_back(item);
    }
    return out;
}

std::pair<bool, Json> check_disabled(const Dt& dt) {
    for (const DisabledRange& range : load_disabled_ranges()) {
        if (range.start <= dt && dt <= range.end) return {true, range.note};
    }
    return {false, Json("")};
}

// ---------- 课节判断 ----------
int day_index_of(const Dt& dt) {
    int wd = weekday_of(dt);
    return wd <= 4 ? wd : -1;
}

struct Slot {
    int key = 0;
    std::string name;
    std::string subject;
    int start = 0;
    int end = 0;
    Prebell prebell;
};

std::vector<Slot> build_slots(int day) {
    apply_config(false);
    std::vector<Slot> slots;
    for (const Block& block : state().blocks) {
        Json subject = get_subject(day, block.id);
        Slot slot;
        slot.key = block.id;
        slot.name = block.name;
        slot.subject = truthy(subject) ? py_str(subject, block.name) : block.name;
        slot.start = block.start;
        slot.end = block.end;
        slot.prebell = block.prebell;
        slots.push_back(slot);
    }
    return slots;
}

Json day_slots(int day) {
    Json out = Json::array();
    for (const Slot& slot : build_slots(day)) {
        Json item = Json::object();
        item.set("key", Json(slot.key));
        item.set("name", Json(slot.name));
        item.set("subject", Json(slot.subject));
        item.set("start", Json(format_hm(slot.start)));
        item.set("end", Json(format_hm(slot.end)));
        item.set("kind", Json("period"));
        item.set("prebell_enabled", Json(slot.prebell.enabled));
        item.set("prebell_ahead_minutes", Json(slot.prebell.ahead_minutes));
        item.set("countdown_lead_minutes", Json(slot.prebell.countdown_lead_minutes));
        out.push_back(item);
    }
    return out;
}

long long seconds_between(const Dt& from, const Dt& to) {
    return (to.day - from.day) * 86400 + static_cast<long long>(to.sec) - from.sec;
}

Json find_current_period(const Dt& dt) {
    apply_config(false);  // 周末 / 禁用分支也要拿到已保存的时间表
    const int day = day_index_of(dt);
    const long long base_day = dt.day;
    const std::pair<bool, Json> disabled = check_disabled(dt);
    const Prebell base = Prebell();

    Json result = Json::object();
    result.set("state", Json(day < 0 ? "weekend" : "after_school"));
    result.set("current_period", Json());
    result.set("current_name", Json(""));
    result.set("current_subject", Json(""));
    result.set("current_start", Json());
    result.set("current_end", Json());
    result.set("next_period", Json());
    result.set("next_name", Json(""));
    result.set("day", Json(day));
    result.set("seconds_to_next", Json(0));
    result.set("next_subject", Json(""));
    result.set("next_start", Json());
    result.set("next_end", Json());
    result.set("is_counting", Json(false));
    result.set("is_prebell", Json(false));
    result.set("seconds_to_prebell", Json(0));
    result.set("prebell_enabled", Json(base.enabled));
    result.set("prebell_ahead_minutes", Json(base.ahead_minutes));
    result.set("countdown_lead_minutes", Json(base.countdown_lead_minutes));
    result.set("disabled", Json(disabled.first));
    result.set("disabled_note", disabled.second);
    result.set("school_end", Json(format_hm(state().school_end)));

    if (disabled.first) {
        result.set("state", Json("disabled"));
        return result;
    }
    if (day < 0) return result;

    std::vector<Slot> slots = build_slots(day);
    for (std::size_t idx = 0; idx < slots.size(); ++idx) {
        const Slot& slot = slots[idx];
        const Dt start_dt{base_day, slot.start};
        const Dt end_dt{base_day, slot.end};

        if (start_dt <= dt && dt < end_dt) {
            result.set("state", Json("in_class"));
            result.set("current_period", Json(slot.key));
            result.set("current_name", Json(slot.name));
            result.set("current_subject", Json(slot.subject));
            result.set("current_start", Json(format_hm(slot.start)));
            result.set("current_end", Json(format_hm(slot.end)));
            if (idx + 1 < slots.size()) {
                const Slot& next = slots[idx + 1];
                result.set("next_period", Json(next.key));
                result.set("next_name", Json(next.name));
                result.set("next_subject", Json(next.subject));
                result.set("next_start", Json(format_datetime(Dt{base_day, next.start}, true)));
                result.set("next_end", Json(format_datetime(Dt{base_day, next.end}, true)));
            }
            break;
        }

        if (dt < start_dt) {
            result.set("state", Json(idx == 0 ? "before_class" : "between_class"));
            result.set("next_period", Json(slot.key));
            result.set("next_name", Json(slot.name));
            result.set("next_start", Json(format_datetime(start_dt, true)));
            result.set("next_end", Json(format_datetime(end_dt, true)));
            result.set("seconds_to_next", Json(seconds_between(dt, start_dt)));
            result.set("next_subject", Json(slot.subject));
            result.set("prebell_enabled", Json(slot.prebell.enabled));
            result.set("prebell_ahead_minutes", Json(slot.prebell.ahead_minutes));
            result.set("countdown_lead_minutes", Json(slot.prebell.countdown_lead_minutes));

            // 关掉该时间块的预备铃时，倒计时直接以正式上课时间为终点
            const int ahead = slot.prebell.enabled ? slot.prebell.ahead_minutes : 0;
            const Dt prebell_time = add_minutes(start_dt, -ahead);
            const Dt countdown_start = add_minutes(prebell_time, -slot.prebell.countdown_lead_minutes);
            result.set("is_counting", Json(countdown_start <= dt && dt < prebell_time));
            result.set("is_prebell",
                       Json(slot.prebell.enabled && prebell_time <= dt && dt < start_dt));
            result.set("seconds_to_prebell", Json(seconds_between(dt, prebell_time)));
            break;
        }
    }
    return result;
}

// 入参 dt / now 可用 "YYYY-MM-DD HH:MM:SS" 覆盖当前时间，便于测试
Dt resolve_now(const Json& args) {
    const Json* value = args.find("dt");
    if (!value) value = args.find("now");
    if (value && !value->is_null()) {
        Dt parsed;
        if (!parse_datetime(py_str(*value, ""), false, &parsed)) {
            throw ApiError("bad_args", "时间格式应为 YYYY-MM-DD HH:MM:SS");
        }
        return parsed;
    }
    return local_now();
}

Dt require_datetime(const Json& args, const char* key) {
    Dt parsed;
    if (!parse_datetime(arg_string(args, key, ""), true, &parsed)) {
        throw ApiError("bad_args", std::string(key) + " " + kDisabledTimeHint);
    }
    return parsed;
}

}  // namespace

void register_store_schedule() {
    register_action("store.schedule.config", [](const Json&) { return config_payload(); });

    register_action("store.schedule.save_config", [](const Json& args) {
        Json blocks = args.contains("blocks") ? args["blocks"] : Json::array();
        Json schedule = args.contains("schedule") ? args["schedule"] : Json::object();
        return save_config(blocks, schedule);
    });

    register_action("store.schedule.reset_config", [](const Json&) { return reset_config(); });

    register_action("store.schedule.get_subject", [](const Json& args) {
        return get_subject(static_cast<int>(arg_int(args, "day")),
                           static_cast<int>(arg_int(args, "period")));
    });

    register_action("store.schedule.set_override", [](const Json& args) {
        const int day = static_cast<int>(arg_int(args, "day"));
        const int period = static_cast<int>(arg_int(args, "period"));
        Json subject = args.contains("subject") ? args["subject"] : Json("");
        set_override(day, period, subject);
        return Json();
    });

    register_action("store.schedule.get_all_overrides", [](const Json&) { return load_overrides(); });

    register_action("store.schedule.add_disabled_range", [](const Json& args) {
        const Dt start = require_datetime(args, "start");
        const Dt end = require_datetime(args, "end");
        Json note = args.contains("note") ? args["note"] : Json("");
        return Json(add_disabled_range(start, end, note));
    });

    register_action("store.schedule.remove_disabled_range", [](const Json& args) {
        return Json(remove_disabled_range(static_cast<int>(arg_int(args, "index"))));
    });

    register_action("store.schedule.get_all_disabled_ranges",
                    [](const Json&) { return get_all_disabled_ranges(); });

    register_action("store.schedule.is_in_disabled_period", [](const Json& args) {
        const std::pair<bool, Json> hit = check_disabled(resolve_now(args));
        Json out = Json::array();
        out.push_back(Json(hit.first));
        out.push_back(hit.second);
        return out;
    });

    register_action("store.schedule.day_slots", [](const Json& args) {
        return day_slots(static_cast<int>(arg_int(args, "day")));
    });

    register_action("store.schedule.find_current_period",
                    [](const Json& args) { return find_current_period(resolve_now(args)); });

    register_action("store.schedule.reload_config",
                    [](const Json&) { return Json(apply_config(true)); });

    register_action("store.schedule.get_day_index",
                    [](const Json& args) { return Json(day_index_of(resolve_now(args))); });
}

}  // namespace tt
