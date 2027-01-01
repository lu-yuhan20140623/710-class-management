// 插件框架的数据面（对应 Python plug/plugin_api.py）。
//
// 边界约定：插件本体仍是 Python 文件，register(ctx) 里创建的 tkinter 控件、事件回调、
// 分值解析器都留在宿主（Python / Kotlin）侧；C++ 只持有「清单与生命周期数据」：扫描出的
// 声明、启用开关、每插件设置、事件订阅表，以及宿主上报的菜单 / 顶部按钮注册项。
// 因此这里的 callback 一律退化成字符串句柄（owner|label），由宿主按句柄找回真正的可调用对象；
// 窗口的创建、刷新、跨窗口转发全部由宿主完成。
#include "tt/api.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

#include "tt/fs.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

namespace tt {
namespace {

const long long kApiVersion = 2;  // 对应 Python API_VERSION
const char kIntScoreError[] = "分值必须是整数（正数加分，负数扣分）";

std::mutex g_log_mutex;    // logs/plugins.log
std::mutex g_state_mutex;  // enabled.json / 插件设置 / 菜单注册表

// ===================== 路径 =====================

std::string plugins_dir() { return fs::join(data_root(), "plugins"); }
std::string closed_plugins_dir() { return fs::join(data_root(), "plugins_closed"); }
std::string plugin_data_root() { return fs::join(data_root(), "plugins_data"); }
std::string enabled_file() { return fs::join(plugin_data_root(), "enabled.json"); }
std::string plugins_log_file() { return fs::join(data_root(), "logs/plugins.log"); }

// ===================== 日志（对应 Python _log） =====================

std::string now_text() {
    const std::time_t now = std::time(nullptr);
    std::tm value{};
#ifdef _WIN32
    if (localtime_s(&value, &now) != 0) return "";
#else
    if (localtime_r(&now, &value) == nullptr) return "";
#endif
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02d %02d:%02d:%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return buffer;
}

void log_line(const std::string& message) {
    log_info("[插件] " + message);
    std::lock_guard<std::mutex> guard(g_log_mutex);
    try {
        fs::append_text(plugins_log_file(), "[" + now_text() + "] " + message + "\n");
    } catch (const std::exception&) {
        // 日志写不进去不影响插件流程（对应 Python 的 try/except OSError）
    }
}

// ===================== 通用工具 =====================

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

std::string last_line(const std::string& text) {
    const std::size_t pos = text.find_last_of('\n');
    return strip(pos == std::string::npos ? text : text.substr(pos + 1));
}

// 读 JSON：文件不存在或内容损坏时返回 fallback（对应 _load_json）
Json load_json(const std::string& path, const Json& fallback) {
    if (!fs::exists(path)) return fallback;
    Json data;
    if (!Json::try_parse(fs::read_text(path, ""), &data, nullptr)) return fallback;
    return data;
}

// 写 JSON：与 Python json.dump(ensure_ascii=False, indent=2) 逐字节兼容（对应 _save_json）
bool save_json(const std::string& path, const Json& data) {
    try {
        fs::write_text(path, data.dump(2));
        return true;
    } catch (const std::exception& exc) {
        log_line("写入 " + fs::filename(path) + " 失败：" + exc.what());
        return false;
    }
}

// ===================== 版本比较（对应 version_tuple） =====================

std::vector<long long> version_parts(const std::string& text) {
    std::vector<long long> parts;
    const std::string source = text.empty() ? std::string("0") : text;
    std::string chunk;
    for (std::size_t i = 0; i <= source.size(); ++i) {
        if (i < source.size() && source[i] != '.') {
            chunk.push_back(source[i]);
            continue;
        }
        // 每段只保留数字："v3-beta" → 3；没有数字的一段按 0
        std::string digits;
        for (char ch : chunk) {
            if (ch >= '0' && ch <= '9') digits.push_back(ch);
        }
        parts.push_back(digits.empty() ? 0 : std::atoll(digits.c_str()));
        chunk.clear();
    }
    while (parts.size() > 1 && parts.back() == 0) parts.pop_back();
    return parts;
}

int compare_versions(const std::vector<long long>& left, const std::vector<long long>& right) {
    const std::size_t length = std::max(left.size(), right.size());
    for (std::size_t i = 0; i < length; ++i) {
        const long long a = i < left.size() ? left[i] : 0;
        const long long b = i < right.size() ? right[i] : 0;
        if (a != b) return a < b ? -1 : 1;
    }
    return 0;
}

// 主程序版本：优先用调用方传入的 app_version，其次读打包产物 version.json。
// 都拿不到时（开发态）跳过 min_app_version 检查——数据面不知道宿主版本，
// 宁可放行让宿主自行判定，也不要凭空把插件判成「版本过低」。
std::string app_version(const Json& args) {
    const std::string given = arg_string(args, "app_version", "");
    if (!given.empty()) return given;
    const Json data = load_json(fs::data_file("version.json"), Json::object());
    return data["version"].as_string("");
}

// ===================== 插件声明解析 =====================
// 清单是插件文件里的 PLUGIN = {...} 字面量。C++ 不执行 Python 代码，这里按字面量
// 做只读解析：只认字符串 / 数字 / 布尔 / None / 字符串列表，其它表达式按文本保留。

void skip_space(const std::string& source, std::size_t& pos) {
    while (pos < source.size() && (source[pos] == ' ' || source[pos] == '\t' ||
                                   source[pos] == '\r' || source[pos] == '\n')) {
        ++pos;
    }
}

bool parse_py_string(const std::string& source, std::size_t& pos, std::string* out) {
    if (pos >= source.size()) return false;
    const char quote = source[pos];
    if (quote != '"' && quote != '\'') return false;
    ++pos;
    std::string text;
    while (pos < source.size()) {
        const char ch = source[pos++];
        if (ch == '\\' && pos < source.size()) {
            const char next = source[pos++];
            if (next == 'n') {
                text.push_back('\n');
            } else if (next == 't') {
                text.push_back('\t');
            } else if (next == 'r') {
                text.push_back('\r');
            } else if (next == 'u') {
                text += "\\u";  // 声明里极少出现，保留原样即可
            } else {
                text.push_back(next);
            }
            continue;
        }
        if (ch == quote) {
            *out = std::move(text);
            return true;
        }
        text.push_back(ch);
    }
    return false;
}

// 跳过一个 [ ] / { } / ( ) 区块（pos 指向开括号）
void skip_block(const std::string& source, std::size_t& pos) {
    int depth = 0;
    while (pos < source.size()) {
        const char ch = source[pos];
        if (ch == '"' || ch == '\'') {
            std::string ignored;
            if (parse_py_string(source, pos, &ignored)) continue;
        }
        ++pos;
        if (ch == '[' || ch == '{' || ch == '(') {
            ++depth;
        } else if (ch == ']' || ch == '}' || ch == ')') {
            if (--depth == 0) return;
        }
    }
}

Json parse_py_token(const std::string& token) {
    if (token.empty() || token == "None") return Json();
    if (token == "True") return Json(true);
    if (token == "False") return Json(false);
    char* end = nullptr;
    const double number = std::strtod(token.c_str(), &end);
    if (end != nullptr && *end == '\0') {
        const long long integral = static_cast<long long>(number);
        if (static_cast<double>(integral) == number) return Json(integral);
        return Json(number);
    }
    return Json(token);  // 变量名等无法静态求值的内容按字面文本保留
}

Json parse_py_list(const std::string& source, std::size_t& pos) {
    Json out = Json::array();
    ++pos;  // '['
    while (pos < source.size()) {
        skip_space(source, pos);
        if (pos >= source.size()) break;
        if (source[pos] == ']') {
            ++pos;
            break;
        }
        if (source[pos] == ',') {
            ++pos;
            continue;
        }
        std::string text;
        if (parse_py_string(source, pos, &text)) {
            out.push_back(Json(text));
            continue;
        }
        const std::size_t start = pos;
        while (pos < source.size() && source[pos] != ',' && source[pos] != ']') ++pos;
        out.push_back(parse_py_token(strip(source.substr(start, pos - start))));
    }
    return out;
}

Json parse_py_value(const std::string& source, std::size_t& pos) {
    skip_space(source, pos);
    if (pos >= source.size()) return Json();
    const char ch = source[pos];
    if (ch == '"' || ch == '\'') {
        std::string text;
        if (parse_py_string(source, pos, &text)) return Json(text);
        return Json();
    }
    if (ch == '[') return parse_py_list(source, pos);
    if (ch == '{' || ch == '(') {
        skip_block(source, pos);
        return Json();
    }
    const std::size_t start = pos;
    while (pos < source.size() && source[pos] != ',' && source[pos] != '}') ++pos;
    return parse_py_token(strip(source.substr(start, pos - start)));
}

Json parse_py_dict(const std::string& source, std::size_t& pos) {
    Json out = Json::object();
    ++pos;  // '{'
    while (pos < source.size()) {
        skip_space(source, pos);
        if (pos >= source.size()) break;
        if (source[pos] == '}') {
            ++pos;
            break;
        }
        if (source[pos] == ',') {
            ++pos;
            continue;
        }
        std::string key;
        if (!parse_py_string(source, pos, &key)) {
            // 非字面量键（例如 **extra）：跳过这一项
            while (pos < source.size() && source[pos] != ',' && source[pos] != '}') ++pos;
            continue;
        }
        skip_space(source, pos);
        if (pos >= source.size() || source[pos] != ':') {
            while (pos < source.size() && source[pos] != ',' && source[pos] != '}') ++pos;
            continue;
        }
        ++pos;
        out.set(key, parse_py_value(source, pos));
    }
    return out;
}

// 找到行首的 PLUGIN = {...} 并解析；没有则返回 false
bool find_manifest(const std::string& source, Json* out) {
    std::size_t search = 0;
    while (true) {
        const std::size_t pos = source.find("PLUGIN", search);
        if (pos == std::string::npos) return false;
        search = pos + 6;
        const std::size_t line_break = source.rfind('\n', pos);
        const std::size_t line_start = line_break == std::string::npos ? 0 : line_break + 1;
        bool only_indent = true;
        for (std::size_t i = line_start; i < pos; ++i) {
            if (source[i] != ' ' && source[i] != '\t') {
                only_indent = false;
                break;
            }
        }
        if (!only_indent) continue;
        std::size_t cursor = pos + 6;
        skip_space(source, cursor);
        if (cursor >= source.size() || source[cursor] != '=') continue;
        ++cursor;
        skip_space(source, cursor);
        if (cursor >= source.size() || source[cursor] != '{') continue;
        *out = parse_py_dict(source, cursor);
        return out->is_object();
    }
}

bool defines_register(const std::string& source) { return source.find("def register") != std::string::npos; }

// ===================== 扫描出的插件记录 =====================

struct PluginRecord {
    std::string id;
    std::string path;
    std::string name;
    std::string version;
    std::string description;
    std::string min_app_version;
    std::string error;
    std::vector<std::string> requires_list;
    long long api_version = 1;
    long long priority = 100;
    bool blocked = false;  // 主程序版本不够或依赖缺失：收录但不可用
};

struct PluginCandidate {
    std::string path;
    std::string package;  // 目录插件的包目录，单文件插件为空
};

std::vector<PluginCandidate> plugin_candidates() {
    std::vector<std::string> bases;
    if (fs::is_dir(plugins_dir())) bases.push_back(plugins_dir());
    if (fs::is_dir(closed_plugins_dir())) bases.push_back(closed_plugins_dir());

    std::vector<PluginCandidate> candidates;
    for (const std::string& base : bases) {
        const std::vector<std::string> names = fs::list_dir(base);  // 已排序
        // 单文件插件：plugins/xxx.py（也支持编译后的 .pyd / .pyc）
        for (const std::string& name : names) {
            if (name.empty() || name[0] == '_') continue;
            const std::string ext = fs::extension(name);
            if (ext != ".py" && ext != ".pyd" && ext != ".pyc") continue;
            const std::string path = fs::join(base, name);
            if (fs::is_dir(path)) continue;
            candidates.push_back({path, ""});
        }
        // 目录插件：plugins/xxx/plugin.py（支持相对导入的老式插件）
        for (const std::string& name : names) {
            if (name.empty() || name[0] == '_' || name[0] == '.') continue;
            const std::string child = fs::join(base, name);
            if (!fs::is_dir(child)) continue;
            for (const char* entry : {"plugin.py", "plugin.pyd", "plugin.pyc"}) {
                const std::string path = fs::join(child, entry);
                if (!fs::exists(path)) continue;
                candidates.push_back({path, child});
                break;
            }
        }
    }
    return candidates;
}

std::vector<PluginRecord> discover_records(const std::string& host_version) {
    std::vector<PluginRecord> records;
    if (!fs::is_dir(plugins_dir()) && !fs::is_dir(closed_plugins_dir())) {
        log_line("插件目录不存在：" + plugins_dir());
        return records;
    }

    for (const PluginCandidate& candidate : plugin_candidates()) {
        const std::string file = fs::filename(candidate.path);
        if (fs::extension(candidate.path) != ".py") {
            // 编译后的插件无法静态读取清单，交给宿主自行加载与登记
            log_line("跳过无法读取清单的编译插件：" + file);
            continue;
        }
        const std::string source = fs::read_text(candidate.path, "");
        Json manifest;
        if (!find_manifest(source, &manifest)) {
            log_line("插件 " + file + " 缺少 PLUGIN 字典，已跳过");
            continue;
        }
        PluginRecord record;
        record.path = candidate.path;
        record.id = strip(manifest["id"].as_string(""));
        if (record.id.empty()) {
            record.id = candidate.package.empty() ? fs::stem(candidate.path)
                                                  : fs::filename(candidate.package);
        }
        if (record.id.empty()) {
            log_line("插件 " + file + " 的 id 为空，已跳过");
            continue;
        }
        const Json* api_value = manifest.find("api_version");
        record.api_version = api_value != nullptr ? api_value->as_int(1) : 1;
        if (record.api_version > kApiVersion) {
            log_line("插件 " + record.id + " 需要 API v" + std::to_string(record.api_version) +
                     "，当前框架 v" + std::to_string(kApiVersion) + "，已跳过");
            continue;
        }
        if (!defines_register(source)) {
            log_line("插件 " + record.id + " 缺少 register(ctx) 函数，已跳过");
            continue;
        }
        record.name = manifest["name"].as_string(record.id);
        record.version = manifest["version"].as_string("1.0.0");
        record.description = manifest["description"].as_string("");
        record.min_app_version = strip(manifest["min_app_version"].as_string(""));
        record.priority = manifest["priority"].as_int(100);
        if (const Json* requires_value = manifest.find("requires");
            requires_value != nullptr && requires_value->is_array()) {
            for (const Json& item : requires_value->elements()) {
                const std::string name = strip(item.is_string() ? item.as_string() : item.dump());
                if (!name.empty()) record.requires_list.push_back(name);
            }
        }

        bool duplicated = false;
        for (const PluginRecord& known : records) {
            if (known.id != record.id) continue;
            log_line("跳过重复插件 id：" + record.id + "（" + file + "）");
            duplicated = true;
            break;
        }
        if (duplicated) continue;
        records.push_back(std::move(record));
    }

    std::sort(records.begin(), records.end(), [](const PluginRecord& left, const PluginRecord& right) {
        if (left.priority != right.priority) return left.priority < right.priority;
        return left.id < right.id;
    });

    // 版本不够 / 依赖缺失时明确记录原因，供设置页与插件市场展示（对应 _load_module 与 load_all）
    for (PluginRecord& record : records) {
        if (!record.min_app_version.empty() &&
            compare_versions(version_parts(host_version), version_parts(record.min_app_version)) < 0) {
            record.blocked = true;
            record.error = "需要主程序 v" + record.min_app_version + " 以上，当前 v" + host_version +
                           "，请更新主程序";
            log_line("插件 " + record.id + " " + record.error + "，已跳过");
            continue;
        }
        std::vector<std::string> missing;
        for (const std::string& required : record.requires_list) {
            bool found = false;
            for (const PluginRecord& known : records) {
                if (known.id == required) {
                    found = true;
                    break;
                }
            }
            if (!found) missing.push_back(required);
        }
        if (!missing.empty()) {
            record.blocked = true;
            record.error = "缺少依赖插件：" + [&missing] {
                std::string text;
                for (const std::string& name : missing) {
                    if (!text.empty()) text += ", ";
                    text += name;
                }
                return text;
            }();
            log_line("插件 " + record.id + " 加载失败：" + record.error);
        }
    }
    return records;
}

// ===================== 菜单 / 顶部按钮注册表 =====================
// 宿主负责真正创建控件；这里只记住「哪个插件要一个入口」，禁用插件时按 owner 精确移除。

struct MenuItem {
    std::string owner;
    std::string label;
    long long order = 100;
    bool readonly_ok = true;  // 仅学生积分窗口的菜单项用
};

std::vector<MenuItem> g_main_menus;
std::vector<MenuItem> g_score_menus;
std::vector<MenuItem> g_top_buttons;

enum class MenuKind { Main, Score, Top };

std::string handle_of(const MenuItem& item) { return item.owner + "|" + item.label; }

void sort_menu_items(std::vector<MenuItem>* items) {
    std::stable_sort(items->begin(), items->end(), [](const MenuItem& left, const MenuItem& right) {
        if (left.order != right.order) return left.order < right.order;
        return left.label < right.label;
    });
}

std::vector<MenuItem>& menu_slot(MenuKind kind) {
    if (kind == MenuKind::Score) return g_score_menus;
    if (kind == MenuKind::Top) return g_top_buttons;
    return g_main_menus;
}

// 调用方需持有 g_state_mutex
void remove_owner_locked(const std::string& owner) {
    for (std::vector<MenuItem>* items : {&g_main_menus, &g_score_menus, &g_top_buttons}) {
        items->erase(std::remove_if(items->begin(), items->end(),
                                    [&owner](const MenuItem& item) { return item.owner == owner; }),
                     items->end());
    }
}

// ===================== 启用状态（plugins_data/enabled.json） =====================

// 调用方需持有 g_state_mutex
Json load_enabled_locked() {
    Json data = load_json(enabled_file(), Json::object());
    return data.is_object() ? data : Json::object();
}

// 未记录的插件默认启用，保证老插件升级后照常工作
bool enabled_locked(const Json& states, const std::string& plugin_id) {
    const Json* value = states.find(plugin_id);
    return value == nullptr ? true : truthy(*value);
}

bool store_enabled_locked(const std::string& plugin_id, bool enabled) {
    Json data = load_enabled_locked();
    data.set(plugin_id, Json(enabled));
    return save_json(enabled_file(), data);
}

bool is_enabled(const std::string& plugin_id) {
    std::lock_guard<std::mutex> guard(g_state_mutex);
    return enabled_locked(load_enabled_locked(), plugin_id);
}

// 调用方需持有 g_state_mutex
long long entry_count_locked(const std::string& owner) {
    long long count = 0;
    for (const std::vector<MenuItem>* items : {&g_main_menus, &g_score_menus}) {
        for (const MenuItem& item : *items) {
            if (item.owner == owner) ++count;
        }
    }
    return count;
}

// 调用方需持有 g_state_mutex
Json menu_items_locked(MenuKind kind, const Json& states, bool readonly_only) {
    Json out = Json::array();
    for (const MenuItem& item : menu_slot(kind)) {
        if (!enabled_locked(states, item.owner)) continue;
        if (readonly_only && !item.readonly_ok) continue;
        Json row = Json::array();
        row.push_back(Json(item.label));
        row.push_back(Json(handle_of(item)));
        out.push_back(std::move(row));
    }
    return out;
}

// 开关可能在别的进程被改过（悬浮球进程定时调用）：撤掉已禁用插件的注册项
void prune_disabled_locked(const Json& states) {
    std::vector<std::string> owners;
    for (const std::vector<MenuItem>* items : {&g_main_menus, &g_score_menus, &g_top_buttons}) {
        for (const MenuItem& item : *items) {
            if (std::find(owners.begin(), owners.end(), item.owner) == owners.end()) {
                owners.push_back(item.owner);
            }
        }
    }
    for (const std::string& owner : owners) {
        if (!enabled_locked(states, owner)) remove_owner_locked(owner);
    }
}

// ===================== 插件私有数据文件 =====================

std::string settings_path(const std::string& plugin_id) {
    // plugins_data/<id>.json：与 Python PluginSettings、Android 端 DataStore 同一路径
    return fs::join(plugin_data_root(), plugin_id + ".json");
}

std::string plugin_data_file(const std::string& plugin_id, const std::string& name) {
    if (plugin_id.empty() || name.empty()) {
        throw ApiError("bad_args", "插件 id 与数据名不能为空");
    }
    for (const std::string& part : {plugin_id, name}) {
        if (part.find('/') != std::string::npos || part.find('\\') != std::string::npos ||
            part.find("..") != std::string::npos) {
            throw ApiError("bad_args", "插件数据名不能包含路径分隔符：" + part);
        }
    }
    return fs::join(fs::join(plugin_data_root(), plugin_id), name);
}

// ===================== 分值解析 =====================

// 对应 Python int(text)：允许正负号、数字之间允许单个下划线
bool parse_int_score(const std::string& text, long long* value) {
    const std::string clean = strip(text);
    if (clean.empty()) return false;
    std::size_t pos = 0;
    bool negative = false;
    if (clean[pos] == '+' || clean[pos] == '-') {
        negative = clean[pos] == '-';
        ++pos;
    }
    std::string digits;
    for (; pos < clean.size(); ++pos) {
        const char ch = clean[pos];
        if (ch == '_') {
            const bool after_digit = pos > 0 && clean[pos - 1] >= '0' && clean[pos - 1] <= '9';
            const bool before_digit = pos + 1 < clean.size() && clean[pos + 1] >= '0' &&
                                      clean[pos + 1] <= '9';
            if (!after_digit || !before_digit) return false;
            continue;
        }
        if (ch < '0' || ch > '9') return false;
        digits.push_back(ch);
    }
    if (digits.empty()) return false;
    *value = std::atoll(digits.c_str());
    if (negative) *value = -*value;
    return true;
}

std::string score_text(const Json& value) {
    if (value.is_string()) return value.as_string();
    if (value.is_number()) return value.dump();
    return "";
}

// ===================== 动作实现 =====================

Json do_plugin_infos(const Json& args) {
    const std::vector<PluginRecord> records = discover_records(app_version(args));
    std::lock_guard<std::mutex> guard(g_state_mutex);
    const Json states = load_enabled_locked();
    Json out = Json::array();
    for (const PluginRecord& record : records) {
        const bool enabled = enabled_locked(states, record.id);
        // 数据面不知道 register(ctx) 是否成功，只能给出可判定的事实：启用且未被阻断
        const bool ok = enabled && !record.blocked;
        Json row = Json::object();
        row.set("id", Json(record.id));
        row.set("name", Json(record.name));
        row.set("version", Json(record.version));
        row.set("description", Json(record.description));
        row.set("enabled", Json(enabled));
        row.set("ok", Json(ok));
        row.set("error", Json(record.error));
        row.set("path", Json(record.path));
        row.set("has_entry", Json(ok && entry_count_locked(record.id) > 0));
        out.push_back(std::move(row));
    }
    return out;
}

Json do_plugin_entries(const Json& args) {
    const std::string plugin_id = arg_string(args, "plugin_id");
    std::lock_guard<std::mutex> guard(g_state_mutex);
    const Json states = load_enabled_locked();
    Json out = Json::array();
    for (const std::vector<MenuItem>* items : {&g_main_menus, &g_score_menus}) {
        for (const MenuItem& item : *items) {
            if (item.owner != plugin_id) continue;
            if (!enabled_locked(states, item.owner)) continue;
            Json row = Json::array();
            row.push_back(Json(item.label));
            row.push_back(Json(handle_of(item)));
            out.push_back(std::move(row));
        }
    }
    return out;
}

Json do_main_menu_items(const Json&) {
    std::lock_guard<std::mutex> guard(g_state_mutex);
    return menu_items_locked(MenuKind::Main, load_enabled_locked(), false);
}

Json do_score_menu_items(const Json& args) {
    const bool readonly = arg_bool(args, "readonly", false);
    std::lock_guard<std::mutex> guard(g_state_mutex);
    return menu_items_locked(MenuKind::Score, load_enabled_locked(), readonly);
}

Json do_top_button_items(const Json&) {
    std::lock_guard<std::mutex> guard(g_state_mutex);
    return menu_items_locked(MenuKind::Top, load_enabled_locked(), false);
}

Json do_plugin_summary(const Json& args) {
    const std::vector<PluginRecord> records = discover_records(app_version(args));
    if (records.empty()) return Json("未发现插件。");
    std::lock_guard<std::mutex> guard(g_state_mutex);
    const Json states = load_enabled_locked();
    std::string text;
    for (const PluginRecord& record : records) {
        const bool enabled = enabled_locked(states, record.id);
        const bool ok = enabled && !record.blocked;
        const std::string state = !enabled ? "◌ 已禁用" : (ok ? "✓ 已启用" : "✗ 未启用");
        if (!text.empty()) text += "\n";
        text += state + "  " + record.name + "  v" + record.version + "  (" + record.id + ")";
        if (!record.description.empty()) text += "\n    " + record.description;
        if (!ok && !record.error.empty()) text += "\n    错误：" + last_line(record.error);
    }
    return Json(text);
}

Json do_is_plugin_enabled(const Json& args) {
    return Json(is_enabled(arg_string(args, "plugin_id")));
}

Json do_set_plugin_enabled(const Json& args) {
    const std::string plugin_id = arg_string(args, "plugin_id");
    const bool wanted = arg_bool(args, "enabled", true);
    {
        std::lock_guard<std::mutex> guard(g_state_mutex);
        if (enabled_locked(load_enabled_locked(), plugin_id) == wanted) return Json(true);
        if (!store_enabled_locked(plugin_id, wanted)) return Json(false);
        // 禁用时撤掉它的入口（对应 _unregister）；重新注册由宿主调用 add_* 完成
        if (!wanted) remove_owner_locked(plugin_id);
    }
    log_line("插件 " + plugin_id + " 已" + (wanted ? "启用" : "禁用"));
    return Json(true);
}

Json do_refresh_enabled_states(const Json&) {
    std::lock_guard<std::mutex> guard(g_state_mutex);
    prune_disabled_locked(load_enabled_locked());
    return Json();
}

Json do_add_menu(MenuKind kind, const Json& args) {
    MenuItem item;
    item.owner = arg_string(args, "plugin_id", "");
    item.label = arg_string(args, "label", "");
    if (item.label.empty() && kind == MenuKind::Top) item.label = arg_string(args, "text", "");
    if (item.label.empty()) throw ApiError("bad_args", "插件入口标题不能为空");
    item.order = arg_int(args, "order", 100);
    item.readonly_ok = arg_bool(args, "readonly_ok", true);
    {
        std::lock_guard<std::mutex> guard(g_state_mutex);
        std::vector<MenuItem>& slot = menu_slot(kind);
        slot.push_back(item);
        sort_menu_items(&slot);
    }
    return Json(handle_of(item));
}

Json do_add_main_menu(const Json& args) { return do_add_menu(MenuKind::Main, args); }
Json do_add_score_menu(const Json& args) { return do_add_menu(MenuKind::Score, args); }
Json do_add_top_button(const Json& args) { return do_add_menu(MenuKind::Top, args); }

Json do_remove_owner(const Json& args) {
    const std::string plugin_id = arg_string(args, "plugin_id");
    std::lock_guard<std::mutex> guard(g_state_mutex);
    remove_owner_locked(plugin_id);
    return Json();
}

Json do_settings_get(const Json& args) {
    const std::string plugin_id = arg_string(args, "plugin_id");
    std::lock_guard<std::mutex> guard(g_state_mutex);
    Json data = load_json(settings_path(plugin_id), Json::object());
    if (!data.is_object()) data = Json::object();
    if (!args.contains("key")) return data;  // 不传 key 时返回全部设置（对应 PluginSettings.all）
    const std::string key = arg_string(args, "key", "");
    if (const Json* found = data.find(key); found != nullptr) return *found;
    const Json* fallback = args.find("default");
    return fallback != nullptr ? *fallback : Json();
}

Json do_settings_set(const Json& args) {
    const std::string plugin_id = arg_string(args, "plugin_id");
    const std::string key = arg_string(args, "key");
    const Json* value = args.find("value");
    const std::string path = settings_path(plugin_id);
    std::lock_guard<std::mutex> guard(g_state_mutex);
    Json data = load_json(path, Json::object());
    if (!data.is_object()) data = Json::object();
    data.set(key, value != nullptr ? *value : Json());
    return Json(save_json(path, data));
}

Json do_data_read(const Json& args) {
    const std::string path = plugin_data_file(arg_string(args, "plugin_id"), arg_string(args, "name"));
    std::lock_guard<std::mutex> guard(g_state_mutex);
    Json data;
    if (!Json::try_parse(fs::read_text(path, ""), &data, nullptr)) return Json();
    return data;
}

Json do_data_write(const Json& args) {
    const std::string path = plugin_data_file(arg_string(args, "plugin_id"), arg_string(args, "name"));
    const Json* data = args.find("data");
    std::lock_guard<std::mutex> guard(g_state_mutex);
    return Json(save_json(path, data != nullptr ? *data : Json()));
}

// 事件总线直接复用 core.events.*：订阅方仍是动作名，plugin.emit 的 payload 记入同一队列，
// 返回订阅者动作名数组，由宿主逐个 dispatch 并各自捕获异常——插件事件与核心事件共用一个总线，
// 不会出现「core.events.on 订阅、plugin.emit 广播」互相收不到的分裂。
Json do_events_on(const Json& args) { return dispatch("core.events.on", args); }
Json do_events_off(const Json& args) { return dispatch("core.events.off", args); }
Json do_events_emit(const Json& args) { return dispatch("core.events.emit", args); }

Json do_parse_score(const Json& args) {
    const Json* text = args.find("text");
    long long value = 0;
    Json out = Json::array();
    if (text != nullptr && parse_int_score(score_text(*text), &value)) {
        out.push_back(Json(value));
        out.push_back(Json(""));
        return out;
    }
    out.push_back(Json());
    out.push_back(Json(kIntScoreError));
    return out;
}

Json do_score_hint(const Json&) {
    // 分值提示来自插件注册的解析器（Python 可调用对象），由宿主拼接后展示
    return Json("");
}

Json do_version_tuple(const Json& args) {
    Json out = Json::array();
    for (long long part : version_parts(arg_string(args, "text", "0"))) out.push_back(Json(part));
    return out;
}

}  // namespace

void register_plugin() {
    // 插件清单与元数据
    register_action("plugin.plugin_infos", do_plugin_infos);
    register_action("plugin.plugin_entries", do_plugin_entries);
    register_action("plugin.main_menu_items", do_main_menu_items);
    register_action("plugin.score_menu_items", do_score_menu_items);
    register_action("plugin.top_button_items", do_top_button_items);
    register_action("plugin.plugin_summary", do_plugin_summary);

    // 启用状态持久化
    register_action("plugin.is_plugin_enabled", do_is_plugin_enabled);
    register_action("plugin.set_plugin_enabled", do_set_plugin_enabled);
    register_action("plugin.refresh_enabled_states", do_refresh_enabled_states);

    // 数据目录（设置与插件私有数据）
    register_action("plugin.settings_get", do_settings_get);
    register_action("plugin.settings_set", do_settings_set);
    register_action("plugin.data_read", do_data_read);
    register_action("plugin.data_write", do_data_write);

    // 事件总线
    register_action("plugin.on", do_events_on);
    register_action("plugin.off", do_events_off);
    register_action("plugin.emit", do_events_emit);

    // 积分文本解析 / 版本比较
    register_action("plugin.parse_score", do_parse_score);
    register_action("plugin.score_hint", do_score_hint);
    register_action("plugin.version_tuple", do_version_tuple);

    // 宿主上报的入口注册项（回调留在宿主，按返回句柄索引）
    register_action("plugin.add_main_menu", do_add_main_menu);
    register_action("plugin.add_score_menu", do_add_score_menu);
    register_action("plugin.add_top_button", do_add_top_button);
    register_action("plugin.remove_owner", do_remove_owner);
}

}  // namespace tt
