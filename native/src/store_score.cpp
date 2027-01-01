// 积分 / 卫生的数据与统计层（对应 store/score_records.py）。
// 只做文件读写、统计与记录写入；XLSX 归档、定时重置、设置项在其它模块。
#include "tt/api.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

namespace tt {
namespace {

const char kStudentFile[] = "student_data.txt";
const char kClassFile[] = "class_data.txt";
const char kGroupFile[] = "group_data.txt";
const char kHygieneFile[] = "hygiene_data.txt";

// 对应 Python 的 _DATA_LOCK：只保护单次文件读写，不跨动作持有
std::mutex g_data_lock;

// ===================== 基础工具 =====================
const Json& empty_object() {
    static const Json value = Json::object();
    return value;
}

std::string text_of(const Json& value) {
    return value.is_string() ? value.as_string() : value.as_string("");
}

std::string strip(const std::string& text) {
    const char* ws = " \t\n\r\f\v";
    const std::size_t begin = text.find_first_not_of(ws);
    if (begin == std::string::npos) return "";
    const std::size_t end = text.find_last_not_of(ws);
    return text.substr(begin, end - begin + 1);
}

bool truthy(const Json& value) {
    switch (value.type()) {
        case Json::Type::Null: return false;
        case Json::Type::Bool: return value.as_bool();
        case Json::Type::Number: return value.as_double() != 0;
        case Json::Type::String: return !value.as_string().empty();
        case Json::Type::Array: return !value.elements().empty();
        case Json::Type::Object: return !value.items().empty();
    }
    return false;
}

bool integral_number(double value) {
    return std::isfinite(value) && value == std::floor(value) && value >= -9.0e15 &&
           value <= 9.0e15;
}

// Python 里整数运算结果仍是整数，这里同样保持 3 与 3.0 的区别
Json number_json(double value) {
    if (integral_number(value)) return Json(static_cast<long long>(value));
    return Json(value);
}

// 对应 as_number：非法值返回 fallback
double as_number_double(const Json& value, double fallback = 0.0) {
    double number = 0;
    switch (value.type()) {
        case Json::Type::Number:
            number = value.as_double();
            break;
        case Json::Type::Bool:
            number = value.as_bool() ? 1.0 : 0.0;
            break;
        case Json::Type::String: {
            const std::string& text = value.as_string();
            const char* begin = text.c_str();
            char* end = nullptr;
            number = std::strtod(begin, &end);
            if (end == begin) return fallback;
            while (*end == ' ' || *end == '\t' || *end == '\n' || *end == '\r' ||
                   *end == '\f' || *end == '\v') {
                ++end;
            }
            if (*end != '\0') return fallback;
            break;
        }
        default:
            return fallback;
    }
    if (!std::isfinite(number)) return fallback;
    return number;
}

// 对应 int(value)：小数截断，非数字字符串/其它类型按 0
long long py_int(const Json& value) {
    switch (value.type()) {
        case Json::Type::Number: return static_cast<long long>(value.as_double());
        case Json::Type::Bool: return value.as_bool() ? 1 : 0;
        case Json::Type::String: {
            const std::string& text = value.as_string();
            const char* begin = text.c_str();
            char* end = nullptr;
            const long long number = std::strtoll(begin, &end, 10);
            if (end == begin) return 0;
            while (*end == ' ' || *end == '\t' || *end == '\n' || *end == '\r' ||
                   *end == '\f' || *end == '\v') {
                ++end;
            }
            if (*end != '\0') return 0;
            return number;
        }
        default: return 0;
    }
}

// ===================== 时间 =====================
struct DateParts {
    int year = 1970;
    int month = 1;
    int day = 1;
    int hour = 0;
    int minute = 0;
    int second = 0;
};

DateParts local_now() {
    const std::time_t stamp = std::time(nullptr);
    std::tm parts{};
#ifdef _WIN32
    localtime_s(&parts, &stamp);
#else
    localtime_r(&stamp, &parts);
#endif
    DateParts out;
    out.year = parts.tm_year + 1900;
    out.month = parts.tm_mon + 1;
    out.day = parts.tm_mday;
    out.hour = parts.tm_hour;
    out.minute = parts.tm_min;
    out.second = parts.tm_sec;
    return out;
}

std::string timestamp_text() {
    const DateParts now = local_now();
    char buf[40];
    std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d %02d:%02d:%02d", now.year, now.month,
                  now.day, now.hour, now.minute, now.second);
    return buf;
}

long long days_from_civil(int year, int month, int day) {
    year -= month <= 2;
    const long long era = (year >= 0 ? year : year - 399) / 400;
    const unsigned yoe = static_cast<unsigned>(year - era * 400);
    const unsigned doy =
        (153u * static_cast<unsigned>(month + (month > 2 ? -3 : 9)) + 2u) / 5u +
        static_cast<unsigned>(day) - 1;
    const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097LL + static_cast<long long>(doe) - 719468;
}

void civil_from_days(long long days, int* year, int* month, int* day) {
    days += 719468;
    const long long era = (days >= 0 ? days : days - 146096) / 146097;
    const unsigned doe = static_cast<unsigned>(days - era * 146097);
    const unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    const long long y = static_cast<long long>(yoe) + era * 400;
    const unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    const unsigned mp = (5 * doy + 2) / 153;
    const unsigned d = doy - (153 * mp + 2) / 5 + 1;
    const unsigned m = mp + (mp < 10 ? 3 : -9);
    *year = static_cast<int>(y + (m <= 2));
    *month = static_cast<int>(m);
    *day = static_cast<int>(d);
}

// 对应 time.strftime("%G-W%V")
std::string iso_week_text() {
    const DateParts now = local_now();
    const long long days = days_from_civil(now.year, now.month, now.day);
    const long long weekday = ((days % 7) + 7 + 3) % 7 + 1;  // 1 = 周一
    const long long thursday = days - (weekday - 1) + 3;
    int iso_year = 1970;
    int iso_month = 1;
    int iso_day = 1;
    civil_from_days(thursday, &iso_year, &iso_month, &iso_day);
    const long long week = (thursday - days_from_civil(iso_year, 1, 1)) / 7 + 1;
    char buf[24];
    std::snprintf(buf, sizeof(buf), "%04d-W%02lld", iso_year, week);
    return buf;
}

// ===================== 文件读写 =====================
Json read_json_file(const std::string& name, const Json& fallback) {
    std::lock_guard<std::mutex> guard(g_data_lock);
    const std::string path = fs::data_file(name);
    if (!fs::exists(path)) return fallback;
    Json value;
    std::string error;
    if (!Json::try_parse(fs::read_text(path, ""), &value, &error)) return fallback;
    return value;
}

void write_json_file(const std::string& name, const Json& data) {
    std::lock_guard<std::mutex> guard(g_data_lock);
    fs::write_text(fs::data_file(name), data.dump(2));
}

Json load_object_file(const std::string& name) {
    Json value = read_json_file(name, Json::object());
    return value.is_object() ? value : Json::object();
}

// 可选入参：给了对象就用传入的，否则读文件（多个进程并存时以文件为准）
Json object_arg(const Json& args, const std::string& key, const char* file) {
    const Json* found = args.find(key);
    if (found && found->is_object()) return *found;
    return load_object_file(file);
}

const Json& class_students(const Json& students, const std::string& cls) {
    const Json* found = students.find(cls);
    if (found && found->is_object()) return *found;
    return empty_object();
}

Json& child_object(Json& parent, const std::string& key) {
    for (auto& item : parent.items()) {
        if (item.first == key) {
            if (!item.second.is_object()) item.second = Json::object();
            return item.second;
        }
    }
    return parent.set(key, Json::object());
}

Json* find_child_object(Json& parent, const std::string& key) {
    for (auto& item : parent.items()) {
        if (item.first == key) return item.second.is_object() ? &item.second : nullptr;
    }
    return nullptr;
}

Json& child_array(Json& parent, const std::string& key) {
    for (auto& item : parent.items()) {
        if (item.first == key) {
            if (!item.second.is_array()) item.second = Json::array();
            return item.second;
        }
    }
    return parent.set(key, Json::array());
}

std::vector<std::string> string_list(const Json& args, const std::string& key) {
    const Json& value = arg_json(args, key);
    if (!value.is_array()) throw JsonError("参数必须是数组：" + key);
    std::vector<std::string> out;
    out.reserve(value.elements().size());
    for (const Json& item : value.elements()) out.push_back(text_of(item));
    return out;
}

// ===================== 积分：记录与统计 =====================
double record_delta(const Json& rec) {
    const double score = std::fabs(as_number_double(rec["score"]));
    return rec["operate"].as_string() == "扣分" ? -score : score;
}

double sum_records(const Json& records) {
    double total = 0;
    if (!records.is_array()) return 0;
    for (const Json& rec : records.elements()) {
        if (rec.is_object()) total += record_delta(rec);
    }
    return total;
}

double student_total_of(const Json& info) {
    if (!info.is_object()) return 0;
    const Json* records = info.find("records");
    return records ? sum_records(*records) : 0;
}

double group_legacy_total_of(const Json& group) { return sum_records(group["record"]); }

double group_own_total_of(const Json& group) { return sum_records(group["group_records"]); }

Json group_own_records_of(const Json& group) {
    Json out = Json::array();
    if (!group.is_object()) return out;
    const Json* records = group.find("group_records");
    if (records && records->is_array()) {
        for (const Json& rec : records->elements()) {
            if (rec.is_object()) out.push_back(rec);
        }
    }
    return out;
}

double group_total_of(const Json& group, const Json& stu) {
    double total = group_legacy_total_of(group) + group_own_total_of(group);
    if (!group.is_object() || !stu.is_object()) return total;
    const Json* members = group.find("members");
    if (!members || !members->is_array()) return total;
    for (const Json& sid : members->elements()) {
        if (!sid.is_string()) continue;
        const Json* info = stu.find(sid.as_string());
        if (info && truthy(*info)) total += student_total_of(*info);
    }
    return total;
}

std::size_t count_members(const Json& group, const Json& stu) {
    std::size_t count = 0;
    if (!group.is_object() || !stu.is_object()) return 0;
    const Json* members = group.find("members");
    if (!members || !members->is_array()) return 0;
    for (const Json& sid : members->elements()) {
        if (sid.is_string() && stu.find(sid.as_string())) ++count;
    }
    return count;
}

Json student_group_map_of(const Json& groups, const Json& stu) {
    Json result = Json::object();
    if (!groups.is_object() || !stu.is_object()) return result;
    for (const auto& item : groups.items()) {
        if (!item.second.is_object()) continue;
        const Json* members = item.second.find("members");
        if (!members || !members->is_array()) continue;
        for (const Json& sid : members->elements()) {
            if (!sid.is_string()) continue;
            const std::string& key = sid.as_string();
            if (stu.find(key) && !result.contains(key)) result.set(key, Json(item.first));
        }
    }
    return result;
}

bool sync_group_totals_impl(const Json& students, Json& groups) {
    bool changed = false;
    for (auto& class_item : groups.items()) {
        const Json& stu = class_students(students, class_item.first);
        for (auto& group_item : class_item.second.items()) {
            Json& group = group_item.second;
            if (!group.is_object()) continue;
            const double total = group_total_of(group, stu);
            if (as_number_double(group["total_score"]) != total) {
                group.set("total_score", number_json(total));
                changed = true;
            }
        }
    }
    return changed;
}

bool migrate_group_records_impl(Json& students, Json& groups) {
    bool changed = false;
    for (auto& class_item : groups.items()) {
        Json* stu = find_child_object(students, class_item.first);
        if (!stu) continue;
        for (auto& group_item : class_item.second.items()) {
            Json& group = group_item.second;
            if (!group.is_object()) continue;
            std::vector<Json> legacy;
            const Json* records = group.find("record");
            if (records && records->is_array()) {
                for (const Json& rec : records->elements()) {
                    if (rec.is_object()) legacy.push_back(rec);
                }
            }
            if (legacy.empty()) continue;
            std::vector<std::string> members;
            const Json* member_list = group.find("members");
            if (member_list && member_list->is_array()) {
                for (const Json& sid : member_list->elements()) {
                    if (sid.is_string() && stu->find(sid.as_string())) {
                        members.push_back(sid.as_string());
                    }
                }
            }
            const std::string leader = text_of(group["leader"]);
            std::string target;
            bool found = false;
            if (!leader.empty()) {
                for (const std::string& member : members) {
                    if (member == leader) {
                        target = leader;
                        found = true;
                        break;
                    }
                }
            }
            if (!found && !members.empty()) {
                target = members.front();
                found = true;
            }
            if (!found) continue;  // 组内没有成员：保留旧记录继续计入小组总分
            {
                Json& info = child_object(*stu, target);
                Json& info_records = child_array(info, "records");
                for (const Json& rec : legacy) {
                    Json item = rec;
                    item.set("from_group", Json(group_item.first));
                    info_records.push_back(std::move(item));
                }
            }
            group.set("record", Json::array());
            changed = true;
        }
    }
    return changed;
}

long long add_point_records_impl(Json& students, Json& groups, const std::string& cls,
                                 const std::vector<std::string>& sids,
                                 const std::string& reason, double delta) {
    Json& stu = child_object(students, cls);
    const std::string now = timestamp_text();
    const std::string week = iso_week_text();
    const std::string mode = delta > 0 ? "加分" : "扣分";
    const double score = std::fabs(as_number_double(Json(delta)));
    long long count = 0;
    for (const std::string& sid : sids) {
        Json* info = find_child_object(stu, sid);
        if (!info) continue;
        {
            Json& records = child_array(*info, "records");
            Json rec = Json::object();
            rec.set("operate", Json(mode));
            rec.set("score", number_json(score));
            rec.set("reason", Json(reason));
            rec.set("time", Json(now));
            rec.set("week", Json(week));
            records.push_back(std::move(rec));
        }
        info->set("total_score", number_json(student_total_of(*info)));
        ++count;
    }
    if (count > 0) sync_group_totals_impl(students, groups);
    return count;
}

long long add_group_point_records_impl(Json& groups, const Json& students,
                                       const std::string& cls,
                                       const std::vector<std::string>& gnames,
                                       const std::string& reason, double delta) {
    Json& class_groups = child_object(groups, cls);
    const Json& stu = class_students(students, cls);
    const std::string now = timestamp_text();
    const std::string week = iso_week_text();
    const std::string mode = delta > 0 ? "加分" : "扣分";
    const double score = std::fabs(as_number_double(Json(delta)));
    long long count = 0;
    for (const std::string& gname : gnames) {
        Json* group = find_child_object(class_groups, gname);
        if (!group) continue;
        {
            Json& records = child_array(*group, "group_records");
            Json rec = Json::object();
            rec.set("operate", Json(mode));
            rec.set("score", number_json(score));
            rec.set("reason", Json(reason));
            rec.set("time", Json(now));
            rec.set("week", Json(week));
            records.push_back(std::move(rec));
        }
        group->set("total_score", number_json(group_total_of(*group, stu)));
        ++count;
    }
    if (count > 0) sync_group_totals_impl(students, groups);
    return count;
}

// ===================== 积分：行集合 =====================
struct ScoreRow {
    std::string name;
    long long count = 0;
    double own = 0;
    double total = 0;
};

std::vector<ScoreRow> collect_group_rows(const Json& students, const Json& groups,
                                         const std::string& cls) {
    std::vector<ScoreRow> rows;
    const Json& stu = class_students(students, cls);
    const Json* class_groups = groups.find(cls);
    if (!class_groups || !class_groups->is_object()) return rows;
    for (const auto& item : class_groups->items()) {
        const Json& group = item.second;
        if (!group.is_object()) continue;
        ScoreRow row;
        row.name = item.first;
        row.count = static_cast<long long>(count_members(group, stu));
        row.own = group_own_total_of(group);
        row.total = group_total_of(group, stu);
        rows.push_back(row);
    }
    return rows;
}

bool digits_only(const std::string& text) {
    if (text.empty()) return false;
    for (const unsigned char ch : text) {
        if (ch < '0' || ch > '9') return false;
    }
    return true;
}

// ===================== 卫生 =====================
Json hygiene_block_of(const Json& data, const std::string& cls) {
    Json block = Json::object();
    if (data.is_object()) {
        const Json* found = data.find(cls);
        if (found && found->is_object()) block = *found;
    }
    if (!block.contains("reasons")) block.set("reasons", Json::array());
    if (!block.contains("records")) block.set("records", Json::array());
    return block;
}

std::string hygiene_group_name(const Json& rec) {
    std::string name = text_of(rec["group"]);
    if (name.empty()) name = "未分组";
    return name;
}

struct HygieneGroupRow {
    std::string name;
    long long total = 0;
    long long count = 0;
};

std::vector<HygieneGroupRow> collect_hygiene_group_rows(const Json& data,
                                                        const std::string& cls) {
    std::vector<HygieneGroupRow> rows;
    const Json block = hygiene_block_of(data, cls);
    const Json* records = block.find("records");
    if (!records || !records->is_array()) return rows;
    for (const Json& rec : records->elements()) {
        if (!rec.is_object()) continue;
        const std::string name = hygiene_group_name(rec);
        HygieneGroupRow* row = nullptr;
        for (auto& candidate : rows) {
            if (candidate.name == name) {
                row = &candidate;
                break;
            }
        }
        if (!row) {
            rows.push_back(HygieneGroupRow{name, 0, 0});
            row = &rows.back();
        }
        row->total += std::llabs(py_int(rec["score"]));
        row->count += 1;
    }
    std::stable_sort(rows.begin(), rows.end(),
                     [](const HygieneGroupRow& a, const HygieneGroupRow& b) {
                         if (a.total != b.total) return a.total > b.total;
                         return a.name < b.name;
                     });
    return rows;
}

Json hygiene_member_rows_impl(const Json& data, const Json& students, const std::string& cls,
                              const std::string& gname) {
    const Json& stu = class_students(students, cls);
    const Json block = hygiene_block_of(data, cls);
    std::vector<std::string> tally_sids;
    std::vector<long long> tally_scores;
    const Json* records = block.find("records");
    if (records && records->is_array()) {
        for (const Json& rec : records->elements()) {
            if (!rec.is_object()) continue;
            if (hygiene_group_name(rec) != gname) continue;
            const Json& sid_value = rec["sid"];
            if (!sid_value.is_string() || sid_value.as_string().empty()) continue;
            const std::string sid = sid_value.as_string();
            std::size_t index = tally_sids.size();
            for (std::size_t i = 0; i < tally_sids.size(); ++i) {
                if (tally_sids[i] == sid) {
                    index = i;
                    break;
                }
            }
            if (index == tally_sids.size()) {
                tally_sids.push_back(sid);
                tally_scores.push_back(0);
            }
            tally_scores[index] += std::llabs(py_int(rec["score"]));
        }
    }
    // 组员顺序按分组名单，没有扣分的组员也列出来
    std::vector<std::string> sids;
    const Json groups = load_object_file(kGroupFile);
    const Json& class_groups = class_students(groups, cls);
    const Json* group = class_groups.find(gname);
    if (group && group->is_object()) {
        const Json* members = group->find("members");
        if (members && members->is_array()) {
            for (const Json& sid_value : members->elements()) {
                if (!sid_value.is_string()) continue;
                const std::string sid = sid_value.as_string();
                if (!stu.find(sid)) continue;
                if (std::find(sids.begin(), sids.end(), sid) != sids.end()) continue;
                sids.push_back(sid);
            }
        }
    }
    for (const std::string& sid : tally_sids) {
        if (std::find(sids.begin(), sids.end(), sid) == sids.end()) sids.push_back(sid);
    }
    Json rows = Json::array();
    for (const std::string& sid : sids) {
        long long total = 0;
        for (std::size_t i = 0; i < tally_sids.size(); ++i) {
            if (tally_sids[i] == sid) {
                total = tally_scores[i];
                break;
            }
        }
        std::string name;
        const Json* info = stu.find(sid);
        if (info && info->is_object()) name = text_of((*info)["name"]);
        Json row = Json::array();
        row.push_back(Json(sid));
        row.push_back(Json(name));
        row.push_back(Json(total));
        rows.push_back(std::move(row));
    }
    return rows;
}

Json hygiene_records_for_group_of(const Json& data, const std::string& cls,
                                  const std::string& gname) {
    Json out = Json::array();
    const Json block = hygiene_block_of(data, cls);
    const Json* records = block.find("records");
    if (!records || !records->is_array()) return out;
    for (const Json& rec : records->elements()) {
        if (!rec.is_object()) continue;
        if (hygiene_group_name(rec) != gname) continue;
        out.push_back(rec);
    }
    return out;
}

long long hygiene_group_total_of(const Json& data, const std::string& cls,
                                 const std::string& gname) {
    long long total = 0;
    const Json block = hygiene_block_of(data, cls);
    const Json* records = block.find("records");
    if (!records || !records->is_array()) return total;
    for (const Json& rec : records->elements()) {
        if (!rec.is_object()) continue;
        if (hygiene_group_name(rec) != gname) continue;
        total += std::llabs(py_int(rec["score"]));
    }
    return total;
}

// ===================== 注册 =====================
}  // namespace

