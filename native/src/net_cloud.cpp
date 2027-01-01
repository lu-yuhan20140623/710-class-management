// net/cloud_api.py 与 net/cloud_relay.py 的 C++ 实现。
// 两条通道共用同一套 DH + AES-256-GCM 密钥协商：官网后端（Netlify Functions）为主，
// Gitee contents 接口作为兜底；后台循环用 std::thread + 原子停止标志。
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <exception>
#include <map>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "tt/api.hpp"
#include "tt/crypto.hpp"
#include "tt/fs.hpp"
#include "tt/http.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

#if !defined(_WIN32)
#  include <unistd.h>
#endif

namespace tt {
namespace {

// ===================== 常量（与 Python 侧保持一致） =====================
const char* kBasePrimary = "https://20261120-class-management.top";
const char* kBaseFallback = "https://710-class-management.pages.dev";
const char* kBaseDefault = "https://20261120-class-management.top";
const char* kAppVersion = "4.1.0";  // core/version.py 的 VERSION
const char* kUserAgent = "ClassSchedulePC/4.1.0";

const double kTick = 2.0;
const double kActionsPollGap = 8.0;
const double kPhonesRefreshGap = 30.0;
const double kPublishMinGap = 10.0;
const double kRelayFallbackAfter = 20.0;
const double kPrimaryRetryGap = 300.0;
const double kPubRefreshGap = 120.0;
const double kClassRefreshGap = 30.0;
const double kStatusWriteGap = 10.0;
const double kStatusFreshWindow = 30.0;

const char* kDefaultOwner = "lu-yuhan20140623";
const char* kDefaultRepo = "710";
const char* kDefaultBranch = "master";
const char* kPcPubPath = "relay/pc_pub.json";
const char* kPhonePubPath = "relay/phone_pub.json";
const char* kStatePath = "relay/state.enc";
const char* kActionsPath = "relay/phone.enc";
const char* kRelayAad = "class-schedule-relay-v1";
const double kRelayPublishMinGap = 10.0;
const double kPullActionsGap = 4.0;
const double kPhonePubCheckGap = 30.0;

// RFC 3526 group 14 的素数（pc_pub.json 里要原样公布）
const char* kPrimeHex =
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14"
    "374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406"
    "B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A1"
    "63BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356"
    "208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E"
    "462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2B"
    "CBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FF"
    "FFFFFFFFFFFFFF";

std::recursive_mutex g_file_mutex;  // settings.json / 状态文件

// ===================== 通用工具 =====================
double now_seconds() {
    return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch())
        .count();
}

std::string trim(const std::string& text) {
    const char* kSpace = " \t\n\r\f\v";
    const std::size_t begin = text.find_first_not_of(kSpace);
    if (begin == std::string::npos) return std::string();
    const std::size_t end = text.find_last_not_of(kSpace);
    return text.substr(begin, end - begin + 1);
}

std::string rstrip_slashes(const std::string& text) {
    std::string out = text;
    while (!out.empty() && out.back() == '/') out.pop_back();
    return out;
}

// Python 的真值判断（0 / "" / [] / {} / null 为假）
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

// raw.get(key, fallback) + bool(...)
bool truthy_field(const Json& object, const std::string& key, bool fallback) {
    const Json* found = object.find(key);
    return found ? truthy(*found) : fallback;
}

Json load_json_file(const std::string& path, const Json& fallback) {
    Json data;
    if (!Json::try_parse(fs::read_text(path, ""), &data, nullptr)) return fallback;
    return data;
}

void save_json_file(const std::string& path, const Json& data) {
    fs::write_text(path, data.dump(2));
}

std::string settings_path() { return fs::data_file("settings.json"); }
std::string cloud_status_path() { return fs::data_file("cloud_status.json"); }
std::string relay_status_path() { return fs::data_file("relay_status.json"); }
std::string relay_secret_path() { return fs::data_file("relay_secret.json"); }

Json load_settings() {
    std::lock_guard<std::recursive_mutex> guard(g_file_mutex);
    const Json data = load_json_file(settings_path(), Json::object());
    return data.is_object() ? data : Json::object();
}

void write_settings(const Json& root) {
    std::lock_guard<std::recursive_mutex> guard(g_file_mutex);
    save_json_file(settings_path(), root);
}

// 只改 section（cloud_api / cloud_relay），其余键原样保留
Json settings_section(const std::string& section) {
    const Json data = load_settings();
    const Json* raw = data.find(section);
    return raw && raw->is_object() ? *raw : Json::object();
}

void settings_write_section(const std::string& section, const Json& value) {
    std::lock_guard<std::recursive_mutex> guard(g_file_mutex);
    Json data = load_json_file(settings_path(), Json::object());
    if (!data.is_object()) data = Json::object();
    data.set(section, value);
    save_json_file(settings_path(), data);
}

// 合并 kwargs：None（JSON null）不覆盖
Json merge_fields(const Json& current, const Json& update) {
    Json out = current;
    for (const auto& item : update.items()) {
        if (item.second.is_null()) continue;
        out.set(item.first, item.second);
    }
    return out;
}

std::string host_name() {
    std::string name;
#if defined(_WIN32)
    const char* value = std::getenv("COMPUTERNAME");
    if (value) name = value;
#else
    char buffer[256] = {};
    if (gethostname(buffer, sizeof(buffer) - 1) == 0) name = buffer;
#endif
    name = trim(name);
    if (name.size() > 24) name.resize(24);
    return name.empty() ? std::string("教师电脑") : name;
}

bool is_hex_text(const std::string& text) {
    if (text.empty()) return false;
    for (char ch : text) {
        const bool digit = ch >= '0' && ch <= '9';
        const bool lower = ch >= 'a' && ch <= 'f';
        const bool upper = ch >= 'A' && ch <= 'F';
        if (!digit && !lower && !upper) return false;
    }
    return true;
}

// Python: format(secrets.randbits(256) | 1, "x")
std::string random_priv_hex() {
    std::string raw = crypto::random_bytes(32);
    raw[raw.size() - 1] = static_cast<char>(static_cast<unsigned char>(raw.back()) | 1);
    std::string hex = crypto::hex_encode(raw);
    const std::size_t begin = hex.find_first_not_of('0');
    if (begin == std::string::npos) return "1";
    return hex.substr(begin);
}

// Python json.dumps(..., sort_keys=True, separators=(",", ":"))，用于稳定摘要
std::string canonical_json(const Json& value) {
    if (value.is_array()) {
        std::string out = "[";
        const auto& items = value.elements();
        for (std::size_t i = 0; i < items.size(); ++i) {
            if (i) out.push_back(',');
            out += canonical_json(items[i]);
        }
        out.push_back(']');
        return out;
    }
    if (value.is_object()) {
        auto items = value.items();
        std::sort(items.begin(), items.end(),
                  [](const std::pair<std::string, Json>& left,
                     const std::pair<std::string, Json>& right) { return left.first < right.first; });
        std::string out = "{";
        for (std::size_t i = 0; i < items.size(); ++i) {
            if (i) out.push_back(',');
            out += Json(items[i].first).dump();
            out.push_back(':');
            out += canonical_json(items[i].second);
        }
        out.push_back('}');
        return out;
    }
    return value.dump();
}

// 去掉秒级变化字段，避免快照摘要每秒钟都在变
Json stable_view(const Json& snapshot) {
    Json view = snapshot;
    if (!view.is_object()) return view;
    view.remove_key("server_time");
    view.remove_key("epoch_ms");
    const Json* state = view.find("state");
    if (state && state->is_object()) {
        Json cleaned = *state;
        for (const char* key : {"server_time", "server_epoch_ms", "seconds_to_current_end",
                                "seconds_to_next", "seconds_to_prebell"}) {
            cleaned.remove_key(key);
        }
        view.set("state", cleaned);
    }
    return view;
}

std::string snapshot_digest(const Json& snapshot) {
    return crypto::sha256_hex(canonical_json(stable_view(snapshot)));
}

std::string encrypt_text(const std::string& key, const std::string& text) {
    return crypto::aes256_gcm_encrypt(key, text, kRelayAad);
}

std::string decrypt_text(const std::string& key, const std::string& token) {
    return crypto::aes256_gcm_decrypt(key, token, kRelayAad);
}

// ===================== LAN 模块桥接 =====================
// 局域网快照、审批、家长视图都由 net.* 局域网模块提供，这里只按动作名调用。
void log_once(const std::string& tag, const std::string& message) {
    static std::mutex mutex;
    static std::set<std::string> seen;
    std::lock_guard<std::mutex> guard(mutex);
    if (!seen.insert(tag).second) return;
    log_warn("云同步：" + message);
}

Json lan_call(const std::string& action, const Json& args) {
    return dispatch("net.lan." + action, args);
}

bool lan_snapshot(Json* out) {
    try {
        const Json value = lan_call("snapshot", Json::object());
        if (!value.is_object()) return false;
        *out = value;
        return true;
    } catch (const std::exception& exc) {
        log_once("lan.snapshot", std::string("局域网快照不可用：") + exc.what());
        return false;
    }
}

std::string lan_class_name() {
    try {
        return lan_call("class_name", Json::object()).as_string("");
    } catch (const std::exception&) {
        return "";
    }
}

Json lan_roster_rows() {
    try {
        const Json rows = lan_call("roster_rows", Json::object());
        return rows.is_array() ? rows : Json::array();
    } catch (const std::exception&) {
        return Json::array();
    }
}

bool lan_decide_approval(const std::string& request_id, bool approve) {
    Json args = Json::object();
    args.set("rid", Json(request_id));
    args.set("approve", Json(approve));
    try {
        return lan_call("decide_approval", args).as_bool(false);
    } catch (const std::exception&) {
        return false;
    }
}

void lan_set_parent_context(const std::string& class_id, const std::string& class_name,
                            const Json& accounts) {
    Json args = Json::object();
    args.set("class_id", Json(class_id));
    args.set("class_name", Json(class_name));
    args.set("accounts", accounts);
    try {
        lan_call("set_parent_context", args);
    } catch (const std::exception& exc) {
        log_once("lan.parent_context", std::string("家长账号同步失败：") + exc.what());
    }
}

bool lan_parent_snapshot(const std::string& sid, Json* out) {
    Json args = Json::object();
    args.set("sid", Json(sid));
    try {
        const Json value = lan_call("parent_snapshot", args);
        if (!value.is_object()) return false;
        *out = value;
        return true;
    } catch (const std::exception&) {
        return false;
    }
}

bool add_homework_from_phone(const Json& item, int* added) {
    Json args = Json::object();
    args.set("day", Json(item["date"].as_string("")));
    args.set("subject", Json(item["subject"].as_string("")));
    args.set("content", Json(item["content"].as_string("")));
    const Json* images = item.find("images");
    args.set("images", images && images->is_array() ? *images : Json::array());
    args.set("source", Json("phone"));
    args.set("author", Json(item["author"].as_string("手机端")));
    try {
        const Json result = dispatch("store.homework.add_homework", args);
        const bool ok = result.is_array() && result[0].as_bool(false);
        if (ok && added) ++(*added);
        return ok;
    } catch (const std::exception&) {
        return false;
    }
}

// ===================== HTTP 层 =====================
struct Unreachable : std::runtime_error {
    explicit Unreachable(const std::string& message) : std::runtime_error(message) {}
};

struct CallError : std::runtime_error {
    CallError(const std::string& message, int status) : std::runtime_error(message), code(status) {}
    int code = 0;
};

Json call_once(const std::string& method, const std::string& base, const std::string& path,
               const Json* payload, const Json* device, double timeout) {
    std::map<std::string, std::string> headers;
    headers["Content-Type"] = "application/json";
    headers["User-Agent"] = kUserAgent;
    std::string body;
    if (payload) body = payload->dump();
    if (device) {
        headers["X-Device-Id"] = (*device)["device_id"].as_string("");
        headers["Authorization"] = "Bearer " + (*device)["secret"].as_string("");
    }
    const http::Response response =
        http::request(method, base + path, body, headers, static_cast<int>(timeout * 1000));
    if (response.status == 0) {
        throw Unreachable(response.error.empty() ? "后端不可达" : response.error);
    }
    if (response.status >= 400) {
        std::string message;
        Json parsed;
        if (Json::try_parse(response.body, &parsed, nullptr) && parsed.is_object()) {
            message = parsed["error"].as_string("");
        }
        if (message.empty()) message = "HTTP " + std::to_string(response.status);
        throw CallError(message, response.status);
    }
    Json parsed = Json::object();
    if (!trim(response.body).empty() && !Json::try_parse(response.body, &parsed, nullptr)) {
        throw CallError("响应不是合法 JSON", 0);
    }
    return parsed;
}

std::vector<std::string> base_candidates(const Json& cfg, const std::string& active) {
    std::string primary = rstrip_slashes(trim(cfg["base"].as_string("")));
    if (primary.empty()) primary = kBasePrimary;
    std::vector<std::string> order;
    order.push_back(active.empty() ? primary : active);
    order.push_back(primary);
    order.push_back(kBaseFallback);
    std::vector<std::string> out;
    for (const auto& base : order) {
        const std::string clean = rstrip_slashes(trim(base));
        if (clean.empty()) continue;
        if (std::find(out.begin(), out.end(), clean) != out.end()) continue;
        out.push_back(clean);
    }
    return out;
}

struct CallResult {
    Json data;
    std::string base;
};

// 主域优先、旧域兜底；4xx 是业务错误直接抛，5xx / 网络错误才换域名
CallResult call_api(const Json& cfg, const std::string& method, const std::string& path,
                    const Json* payload, const Json* device, double timeout,
                    const std::string& active) {
    std::exception_ptr last;
    for (const std::string& base : base_candidates(cfg, active)) {
        try {
            CallResult result;
            result.data = call_once(method, base, path, payload, device, timeout);
            result.base = base;
            return result;
        } catch (const Unreachable&) {
            last = std::current_exception();
        } catch (const CallError& exc) {
            if (exc.code < 500) throw;
            last = std::current_exception();
        }
    }
    if (last) std::rethrow_exception(last);
    throw Unreachable("后端不可达");
}

// 包装成对外统一的 ApiError
[[noreturn]] void rethrow_api(const std::exception& exc) {
    if (const auto* unreachable = dynamic_cast<const Unreachable*>(&exc)) {
        throw ApiError("unreachable", unreachable->what());
    }
    if (const auto* call_error = dynamic_cast<const CallError*>(&exc)) {
        throw ApiError(call_error->code == 401 ? "unauthorized" : "cloud_error",
                       call_error->what());
    }
    throw ApiError("internal", exc.what());
}

// ===================== 配置：cloud_api =====================
bool is_legacy_base(const std::string& base) {
    return base == "https://classmanagement.de5.net" || base == "https://710-class-management.pages.dev";
}

Json cloud_config() {
    Json data = load_settings();
    const Json* section = data.find("cloud_api");
    Json raw = section && section->is_object() ? *section : Json::object();

    std::string base = rstrip_slashes(trim(raw["base"].as_string("")));
    if (base.empty() || is_legacy_base(base)) {
        if (truthy(raw["base"])) {
            raw.set("base", Json(std::string(kBaseDefault)));
            data.set("cloud_api", raw);
            try {
                write_settings(data);
            } catch (const std::exception&) {
            }
        }
        base = kBaseDefault;
    }

    Json out = Json::object();
    out.set("enabled", Json(truthy_field(raw, "enabled", true)));
    out.set("base", Json(base));
    const std::string name = trim(raw["name"].as_string(""));
    out.set("name", Json(name.empty() ? host_name() : name));
    out.set("device_id", Json(trim(raw["device_id"].as_string(""))));
    out.set("secret", Json(trim(raw["secret"].as_string(""))));
    out.set("priv", Json(trim(raw["priv"].as_string(""))));
    return out;
}

Json cloud_save_config(const Json& update) {
    const Json current = merge_fields(cloud_config(), update);
    settings_write_section("cloud_api", current);
    return Json();
}

// 请求头里带的设备凭据
Json device_payload(const Json& cfg) {
    Json device = Json::object();
    device.set("device_id", Json(cfg["device_id"].as_string("")));
    device.set("secret", Json(cfg["secret"].as_string("")));
    return device;
}

// ===================== 配置：cloud_relay =====================
std::string relay_default_token() {
    std::lock_guard<std::recursive_mutex> guard(g_file_mutex);
    const Json data = load_json_file(relay_secret_path(), Json::object());
    return data.is_object() ? trim(data["token"].as_string("")) : std::string();
}

Json relay_config() {
    const Json raw = settings_section("cloud_relay");
    Json out = Json::object();
    out.set("enabled", Json(truthy_field(raw, "enabled", true)));
    const std::string owner = trim(raw["owner"].as_string(""));
    out.set("owner", Json(owner.empty() ? std::string(kDefaultOwner) : owner));
    const std::string repo = trim(raw["repo"].as_string(""));
    out.set("repo", Json(repo.empty() ? std::string(kDefaultRepo) : repo));
    const std::string branch = trim(raw["branch"].as_string(""));
    out.set("branch", Json(branch.empty() ? std::string(kDefaultBranch) : branch));
    const std::string token = trim(raw["token"].as_string(""));
    out.set("token", Json(token.empty() ? relay_default_token() : token));
    out.set("priv", Json(trim(raw["priv"].as_string(""))));
    return out;
}

Json relay_save_config(const Json& update) {
    const Json current = merge_fields(relay_config(), update);
    settings_write_section("cloud_relay", current);
    return Json();
}

// 中继私钥必须持久化：重启换密钥会让手机端全部失配
std::string relay_persistent_priv() {
    const std::string saved = trim(relay_config()["priv"].as_string(""));
    if (is_hex_text(saved)) {
        std::string trimmed = saved;
        while (trimmed.size() > 1 && trimmed.front() == '0') trimmed.erase(trimmed.begin());
        if (trimmed != "0" && trimmed != "1") return trimmed;
    }
    const std::string value = random_priv_hex();
    try {
        Json patch = Json::object();
        patch.set("priv", Json(value));
        relay_save_config(patch);
    } catch (const std::exception& exc) {
        log_warn(std::string("云同步：保存中继私钥失败 ") + exc.what());
    }
    return value;
}

// ===================== Gitee contents 接口 =====================
std::string percent_encode(const std::string& text, bool keep_slash) {
    static const char* kHexDigits = "0123456789ABCDEF";
    std::string out;
    for (char ch : text) {
        const unsigned char byte = static_cast<unsigned char>(ch);
        const bool plain = (byte >= 'A' && byte <= 'Z') || (byte >= 'a' && byte <= 'z') ||
                           (byte >= '0' && byte <= '9') || byte == '-' || byte == '_' ||
                           byte == '.' || byte == '~';
        if (plain || (keep_slash && byte == '/')) {
            out.push_back(ch);
        } else {
            out.push_back('%');
            out.push_back(kHexDigits[byte >> 4]);
            out.push_back(kHexDigits[byte & 0x0F]);
        }
    }
    return out;
}

class GiteeRepo {
public:
    explicit GiteeRepo(const Json& cfg) {
        owner_ = cfg["owner"].as_string("");
        repo_ = cfg["repo"].as_string("");
        branch_ = cfg["branch"].as_string("");
        token_ = cfg["token"].as_string("");
    }

    // 读文件：返回 false 表示文件不存在
    bool get_text(const std::string& path, std::string* out) {
        const Json data = fetch(path);
        if (data.is_null()) return false;
        if (data.is_array()) return false;  // Gitee 对不存在的文件返回 200 + []
        if (data.is_object() && truthy(data["content"])) {
            const std::string content = fs::base64_decode(data["content"].as_string(""));
            remember_sha(path, data["sha"].as_string(""));
            *out = content;
            return true;
        }
        if (data.is_object() && truthy(data["sha"])) remember_sha(path, data["sha"].as_string(""));
        *out = "";
        return true;
    }

    bool put_text(const std::string& path, const std::string& text, const std::string& message) {
        for (int attempt = 0; attempt < 2; ++attempt) {
            Json payload = Json::object();
            payload.set("access_token", Json(token_));
            payload.set("content", Json(fs::base64_encode(text)));
            payload.set("message", Json(message));
            payload.set("branch", Json(branch_));
            std::string sha;
            const auto cached = sha_cache_.find(path);
            sha = cached != sha_cache_.end() ? cached->second : fetch_sha(path);
            if (!sha.empty()) payload.set("sha", Json(sha));

            std::map<std::string, std::string> headers;
            headers["Content-Type"] = "application/json";
            headers["User-Agent"] = kUserAgent;
            const http::Response response =
                http::request(sha.empty() ? "POST" : "PUT", url(path), payload.dump(), headers, 8000);
            if (response.status == 0) {
                throw std::runtime_error("Gitee 不可达：" + response.error);
            }
            if (response.status >= 400) {
                if (attempt == 0 &&
                    (response.status == 400 || response.status == 409 || response.status == 422)) {
                    sha_cache_.erase(path);
                    continue;
                }
                throw std::runtime_error("Gitee 写入失败：HTTP " + std::to_string(response.status));
            }
            Json data;
            if (Json::try_parse(response.body, &data, nullptr) && data.is_object()) {
                std::string new_sha = data["sha"].as_string("");
                if (new_sha.empty() && data["content"].is_object()) {
                    new_sha = data["content"]["sha"].as_string("");
                }
                if (!new_sha.empty()) remember_sha(path, new_sha);
            }
            return true;
        }
        return false;
    }

private:
    std::string url(const std::string& path) const {
        return "https://gitee.com/api/v5/repos/" + owner_ + "/" + repo_ + "/contents/" +
               percent_encode(path, true) + "?access_token=" + percent_encode(token_, false) +
               "&ref=" + percent_encode(branch_, false);
    }