void register_store_score() {
    register_action("store.score.as_number", [](const Json& args) {
        const Json* def = args.find("default");
        const double fallback = (def && def->is_number()) ? def->as_double() : 0.0;
        return number_json(as_number_double(arg_json(args, "value"), fallback));
    });

    register_action("store.score.fmt_delta", [](const Json& args) {
        const double value = as_number_double(arg_json(args, "value"));
        char buf[64];
        std::snprintf(buf, sizeof(buf), "%+g", value);
        return Json(std::string(buf));
    });

    register_action("store.score.load_students",
                    [](const Json&) { return load_object_file(kStudentFile); });

    register_action("store.score.save_students", [](const Json& args) {
        write_json_file(kStudentFile, arg_json(args, "data"));
        return Json();
    });

    register_action("store.score.load_classes", [](const Json&) {
        Json data = read_json_file(kClassFile, Json::array());
        Json out = Json::array();
        if (!data.is_array()) return out;
        for (const Json& item : data.elements()) {
            const std::string name = strip(text_of(item));
            if (!name.empty()) out.push_back(Json(name));
        }
        return out;
    });

    register_action("store.score.default_class", [](const Json&) {
        Json classes = read_json_file(kClassFile, Json::array());
        if (classes.is_array()) {
            for (const Json& item : classes.elements()) {
                const std::string name = strip(text_of(item));
                if (!name.empty()) return Json(name);
            }
        }
        const Json students = load_object_file(kStudentFile);
        for (const auto& item : students.items()) return Json(item.first);
        return Json("课程表");
    });

    register_action("store.score.window_title", [](const Json&) {
        const Json classes = read_json_file(kClassFile, Json::array());
        std::string name;
        if (classes.is_array()) {
            for (const Json& item : classes.elements()) {
                name = strip(text_of(item));
                if (!name.empty()) break;
            }
        }
        if (name.empty()) {
            const Json students = load_object_file(kStudentFile);
            for (const auto& item : students.items()) {
                name = item.first;
                break;
            }
        }
        if (name.empty() || name == "课程表") return Json("课程表");
        return Json(std::string("课程表 · ") + name);
    });

    register_action("store.score.load_groups",
                    [](const Json&) { return load_object_file(kGroupFile); });

    register_action("store.score.save_groups", [](const Json& args) {
        write_json_file(kGroupFile, arg_json(args, "data"));
        return Json();
    });

    register_action("store.score.load_hygiene",
                    [](const Json&) { return load_object_file(kHygieneFile); });

    register_action("store.score.save_hygiene", [](const Json& args) {
        write_json_file(kHygieneFile, arg_json(args, "data"));
        return Json();
    });

    register_action("store.score.student_total", [](const Json& args) {
        return number_json(student_total_of(arg_json(args, "info")));
    });

    register_action("store.score.student_records", [](const Json& args) {
        const std::string key = "info";
        const Json& info = arg_json(args, key);
        const Json* records = info.find("records");
        return records ? *records : Json::array();
    });

    register_action("store.score.sid_key", [](const Json& args) {
        const std::string key_name = "sid";
        const Json& sid = arg_json(args, key_name);
        const std::string text = text_of(sid);
        Json key = Json::array();
        if (digits_only(text)) {
            long long number = 0;
            try {
                number = std::stoll(text);
            } catch (const std::invalid_argument&) {
                number = 0;
            } catch (const std::out_of_range&) {
                number = 9223372036854775807LL;
            }
            key.push_back(Json(0));
            key.push_back(Json(number));
            key.push_back(Json(""));
        } else {
            key.push_back(Json(1));
            key.push_back(Json(0));
            key.push_back(Json(text));
        }
        return key;
    });

    register_action("store.score.group_legacy_total", [](const Json& args) {
        return number_json(group_legacy_total_of(arg_json(args, "group")));
    });

    register_action("store.score.group_own_records", [](const Json& args) {
        return group_own_records_of(arg_json(args, "group"));
    });

    register_action("store.score.group_own_total", [](const Json& args) {
        return number_json(group_own_total_of(arg_json(args, "group")));
    });

    register_action("store.score.group_total", [](const Json& args) {
        return number_json(
            group_total_of(arg_json(args, "group"), arg_json(args, "stu")));
    });

    register_action("store.score.student_group_map", [](const Json& args) {
        return student_group_map_of(arg_json(args, "groups"), arg_json(args, "stu"));
    });

    register_action("store.score.sync_group_totals", [](const Json& args) {
        Json students = object_arg(args, "students", kStudentFile);
        Json groups = object_arg(args, "groups", kGroupFile);
        const bool changed = sync_group_totals_impl(students, groups);
        if (changed) write_json_file(kGroupFile, groups);
        return Json(changed);
    });

    register_action("store.score.migrate_group_records", [](const Json& args) {
        Json students = object_arg(args, "students", kStudentFile);
        Json groups = object_arg(args, "groups", kGroupFile);
        const bool changed = migrate_group_records_impl(students, groups);
        if (changed) {
            write_json_file(kStudentFile, students);
            write_json_file(kGroupFile, groups);
        }
        return Json(changed);
    });

    register_action("store.score.add_point_records", [](const Json& args) {
        Json students = object_arg(args, "students", kStudentFile);
        Json groups = object_arg(args, "groups", kGroupFile);
        const long long count = add_point_records_impl(
            students, groups, arg_string(args, "cls"), string_list(args, "sids"),
            arg_string(args, "reason", ""), as_number_double(arg_json(args, "delta")));
        if (count > 0) {
            write_json_file(kStudentFile, students);
            write_json_file(kGroupFile, groups);
        }
        return Json(count);
    });

    register_action("store.score.add_group_point_records", [](const Json& args) {
        Json groups = object_arg(args, "groups", kGroupFile);
        const Json students = object_arg(args, "students", kStudentFile);
        const long long count = add_group_point_records_impl(
            groups, students, arg_string(args, "cls"), string_list(args, "gnames"),
            arg_string(args, "reason", ""), as_number_double(arg_json(args, "delta")));
        if (count > 0) write_json_file(kGroupFile, groups);
        return Json(count);
    });

    register_action("store.score.iter_point_records", [](const Json& args) {
        const Json students = object_arg(args, "students", kStudentFile);
        const Json groups = object_arg(args, "groups", kGroupFile);
        const std::string cls = arg_string(args, "cls");
        const Json& stu = class_students(students, cls);
        const Json* class_groups = groups.find(cls);
        const Json gmap = student_group_map_of(
            (class_groups && class_groups->is_object()) ? *class_groups : empty_object(), stu);
        Json rows = Json::array();
        for (const auto& item : stu.items()) {
            const Json& info = item.second;
            if (!info.is_object()) continue;
            const Json* records = info.find("records");
            if (!records || !records->is_array()) continue;
            const Json* gname = gmap.find(item.first);
            const std::string name = gname ? text_of(*gname) : std::string("未分组");
            const std::string student_name = text_of(info["name"]);
            for (const Json& rec : records->elements()) {
                if (!rec.is_object()) continue;
                Json row = Json::array();
                row.push_back(Json(name));
                row.push_back(Json(item.first));
                row.push_back(Json(student_name));
                row.push_back(rec);
                rows.push_back(std::move(row));
            }
        }
        return rows;
    });

    register_action("store.score.points_group_rows", [](const Json& args) {
        const Json students = object_arg(args, "students", kStudentFile);
        const Json groups = object_arg(args, "groups", kGroupFile);
        std::vector<ScoreRow> rows = collect_group_rows(students, groups, arg_string(args, "cls"));
        std::stable_sort(rows.begin(), rows.end(),
                         [](const ScoreRow& a, const ScoreRow& b) { return a.total > b.total; });
        Json out = Json::array();
        for (const ScoreRow& row : rows) {
            Json item = Json::array();
            item.push_back(Json(row.name));
            item.push_back(Json(row.count));
            item.push_back(number_json(row.total));
            out.push_back(std::move(item));
        }
        return out;
    });

    register_action("store.score.points_group_rows_detail", [](const Json& args) {
        const Json students = object_arg(args, "students", kStudentFile);
        const Json groups = object_arg(args, "groups", kGroupFile);
        std::vector<ScoreRow> rows = collect_group_rows(students, groups, arg_string(args, "cls"));
        std::stable_sort(rows.begin(), rows.end(),
                         [](const ScoreRow& a, const ScoreRow& b) { return a.total > b.total; });
        Json out = Json::array();
        for (const ScoreRow& row : rows) {
            Json item = Json::array();
            item.push_back(Json(row.name));
            item.push_back(Json(row.count));
            item.push_back(number_json(row.total - row.own));
            item.push_back(number_json(row.own));
            item.push_back(number_json(row.total));
            out.push_back(std::move(item));
        }
        return out;
    });

    register_action("store.score.points_member_rows", [](const Json& args) {
        const Json students = object_arg(args, "students", kStudentFile);
        const Json groups = object_arg(args, "groups", kGroupFile);
        const std::string cls = arg_string(args, "cls");
        const std::string gname = arg_string(args, "gname");
        const Json& stu = class_students(students, cls);
        const Json* class_groups = groups.find(cls);
        const Json* group = (class_groups && class_groups->is_object())
                                ? class_groups->find(gname)
                                : nullptr;
        const Json& group_ref = (group && group->is_object()) ? *group : empty_object();
        const std::string leader = text_of(group_ref["leader"]);
        Json out = Json::array();
        const Json* members = group_ref.find("members");
        if (!members || !members->is_array()) return out;
        for (const Json& sid_value : members->elements()) {
            if (!sid_value.is_string()) continue;
            const std::string sid = sid_value.as_string();
            const Json* info = stu.find(sid);
            if (!info || !truthy(*info)) continue;
            Json row = Json::array();
            row.push_back(Json(sid));
            row.push_back(Json(text_of((*info)["name"])));
            row.push_back(number_json(student_total_of(*info)));
            row.push_back(Json(sid == leader));
            out.push_back(std::move(row));
        }
        return out;
    });

    register_action("store.score.points_member_records", [](const Json& args) {
        const Json students = object_arg(args, "students", kStudentFile);
        const std::string cls = arg_string(args, "cls");
        const Json& stu = class_students(students, cls);
        const Json* info = stu.find(arg_string(args, "sid"));
        Json out = Json::array();
        if (!info || !info->is_object()) return out;
        const Json* records = info->find("records");
        if (!records || !records->is_array()) return out;
        for (const Json& rec : records->elements()) {
            if (rec.is_object()) out.push_back(rec);
        }
        return out;
    });

    register_action("store.score.point_record_count", [](const Json& args) {
        const Json students = object_arg(args, "students", kStudentFile);
        long long count = 0;
        for (const auto& class_item : students.items()) {
            if (!class_item.second.is_object()) continue;
            for (const auto& info_item : class_item.second.items()) {
                const Json& info = info_item.second;
                if (!info.is_object()) continue;
                const Json* records = info.find("records");
                if (!records || !records->is_array()) continue;
                for (const Json& rec : records->elements()) {
                    if (rec.is_object()) ++count;
                }
            }
        }
        return Json(count);
    });

    register_action("store.score.hygiene_block", [](const Json& args) {
        const Json data = object_arg(args, "data", kHygieneFile);
        return hygiene_block_of(data, arg_string(args, "cls"));
    });

    register_action("store.score.hygiene_group_rows", [](const Json& args) {
        const Json data = object_arg(args, "data", kHygieneFile);
        const std::vector<HygieneGroupRow> rows =
            collect_hygiene_group_rows(data, arg_string(args, "cls"));
        Json out = Json::array();
        for (const HygieneGroupRow& row : rows) {
            Json item = Json::array();
            item.push_back(Json(row.name));
            item.push_back(Json(row.total));
            item.push_back(Json(row.count));
            out.push_back(std::move(item));
        }
        return out;
    });

    register_action("store.score.hygiene_member_rows", [](const Json& args) {
        const Json data = object_arg(args, "data", kHygieneFile);
        const Json students = object_arg(args, "students", kStudentFile);
        return hygiene_member_rows_impl(data, students, arg_string(args, "cls"),
                                        arg_string(args, "gname"));
    });

    register_action("store.score.hygiene_records_for_group", [](const Json& args) {
        const Json data = object_arg(args, "data", kHygieneFile);
        return hygiene_records_for_group_of(data, arg_string(args, "cls"),
                                            arg_string(args, "gname"));
    });

    register_action("store.score.hygiene_group_total", [](const Json& args) {
        const Json data = object_arg(args, "data", kHygieneFile);
        return Json(hygiene_group_total_of(data, arg_string(args, "cls"),
                                           arg_string(args, "gname")));
    });

    register_action("store.score.hygiene_has_records", [](const Json& args) {
        const Json data = object_arg(args, "data", kHygieneFile);
        const Json* day = args.find("day");
        const bool has_day = day && !day->is_null();
        const std::string day_text = has_day ? text_of(*day) : std::string();
        for (const auto& block_item : data.items()) {
            const Json& block = block_item.second;
            if (!block.is_object()) continue;
            const Json* records = block.find("records");
            if (!records || !records->is_array()) continue;
            for (const Json& rec : records->elements()) {
                if (!has_day) return Json(true);
                if (rec.is_object() && text_of(rec["date"]) == day_text) return Json(true);
            }
        }
        return Json(false);
    });
}

}  // namespace tt