    // 404 与空数组都当作“不存在”，返回 null
    Json fetch(const std::string& path) {
        std::map<std::string, std::string> headers;
        headers["User-Agent"] = kUserAgent;
        const http::Response response = http::request("GET", url(path), "", headers, 8000);
        if (response.status == 0) throw std::runtime_error("Gitee 不可达：" + response.error);
        if (response.status == 404) return Json();
        if (response.status >= 400) {
            throw std::runtime_error("Gitee 读取失败：HTTP " + std::to_string(response.status));
        }
        Json data;
        if (!Json::try_parse(response.body, &data, nullptr)) {
            throw std::runtime_error("Gitee 响应不是合法 JSON");
        }
        return data;
    }

    std::string fetch_sha(const std::string& path) {
        const Json data = fetch(path);
        if (data.is_object()) return data["sha"].as_string("");
        return "";
    }

    void remember_sha(const std::string& path, const std::string& sha) {
        if (!sha.empty()) sha_cache_[path] = sha;
    }

    std::string owner_;
    std::string repo_;
    std::string branch_;
    std::string token_;
    std::map<std::string, std::string> sha_cache_;
};

// ===================== 后台循环公共部分 =====================
void start_relay_service();
void stop_relay_service();

class ServiceLoop {
public:
    virtual ~ServiceLoop() = default;

    void start() {
        std::lock_guard<std::mutex> guard(thread_mutex_);
        if (thread_.joinable()) return;
        stop_.store(false);
        thread_ = std::thread([this] { run(); });
    }

    virtual void stop() {
        std::thread worker;
        {
            std::lock_guard<std::mutex> guard(thread_mutex_);
            if (!thread_.joinable()) return;
            stop_.store(true);
            wait_cv_.notify_all();
            worker = std::move(thread_);
        }
        if (worker.joinable()) worker.join();
    }

protected:
    virtual void run() = 0;

    // 返回 true 表示收到停止信号
    bool wait_seconds(double seconds) {
        std::unique_lock<std::mutex> lock(wait_mutex_);
        return wait_cv_.wait_for(lock, std::chrono::milliseconds(static_cast<long long>(seconds * 1000)),
                                 [this] { return stop_.load(); });
    }

    bool stopping() const { return stop_.load(); }

private:
    std::atomic<bool> stop_{true};
    std::mutex thread_mutex_;
    std::mutex wait_mutex_;
    std::condition_variable wait_cv_;
    std::thread thread_;
};

// ===================== 官网后端同步服务 =====================
class CloudApiService : public ServiceLoop {
public:
    CloudApiService() { status_ = initial_status(); }

    Json status() {
        std::lock_guard<std::mutex> guard(status_mutex_);
        return status_;
    }

    void stop() override {
        ServiceLoop::stop();
        if (relay_running_) {
            stop_relay_service();
            relay_running_ = false;
        }
    }

protected:
    void run() override {
        while (!stopping()) {
            const Json cfg = cloud_config();
            if (!truthy(cfg["enabled"])) {
                set_status(patch([](Json& out) {
                    out.set("enabled", Json(false));
                    out.set("reachable", Json(false));
                    out.set("mode", Json("api"));
                }));
                if (wait_seconds(kTick)) return;
                continue;
            }
            try {
                sync(cfg);
                if (!net_) {
                    maybe_start_relay();
                    if (wait_seconds(kTick)) return;
                    continue;
                }
                if (unreachable_since_ != 0.0) log_info("云同步：官网后端已恢复");
                unreachable_since_ = 0.0;
                const Json relay_cfg = relay_config();
                const bool keep_relay = phones_.empty() && truthy(relay_cfg["enabled"]) &&
                                        truthy(relay_cfg["token"]);
                if (relay_running_ && !keep_relay) {
                    stop_relay_service();
                    relay_running_ = false;
                    log_info("云同步：已切回官网后端，Gitee 中继已停用");
                } else if (!relay_running_ && keep_relay) {
                    log_info("云同步：官网后端暂无绑定手机，保留 Gitee 中继给已配对设备");
                    start_relay_service();
                    relay_running_ = true;
                }
                const std::string base = active_base_.empty() ? cfg["base"].as_string("") : active_base_;
                const bool relay_on = relay_running_;
                set_status(patch([&](Json& out) {
                    out.set("enabled", Json(true));
                    out.set("reachable", Json(true));
                    out.set("mode", Json(relay_on ? "dual" : "api"));
                    out.set("base", Json(base));
                    out.set("device_id", Json(cfg["device_id"].as_string("")));
                }));
            } catch (const Unreachable& exc) {
                fallback_to_relay(cfg, exc.what());
            } catch (const CallError& exc) {
                if (std::string(exc.what()).find("未授权") != std::string::npos || exc.code == 401) {
                    forget_binding();
                    log_info("云同步：设备凭据失效，已重新注册");
                }
                if (exc.code >= 500 || exc.code == 0) {
                    fallback_to_relay(cfg, exc.what());
                } else {
                    const std::string message = exc.what();
                    const std::string base =
                        active_base_.empty() ? cfg["base"].as_string("") : active_base_;
                    set_status(patch([&](Json& out) {
                        out.set("enabled", Json(true));
                        out.set("reachable", Json(true));
                        out.set("last_error", Json(message));
                        out.set("base", Json(base));
                    }));
                }
            } catch (const std::exception& exc) {
                const std::string message = std::string("Exception: ") + exc.what();
                const std::string base =
                    active_base_.empty() ? cfg["base"].as_string("") : active_base_;
                set_status(patch([&](Json& out) {
                    out.set("last_error", Json(message));
                    out.set("base", Json(base));
                }));
            }
            if (wait_seconds(kTick)) return;
        }
    }

private:
    static Json initial_status() {
        Json out = Json::object();
        out.set("enabled", Json(false));
        out.set("reachable", Json(false));
        out.set("paired", Json(false));
        out.set("device_id", Json(""));
        out.set("base", Json(""));
        out.set("phones", Json(0));
        out.set("uploaded_at", Json(0.0));
        out.set("last_error", Json(""));
        out.set("mode", Json("api"));
        return out;
    }

    template <typename Fn>
    static Json patch(Fn apply) {
        Json out = Json::object();
        apply(out);
        return out;
    }

    void set_status(const Json& update) {
        Json snapshot;
        {
            std::lock_guard<std::mutex> guard(status_mutex_);
            for (const auto& item : update.items()) status_.set(item.first, item.second);
            snapshot = status_;
        }
        const double now = now_seconds();
        const std::string text = snapshot.dump();
        if (text == written_text_ && now - written_at_ < kStatusWriteGap) return;
        Json out = snapshot;
        out.set("ts", Json(now));
        try {
            save_json_file(cloud_status_path(), out);
        } catch (const std::exception&) {
            return;
        }
        written_text_ = text;
        written_at_ = now;
    }

    void forget_binding() {
        try {
            Json update = Json::object();
            update.set("device_id", Json(""));
            update.set("secret", Json(""));
            cloud_save_config(update);
        } catch (const std::exception& exc) {
            log_warn(std::string("云同步：清除设备凭据失败 ") + exc.what());
        }
    }

    Json api(const Json& cfg, const std::string& method, const std::string& path,
             const Json* payload, const Json* device, double timeout = 6.0) {
        std::string primary = rstrip_slashes(trim(cfg["base"].as_string("")));
        if (primary.empty()) primary = kBasePrimary;
        if (!active_base_.empty() && active_base_ != primary && primary_retry_at_ != 0.0 &&
            now_seconds() >= primary_retry_at_) {
            active_base_.clear();
        }
        const CallResult result =
            call_api(cfg, method, path, payload, device, timeout, active_base_);
        if (result.base != active_base_) switch_base(primary, result.base);
        return result.data;
    }

    void switch_base(const std::string& primary, const std::string& base) {
        active_base_ = base;
        if (base == primary) {
            if (fallback_since_ != 0.0) log_info("云同步：主域已恢复");
            fallback_since_ = 0.0;
            primary_retry_at_ = 0.0;
        } else {
            if (fallback_since_ == 0.0) log_info("云同步：主域不可用，已切到兜底 " + base);
            if (fallback_since_ == 0.0) fallback_since_ = now_seconds();
            primary_retry_at_ = now_seconds() + kPrimaryRetryGap;
        }
    }

    void fallback_to_relay(const Json& cfg, const std::string& error) {
        if (unreachable_since_ == 0.0) {
            unreachable_since_ = now_seconds();
            log_info("云同步：官网后端不可用（" + error + "）");
        }
        const std::string base = active_base_.empty() ? cfg["base"].as_string("") : active_base_;
        set_status(patch([&](Json& out) {
            out.set("enabled", Json(true));
            out.set("reachable", Json(false));
            out.set("last_error", Json(error));
            out.set("base", Json(base));
        }));
        maybe_start_relay();
    }

    void maybe_start_relay() {
        if (relay_running_ || unreachable_since_ == 0.0) return;
        if (now_seconds() - unreachable_since_ < kRelayFallbackAfter) return;
        log_info("云同步：改用 Gitee 中继兜底");
        start_relay_service();
        relay_running_ = true;
        set_status(patch([](Json& out) { out.set("mode", Json("gitee")); }));
    }

    void sync(const Json& cfg) {
        net_ = false;
        const std::string device_id = cfg["device_id"].as_string("");
        const std::string secret = cfg["secret"].as_string("");
        if (device_id.empty() || secret.empty()) {
            net_ = true;
            Json payload = Json::object();
            payload.set("kind", Json("pc"));
            payload.set("name", Json(cfg["name"].as_string("")));
            const Json data = api(cfg, "POST", "/api/register", &payload, nullptr);
            Json update = Json::object();
            update.set("device_id", Json(data["deviceId"].as_string("")));
            update.set("secret", Json(data["secret"].as_string("")));
            cloud_save_config(update);
            log_info("云同步：电脑端已注册到官网后端");
            return;
        }

        std::string priv_hex = cfg["priv"].as_string("");
        if (priv_hex.empty()) {
            Json update = Json::object();
            update.set("priv", Json(random_priv_hex()));
            cloud_save_config(update);
            return;
        }

        Json device = Json::object();
        device.set("device_id", Json(device_id));
        device.set("secret", Json(secret));
        const double now = now_seconds();

        // 0) 公布本机公钥：手机端输入电脑 ID 订阅时要用它解密
        if (now - last_pub_ >= kPubRefreshGap) {
            last_pub_ = now;
            net_ = true;
            Json payload = Json::object();
            payload.set("pub", Json(crypto::dh_public(priv_hex)));
            api(cfg, "POST", "/api/pc/" + device_id + "/pub", &payload, &device);
        }

        // 0.5) 班级注册：拿 6 位班级 ID，并把学生名单上传（家长端选人用）
        if (now - last_class_ >= kClassRefreshGap) {
            last_class_ = now;
            net_ = true;
            Json roster = Json::array();
            for (const auto& row : lan_roster_rows().elements()) {
                if (!row.is_object()) continue;
                Json item = Json::object();
                item.set("sid", Json(row["sid"].as_string("")));
                item.set("name", Json(row["name"].as_string("")));
                roster.push_back(item);
            }
            const std::string class_name = lan_class_name();
            Json digest_source = Json::object();
            digest_source.set("students", roster);
            digest_source.set("name", Json(class_name));
            const std::string class_digest = snapshot_digest(digest_source);
            try {
                const std::string current_id = class_["classId"].as_string("");
                if (current_id.empty()) {
                    Json payload = Json::object();
                    payload.set("name", Json(class_name));
                    payload.set("students", roster);
                    const Json data = api(cfg, "POST", "/api/class/register", &payload, &device);
                    class_ = Json::object();
                    class_.set("classId", Json(data["classId"].as_string("")));
                    class_.set("className", Json(data["className"].as_string("")));
                    roster_digest_ = class_digest;
                    const std::string class_id = class_["classId"].as_string("");
                    const std::string name = class_["className"].as_string("");
                    set_status(patch([&](Json& out) {
                        out.set("class_id", Json(class_id));
                        out.set("class_name", Json(name));
                    }));
                } else if (class_digest != roster_digest_) {
                    Json payload = Json::object();
                    payload.set("className", Json(class_name));
                    payload.set("students", roster);
                    api(cfg, "PUT", "/api/class/roster", &payload, &device);
                    roster_digest_ = class_digest;
                }
            } catch (const CallError& exc) {
                const std::string message = std::string("班级注册失败: ") + exc.what();
                set_status(patch([&](Json& out) { out.set("last_error", Json(message)); }));
            }
        }

        // 1) 已订阅手机列表：决定给谁加密上传
        if (now - last_phones_ >= kPhonesRefreshGap) {
            last_phones_ = now;
            net_ = true;
            const Json data = api(cfg, "GET", "/api/pc/" + device_id + "/phones", nullptr, &device);
            reset_phone_ = data["resetPhoneId"].as_string("");
            phones_.clear();
            for (const auto& item : data["phones"].elements()) {
                if (!item.is_object()) continue;
                if (!truthy(item["pub"])) continue;
                phones_[item["phoneId"].as_string("")] = item;
            }
            members_.clear();
            for (const auto& item : data["members"].elements()) {
                if (!item.is_object()) continue;
                if (!truthy(item["phoneId"])) continue;
                members_[item["phoneId"].as_string("")] = item;
            }
            const Json cls = data["class"].is_object() ? data["class"] : Json::object();
            if (truthy(cls["classId"])) {
                class_ = Json::object();
                class_.set("classId", Json(cls["classId"].as_string("")));
                class_.set("className", Json(cls["className"].as_string("")));
            }
            const Json parents = data["parents"].is_array() ? data["parents"] : Json::array();
            lan_set_parent_context(cls["classId"].as_string(""), cls["className"].as_string(""),
                                   parents);
            keys_.clear();
            for (const auto& item : phones_) {
                const std::string pub = trim(item.second["pub"].as_string(""));
                if (!is_hex_text(pub)) continue;
                try {
                    keys_[item.first] = crypto::derive_key(crypto::dh_shared(priv_hex, pub));
                } catch (const std::exception&) {
                    continue;
                }
            }
            int teachers = 0;
            for (const auto& member : members_) {
                const std::string role = member.second["memberRole"].as_string("");
                if (role == "head" || role == "teacher") ++teachers;
            }
            const bool paired = !phones_.empty();
            const long long phone_count = static_cast<long long>(phones_.size());
            const long long parent_count = static_cast<long long>(parents.size());
            const std::string class_id = class_["classId"].as_string("");
            const std::string class_name = class_["className"].as_string("");
            set_status(patch([&](Json& out) {
                out.set("paired", Json(paired));
                out.set("phones", Json(phone_count));
                out.set("class_id", Json(class_id));
                out.set("class_name", Json(class_name));
                out.set("teachers", Json(static_cast<long long>(teachers)));
                out.set("parents", Json(parent_count));
            }));
        }

        // 2) 变化且距上次上传 ≥10 秒才写；审批变化时立即上传
        if (keys_.empty()) return;
        Json snapshot;
        if (!lan_snapshot(&snapshot)) return;
        const std::string digest = snapshot_digest(snapshot);
        const Json approvals = snapshot["approvals"].is_array() ? snapshot["approvals"] : Json::array();
        const std::string appr_key = canonical_json(approvals);
        const bool urgent = appr_key != last_approvals_;
        if (urgent || now - last_publish_ >= kPublishMinGap) {
            const std::string text = snapshot.dump();
            bool uploaded = false;
            std::map<std::string, std::pair<std::string, std::string>> parent_cache;
            for (const auto& item : keys_) {
                const std::string phone_id = item.first;
                const Json member = members_.count(phone_id) ? members_[phone_id] : Json::object();
                std::string payload_text = text;
                std::string payload_digest = digest;
                if (member["memberRole"].as_string("") == "parent") {
                    // 家长只拿到自己孩子与小组的数据（课表 + 积分 + 卫生 + 排名）
                    const std::string sid = member["sid"].as_string("");
                    auto cached = parent_cache.find(sid);
                    if (cached == parent_cache.end()) {
                        Json parent_snap;
                        if (!lan_parent_snapshot(sid, &parent_snap)) {
                            parent_snap = Json::object();
                            parent_snap.set("type", Json("snapshot"));
                            parent_snap.set("parent_view", Json(true));
                            parent_snap.set("class_name", Json(lan_class_name()));
                            Json student = Json::object();
                            student.set("sid", Json(sid));
                            parent_snap.set("student", student);
                        }
                        cached = parent_cache
                                     .emplace(sid, std::make_pair(parent_snap.dump(),
                                                                  snapshot_digest(parent_snap)))
                                     .first;
                    }
                    payload_text = cached->second.first;
                    payload_digest = cached->second.second;
                }
                const auto previous = publish_digest_.find(phone_id);
                if (previous != publish_digest_.end() && previous->second == payload_digest) continue;
                std::string cipher;
                try {
                    cipher = encrypt_text(item.second, payload_text);
                } catch (const std::exception& exc) {
                    log_warn(std::string("云同步：加密失败 ") + exc.what());
                    continue;
                }
                net_ = true;
                Json payload = Json::object();
                payload.set("cipher", Json(cipher));
                payload.set("version", Json(std::string(kAppVersion)));
                api(cfg, "PUT", "/api/pc/" + device_id + "/snapshot/" + phone_id, &payload,
                    &device);
                publish_digest_[phone_id] = payload_digest;
                uploaded = true;
            }
            if (uploaded) {
                last_publish_ = now;
                last_approvals_ = appr_key;
                set_status(patch([&](Json& out) {
                    out.set("uploaded_at", Json(now));
                    out.set("last_error", Json(""));
                }));
            }
        }

        // 3) 手机端的确认结果与作业
        if (now - last_actions_ >= kActionsPollGap) {
            last_actions_ = now;
            net_ = true;
            const Json data = api(cfg, "GET", "/api/pc/" + device_id + "/actions", nullptr, &device);
            int applied = 0;
            int homework_added = 0;
            for (const auto& action : data["actions"].elements()) {
                if (!action.is_object()) continue;
                const std::string phone_id = action["phoneId"].as_string("");
                const auto found = keys_.find(phone_id);
                if (found != keys_.end()) {
                    try {
                        Json payload = Json::parse(decrypt_text(found->second,
                                                                action["cipher"].as_string("")));
                        // 只有“重置密钥确认设备”发来的确认才生效
                        const bool is_reset_device =
                            !reset_phone_.empty() && phone_id == reset_phone_;
                        for (const auto& item : payload["decisions"].elements()) {
                            if (!is_reset_device) continue;
                            if (lan_decide_approval(item["id"].as_string(""),
                                                    item["approve"].as_bool(false))) {
                                ++applied;
                            }
                        }
                        for (const auto& item : payload["homework"].elements()) {
                            if (!item.is_object()) continue;
                            // 普通老师只能布置自己学科；班主任与旧版设备不受限
                            std::string limit;
                            const Json member =
                                members_.count(phone_id) ? members_[phone_id] : Json::object();
                            if (member["memberRole"].as_string("") == "teacher") {
                                limit = trim(member["subject"].as_string(""));
                            }
                            const std::string subject = trim(item["subject"].as_string(""));
                            if (!limit.empty() && subject != limit) {
                                const std::string who = member["name"].as_string("") == ""
                                                            ? std::string("老师")
                                                            : member["name"].as_string("");
                                log_info("云同步：拒绝「" + who + "」布置「" +
                                         (subject.empty() ? "未填科目" : subject) + "」（本人学科：" +
                                         limit + "）");
                                continue;
                            }
                            add_homework_from_phone(item, &homework_added);
                        }
                    } catch (const std::exception& exc) {
                        const std::string message = std::string("手机端消息无法解析: ") + exc.what();
                        set_status(patch([&](Json& out) { out.set("last_error", Json(message)); }));
                    }
                }
                api(cfg, "DELETE", "/api/pc/" + device_id + "/actions/" +
                                        action["id"].as_string(""),
                    nullptr, &device);
            }
            if (applied) log_info("云同步：已应用手机确认 " + std::to_string(applied) + " 条");
            if (homework_added) log_info("云同步：收到作业 " + std::to_string(homework_added) + " 条");
        }
    }

    std::mutex status_mutex_;
    Json status_;
    std::string written_text_;
    double written_at_ = 0.0;

    bool net_ = false;
    std::string active_base_;
    double fallback_since_ = 0.0;
    double primary_retry_at_ = 0.0;
    double unreachable_since_ = 0.0;
    bool relay_running_ = false;

    std::map<std::string, Json> phones_;
    std::map<std::string, Json> members_;
    std::map<std::string, std::string> keys_;
    std::map<std::string, std::string> publish_digest_;
    Json class_ = Json::object();
    std::string roster_digest_;
    std::string reset_phone_;
    std::string last_approvals_;
    double last_pub_ = 0.0;
    double last_class_ = 0.0;
    double last_phones_ = 0.0;
    double last_publish_ = 0.0;
    double last_actions_ = 0.0;
};

// ===================== Gitee 中继服务 =====================
class RelayService : public ServiceLoop {
public:
    RelayService() {
        status_ = Json::object();
        status_.set("enabled", Json(false));
        status_.set("paired", Json(false));
        status_.set("uploaded_at", Json(0.0));
        status_.set("last_error", Json(""));
        status_.set("repo", Json(""));
        priv_hex_ = relay_persistent_priv();
    }

    Json status() {
        std::lock_guard<std::mutex> guard(status_mutex_);
        return status_;
    }

protected:
    void run() override {
        while (!stopping()) {
            const Json cfg = relay_config();
            if (!truthy(cfg["enabled"]) || !truthy(cfg["token"])) {
                set_status(patch([](Json& out) {
                    out.set("enabled", Json(false));
                    out.set("last_error", Json(""));
                }));
                if (wait_seconds(kTick)) return;
                continue;
            }

            const std::string repo_key = cfg["owner"].as_string("") + "\n" +
                                         cfg["repo"].as_string("") + "\n" +
                                         cfg["branch"].as_string("") + "\n" +
                                         cfg["token"].as_string("");
            if (repo_key != pc_pub_uploaded_for_) {
                key_.clear();
                peer_pub_.clear();
                last_digest_.clear();
                has_last_digest_ = false;
                last_approvals_key_.clear();
                has_last_approvals_ = false;
                last_actions_text_.clear();
                has_last_actions_text_ = false;
            }
            const bool paired = !key_.empty();
            const std::string repo_label = cfg["owner"].as_string("") + "/" + cfg["repo"].as_string("");
            set_status(patch([&](Json& out) {
                out.set("enabled", Json(true));
                out.set("repo", Json(repo_label));
                out.set("paired", Json(paired));
            }));

            GiteeRepo repo(cfg);
            try {
                sync(repo, repo_key);
            } catch (const std::exception& exc) {
                const std::string message = std::string("Exception: ") + exc.what();
                set_status(patch([&](Json& out) { out.set("last_error", Json(message)); }));
            }
            if (wait_seconds(kTick)) return;
        }
    }

private:
    template <typename Fn>
    static Json patch(Fn apply) {
        Json out = Json::object();
        apply(out);
        return out;
    }

    void set_status(const Json& update) {
        Json snapshot;
        {
            std::lock_guard<std::mutex> guard(status_mutex_);
            for (const auto& item : update.items()) status_.set(item.first, item.second);
            snapshot = status_;
        }
        const double now = now_seconds();
        const std::string text = snapshot.dump();
        if (text == written_text_ && now - written_at_ < kStatusWriteGap) return;
        Json out = snapshot;
        out.set("ts", Json(now));
        try {
            save_json_file(relay_status_path(), out);
        } catch (const std::exception&) {
            return;
        }
        written_text_ = text;
        written_at_ = now;
    }

    void sync(GiteeRepo& repo, const std::string& repo_key) {
        // 1) 发布本机公钥（进程生命周期内只需成功一次）
        if (pc_pub_uploaded_for_ != repo_key) {
            Json body = Json::object();
            body.set("v", Json(1));
            body.set("g", Json(2));
            body.set("p", Json(std::string(kPrimeHex)));
            body.set("A", Json(crypto::dh_public(priv_hex_)));
            body.set("ts", Json(static_cast<long long>(now_seconds())));
            repo.put_text(kPcPubPath, body.dump(), "relay: publish pc public key");
            pc_pub_uploaded_for_ = repo_key;
            log_info("云同步：已发布电脑公钥");
        }

        // 2) 读手机公钥派生共享密钥（手机重装换公钥时要重新协商）
        const double now = now_seconds();
        if (key_.empty() || now - last_phone_pub_check_ >= kPhonePubCheckGap) {
            last_phone_pub_check_ = now;
            std::string text;
            if (repo.get_text(kPhonePubPath, &text) && truthy(text)) {
                Json data;
                if (Json::try_parse(text, &data, nullptr) && data.is_object()) {
                    const std::string peer = trim(data["B"].as_string("0"));
                    std::string normalized = peer;
                    while (normalized.size() > 1 && normalized.front() == '0') {
                        normalized.erase(normalized.begin());
                    }
                    if (is_hex_text(normalized) && normalized != "0" && normalized != "1" &&
                        normalized != peer_pub_) {
                        peer_pub_ = normalized;
                        key_ = crypto::derive_key(crypto::dh_shared(priv_hex_, normalized));
                        last_digest_.clear();
                        has_last_digest_ = false;
                        last_approvals_key_.clear();
                        has_last_approvals_ = false;
                        log_info("云同步：密钥协商完成");
                        set_status(patch([](Json& out) { out.set("paired", Json(true)); }));
                    }
                }
            }
        }

        if (key_.empty()) return;

        // 3) 数据变化且距上次上传 ≥10 秒才写入
        Json snapshot;
        if (!lan_snapshot(&snapshot)) return;
        const std::string digest = snapshot_digest(snapshot);
        const Json approvals = snapshot["approvals"].is_array() ? snapshot["approvals"] : Json::array();
        const std::string appr_key = canonical_json(approvals);
        const bool urgent = !has_last_approvals_ || appr_key != last_approvals_key_;
        if ((!has_last_digest_ || digest != last_digest_) &&
            (urgent || now - last_publish_ >= kRelayPublishMinGap)) {
            const std::string text = encrypt_text(key_, snapshot.dump());
            repo.put_text(kStatePath, text, "relay: update snapshot");
            last_digest_ = digest;
            has_last_digest_ = true;
            last_publish_ = now;
            last_approvals_key_ = appr_key;
            has_last_approvals_ = true;
            set_status(patch([&](Json& out) {
                out.set("uploaded_at", Json(now));
                out.set("last_error", Json(""));
            }));
        }

        // 4) 拉取手机端的确认结果
        if (now - last_actions_poll_ >= kPullActionsGap) {
            last_actions_poll_ = now;
            std::string text;
            if (repo.get_text(kActionsPath, &text) && truthy(text) &&
                (!has_last_actions_text_ || text != last_actions_text_)) {
                last_actions_text_ = text;
                has_last_actions_text_ = true;
                Json data;
                bool parsed = false;
                try {
                    parsed = Json::try_parse(decrypt_text(key_, text), &data, nullptr);
                } catch (const std::exception& exc) {
                    // 兼容 1.0.x 手机端：确认结果曾以明文写入
                    Json legacy;
                    if (Json::try_parse(text, &legacy, nullptr) && legacy.is_object() &&
                        legacy.contains("decisions")) {
                        data = legacy;
                        parsed = true;
                        log_info("云同步：确认消息为旧版明文，已兼容处理");
                    } else {
                        const std::string message = std::string("确认消息无法解析: ") + exc.what();
                        set_status(patch([&](Json& out) { out.set("last_error", Json(message)); }));
                        return;
                    }
                }
                if (!parsed) return;
                int applied = 0;
                for (const auto& item : data["decisions"].elements()) {
                    if (!item.is_object()) continue;
                    const std::string request_id = item["id"].as_string("");
                    if (request_id.empty() || seen_decisions_.count(request_id)) continue;
                    seen_decisions_.insert(request_id);
                    if (lan_decide_approval(request_id, item["approve"].as_bool(false))) ++applied;
                }
                if (applied) log_info("云同步：已应用手机确认 " + std::to_string(applied) + " 条");
            }
        }
    }

    std::mutex status_mutex_;
    Json status_;
    std::string written_text_;
    double written_at_ = 0.0;

    std::string priv_hex_;
    std::string key_;
    std::string peer_pub_;
    std::string pc_pub_uploaded_for_;
    std::string last_digest_;
    bool has_last_digest_ = false;
    std::string last_approvals_key_;
    bool has_last_approvals_ = false;
    std::string last_actions_text_;
    bool has_last_actions_text_ = false;
    std::set<std::string> seen_decisions_;
    double last_publish_ = 0.0;
    double last_actions_poll_ = 0.0;
    double last_phone_pub_check_ = 0.0;
};

// ===================== 服务单例 =====================
std::mutex g_service_mutex;
CloudApiService* g_cloud_service = nullptr;
RelayService* g_relay_service = nullptr;

CloudApiService* cloud_service() {
    std::lock_guard<std::mutex> guard(g_service_mutex);
    if (!g_cloud_service) g_cloud_service = new CloudApiService();
    return g_cloud_service;
}

void start_relay_service() {
    std::lock_guard<std::mutex> guard(g_service_mutex);
    if (!g_relay_service) g_relay_service = new RelayService();
    g_relay_service->start();
}

void stop_relay_service() {
    RelayService* service = nullptr;
    {
        std::lock_guard<std::mutex> guard(g_service_mutex);
        service = g_relay_service;
        g_relay_service = nullptr;
    }
    if (service) {
        service->stop();
        delete service;
    }
}

Json cloud_api_device() {
    const Json cfg = cloud_config();
    if (cfg["device_id"].as_string("").empty() || cfg["secret"].as_string("").empty()) {
        throw ApiError("not_registered", "本机尚未注册，请稍后再试");
    }
    return cfg;
}

// ===================== 默认状态 =====================
Json default_cloud_status() {
    Json out = Json::object();
    out.set("enabled", Json(false));
    out.set("reachable", Json(false));
    out.set("paired", Json(false));
    out.set("device_id", Json(""));
    out.set("base", Json(""));
    out.set("phones", Json(0));
    out.set("class_id", Json(""));
    out.set("class_name", Json(""));
    out.set("teachers", Json(0));
    out.set("parents", Json(0));
    out.set("uploaded_at", Json(0.0));
    out.set("last_error", Json(""));
    out.set("mode", Json("api"));
    return out;
}

Json default_relay_status() {
    Json out = Json::object();
    out.set("enabled", Json(false));
    out.set("paired", Json(false));
    out.set("uploaded_at", Json(0.0));
    out.set("last_error", Json(""));
    out.set("repo", Json(""));
    return out;
}

// 主界面进程没有后台服务时，读后台写下的状态文件（30 秒内有效）
Json status_from_file(const std::string& path, const Json& defaults) {
    const Json data = load_json_file(path, Json::object());
    if (data.is_object() && now_seconds() - data["ts"].as_double(0.0) < kStatusFreshWindow) {
        Json out = Json::object();
        for (const auto& item : defaults.items()) {
            out.set(item.first, data.contains(item.first) ? data[item.first] : item.second);
        }
        return out;
    }
    return defaults;
}

}  // namespace

void register_net_cloud() {
    // ---------------- 官网后端 ----------------
    register_action("net.cloud.config", [](const Json&) { return cloud_config(); });

    register_action("net.cloud.save_config", [](const Json& args) {
        return cloud_save_config(args);
    });

    register_action("net.cloud._pc_device", [](const Json&) { return cloud_api_device(); });

    register_action("net.cloud.bind_phone", [](const Json& args) {
        Json cfg = cloud_api_device();
        if (cfg["priv"].as_string("").empty()) {
            Json update = Json::object();
            update.set("priv", Json(random_priv_hex()));
            cloud_save_config(update);
            cfg = cloud_config();
        }
        Json payload = Json::object();
        payload.set("phoneId", Json(trim(arg_string(args, "phone_id", ""))));
        payload.set("pub", Json(crypto::dh_public(cfg["priv"].as_string(""))));
        payload.set("replace", Json(arg_bool(args, "replace", false)));
        const Json device = device_payload(cfg);
        try {
            return call_api(cfg, "POST", "/api/bind", &payload, &device, 8.0, "").data;
        } catch (const std::exception& exc) {
            rethrow_api(exc);
        }
    });

    register_action("net.cloud.bind_status", [](const Json& args) {
        const Json cfg = cloud_api_device();
        const Json device = device_payload(cfg);
        const std::string path = "/api/bind/" + arg_string(args, "phone_id", "") + "/" +
                                 arg_string(args, "request_id", "");
        try {
            return call_api(cfg, "GET", path, nullptr, &device, 6.0, "").data;
        } catch (const std::exception& exc) {
            rethrow_api(exc);
        }
    });

    register_action("net.cloud.start", [](const Json&) {
        cloud_service()->start();
        return Json();
    });

    register_action("net.cloud.stop", [](const Json&) {
        CloudApiService* service = nullptr;
        {
            std::lock_guard<std::mutex> guard(g_service_mutex);
            service = g_cloud_service;
            g_cloud_service = nullptr;
        }
        if (service) {
            service->stop();
            delete service;
        }
        return Json();
    });

    register_action("net.cloud.status", [](const Json&) {
        {
            std::lock_guard<std::mutex> guard(g_service_mutex);
            if (g_cloud_service) return g_cloud_service->status();
        }
        return status_from_file(cloud_status_path(), default_cloud_status());
    });

    register_action("net.cloud.forget_binding", [](const Json&) {
        // 只清设备凭据，保留密钥对，否则手机端全部失配
        Json update = Json::object();
        update.set("device_id", Json(""));
        update.set("secret", Json(""));
        return cloud_save_config(update);
    });

    register_action("net.cloud.list_phones", [](const Json&) {
        const Json cfg = cloud_config();
        if (cfg["device_id"].as_string("").empty() || cfg["secret"].as_string("").empty()) {
            return Json::array();
        }
        const Json device = device_payload(cfg);
        try {
            const Json data = call_api(cfg, "GET", "/api/pc/" + cfg["device_id"].as_string("") + "/phones",
                                       nullptr, &device, 5.0, "")
                                  .data;
            const Json* phones = data.find("phones");
            return phones && phones->is_array() ? *phones : Json::array();
        } catch (const std::exception& exc) {
            rethrow_api(exc);
        }
    });

    register_action("net.cloud.revoke_phone", [](const Json& args) {
        const Json cfg = cloud_config();
        if (cfg["device_id"].as_string("").empty() || cfg["secret"].as_string("").empty()) {
            return Json();
        }
        const Json device = device_payload(cfg);
        const std::string path = "/api/pc/" + cfg["device_id"].as_string("") + "/phones/" +
                                 arg_string(args, "phone_id", "");
        try {
            call_api(cfg, "DELETE", path, nullptr, &device, 5.0, "");
            return Json();
        } catch (const std::exception& exc) {
            rethrow_api(exc);
        }
    });

    // ---------------- Gitee 中继 ----------------
    register_action("net.relay.config", [](const Json&) { return relay_config(); });

    register_action("net.relay.save_config", [](const Json& args) {
        return relay_save_config(args);
    });

    register_action("net.relay.start", [](const Json&) {
        start_relay_service();
        return Json();
    });

    register_action("net.relay.stop", [](const Json&) {
        stop_relay_service();
        return Json();
    });

    register_action("net.relay.status", [](const Json&) {
        {
            std::lock_guard<std::mutex> guard(g_service_mutex);
            if (g_relay_service) return g_relay_service->status();
        }
        return status_from_file(relay_status_path(), default_relay_status());
    });

    register_action("net.relay._persistent_priv", [](const Json&) {
        return Json(relay_persistent_priv());
    });

    register_action("net.relay._stable_view", [](const Json& args) {
        return stable_view(arg_json(args, "snap"));
    });

    register_action("net.relay._digest", [](const Json& args) {
        return Json(snapshot_digest(arg_json(args, "snap")));
    });

    register_action("net.relay._public_value", [](const Json& args) {
        return Json(crypto::dh_public(arg_string(args, "priv", "")));
    });

    register_action("net.relay._shared_secret", [](const Json& args) {
        return Json(crypto::dh_shared(arg_string(args, "priv", ""), arg_string(args, "peer", "")));
    });

    // 以下均以十六进制字符串承载原始字节，避免 JSON 无法表示二进制
    register_action("net.relay._aes_key", [](const Json& args) {
        return Json(crypto::hex_encode(crypto::derive_key(arg_string(args, "shared", ""))));
    });

    register_action("net.relay.encrypt_text", [](const Json& args) {
        const std::string key = crypto::hex_decode(arg_string(args, "key", ""));
        return Json(encrypt_text(key, arg_string(args, "text", "")));
    });

    register_action("net.relay.decrypt_text", [](const Json& args) {
        const std::string key = crypto::hex_decode(arg_string(args, "key", ""));
        return Json(decrypt_text(key, arg_string(args, "token", "")));
    });
}

}  // namespace tt
