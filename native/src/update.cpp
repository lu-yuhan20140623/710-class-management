// 在线更新：update/update_checker.py、update/updater.py、update/version_manager.py 的 C++ 实现。
//
// 【进度回调 → 宿主轮询】Python 的 prepare(manifest, progress, should_cancel) 用两个回调对象
// 把下载进度推给界面。C++ 侧没有回调，改为「进度对象 + 轮询」：
//   update.download_progress {}  → {"active": bool, "path": str, "done": int, "total": int,
//                                   "cancelled": bool}
//   update.cancel_download   {}  → 当前有下载在跑时置取消标记并返回 true，否则返回 false
// 宿主在后台线程调用 prepare / check_and_prepare，同时在界面线程轮询 download_progress 画进度条；
// 点「取消」时调用 cancel_download，下载收尾返回 (false, "已取消下载")。
// 注意：tt::http::request 一次性返回整个响应体、拿不到 Content-Length，无法分块上报，因此
// active 期间 done 一直是「本次请求前已下载的字节数」，响应到达后 done=total=文件总大小。
//
// 【取消语义】与 Python 一致：取消时保留 <文件>.part 供下次 Range 续传，返回 (false, "已取消下载")。
//
// 【状态文件】update_state.json（base_dir 下，保存 last_check 节流时间戳）、
// updates/pending.json（待安装更新，含 version/kind/path/sha256/notes/release_url/downloaded_at）。
// 节流：force=False 时 6 小时内不重复请求清单，只有取到清单才写 last_check。
// 下载上限 300MB；下载到 <文件>.part，续传时带 Range 头，服务器不认（返回 200）则整体重写。
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <map>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

#include "tt/api.hpp"
#include "tt/crypto.hpp"
#include "tt/fs.hpp"
#include "tt/http.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

namespace tt {
namespace {

namespace fsp = std::filesystem;

const char kRepo[] = "lu-yuhan20140623/710";
const char kManifestUrl[] = "https://gitee.com/lu-yuhan20140623/710/raw/master/update/latest.json";
#ifndef TT_APP_VERSION
#define TT_APP_VERSION "4.1.0"
#endif
#ifndef TT_RENDER_VERSION
#define TT_RENDER_VERSION "4.1.0.2"
#endif
const char kVersion[] = TT_APP_VERSION;          // 引擎版本（3 位），与 core/version.py 的 VERSION 一致
const char kRenderVersion[] = TT_RENDER_VERSION; // 本机 Windows 渲染版本（4 位）兜底，优先读 version.json
constexpr double kCheckInterval = 6 * 3600;      // 每 6 小时最多检查一次
constexpr int kHttpTimeoutMs = 10 * 1000;
constexpr int kDownloadTimeoutMs = 300 * 1000;   // 单次下载总时限
constexpr std::uintmax_t kMaxDownload = 300ull * 1024 * 1024;
constexpr std::size_t kMaxManifestBytes = 1u << 20;   // 清单只读前 1MB（对齐 Python）
constexpr std::uintmax_t kMaxUnzipBytes = 512ull * 1024 * 1024;  // 解压炸弹兜底

const char kCancelMessage[] = "已取消下载";

std::mutex g_file_mutex;      // update_state.json / pending.json
std::mutex g_progress_mutex;  // 下载进度对象

bool g_download_active = false;
bool g_download_cancel = false;
std::string g_download_path;
long long g_download_done = 0;
long long g_download_total = 0;

// ---------------- 路径 ----------------

std::string base_dir() { return data_root(); }

// 安装目录不可写（例如装在 Program Files）时退到用户目录，与 Python 一致
std::string updates_dir() {
    const std::string dir = fs::join(base_dir(), "updates");
    fs::ensure_dir(dir);
    if (fs::is_dir(dir)) return dir;
    const char* local = std::getenv("LOCALAPPDATA");
    if (local == nullptr || *local == '\0') local = std::getenv("HOME");
    if (local == nullptr || *local == '\0') return dir;
    const std::string fallback = fs::join(fs::join(local, "ClassSchedule"), "updates");
    fs::ensure_dir(fallback);
    return fallback;
}

std::string state_path() { return fs::data_file("update_state.json"); }
std::string pending_path() { return fs::join(updates_dir(), "pending.json"); }
std::string settings_path() { return fs::data_file("settings.json"); }
std::string manifest_path() { return fs::data_file("version.json"); }

// ---------------- 小工具 ----------------

std::string trim(const std::string& text) {
    const char* kSpace = " \t\n\r\f\v";
    const std::size_t begin = text.find_first_not_of(kSpace);
    if (begin == std::string::npos) return std::string();
    const std::size_t end = text.find_last_not_of(kSpace);
    return text.substr(begin, end - begin + 1);
}

std::string lower(const std::string& text) {
    std::string out = text;
    for (char& ch : out) {
        if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    }
    return out;
}

fsp::path to_path(const std::string& text) { return fsp::u8path(text); }

std::string from_path(const fsp::path& path) { return path.u8string(); }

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

// Python str() 的近似：字符串原样，数字按 JSON 文本，布尔用 True/False
std::string text_of(const Json& value) {
    if (value.is_string()) return value.as_string();
    if (value.is_number()) return value.as_string("");
    if (value.is_bool()) return value.as_bool() ? "True" : "False";
    return std::string();
}

Json pair(bool ok, const std::string& message) {
    Json out = Json::array();
    out.push_back(Json(ok));
    out.push_back(Json(message));
    return out;
}

std::string join_lines(const std::vector<std::string>& lines) {
    std::string out;
    for (std::size_t i = 0; i < lines.size(); ++i) {
        if (i) out.push_back('\n');
        out += lines[i];
    }
    return out;
}

std::string join_names(const Json& items) {
    std::string out;
    if (!items.is_array()) return out;
    for (std::size_t i = 0; i < items.size(); ++i) {
        if (i) out += "、";
        out += items[i].as_string("");
    }
    return out;
}

Json name_array(const std::vector<std::string>& names) {
    Json out = Json::array();
    for (const std::string& name : names) out.push_back(Json(name));
    return out;
}

std::vector<std::string> string_list(const Json& value) {
    std::vector<std::string> out;
    if (!value.is_array()) return out;
    for (const Json& item : value.elements()) {
        if (item.is_string()) out.push_back(item.as_string());
    }
    return out;
}

double now_seconds() {
    const auto stamp = std::chrono::system_clock::now().time_since_epoch();
    return std::chrono::duration<double>(stamp).count();
}

std::string now_local_text() {
    const std::time_t now = std::time(nullptr);
    std::tm value{};
#ifdef _WIN32
    if (localtime_s(&value, &now) != 0) return std::string();
#else
    if (localtime_r(&now, &value) == nullptr) return std::string();
#endif
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02d %02d:%02d:%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return buffer;
}

Json read_json_file(const std::string& path, const Json& fallback) {
    const std::string text = fs::read_text(path, "");
    if (text.empty()) return fallback;
    Json value;
    if (!Json::try_parse(text, &value, nullptr)) return fallback;
    return value;
}

void write_json_file(const std::string& path, const Json& data) {
    try {
        fs::write_text(path, data.dump(2));
    } catch (const std::exception& exc) {
        log_warn(std::string("写入 JSON 失败：") + path + "（" + exc.what() + "）");
    }
}

std::uintmax_t file_size(const std::string& path) {
    std::error_code ec;
    const std::uintmax_t size = fsp::file_size(to_path(path), ec);
    return ec ? 0 : size;
}

// 只能用 tt::crypto::sha256_hex（一次性算完），因此整文件读入内存
std::string sha256_of_file(const std::string& path) {
    return crypto::sha256_hex(fs::read_bytes(path));
}

void move_file(const std::string& src, const std::string& dst) {
    std::error_code ec;
    fsp::rename(to_path(src), to_path(dst), ec);
    if (!ec) return;
    fsp::copy_file(to_path(src), to_path(dst), fsp::copy_options::overwrite_existing, ec);
    if (ec) throw std::runtime_error("无法移动到目标位置：" + dst);
    fsp::remove(to_path(src), ec);
}

void copy_file_to(const std::string& src, const std::string& dst) {
    fs::ensure_dir(fs::parent(dst));
    std::error_code ec;
    fsp::copy_file(to_path(src), to_path(dst), fsp::copy_options::overwrite_existing, ec);
    if (ec) throw std::runtime_error("复制失败：" + src + " → " + dst);
}

std::string make_temp_dir(const char* prefix) {
    static std::atomic<unsigned long long> counter{0};
    std::error_code ec;
    fsp::path base = fsp::temp_directory_path(ec);
    if (ec) base = to_path(base_dir());
    for (int attempt = 0; attempt < 64; ++attempt) {
        const std::string name = std::string(prefix) + std::to_string(std::time(nullptr)) + "_" +
                                 std::to_string(counter.fetch_add(1) + 1);
        const fsp::path dir = base / fsp::u8path(name);
        std::error_code create_ec;
        if (fsp::create_directories(dir, create_ec) && !create_ec) return from_path(dir);
    }
    throw std::runtime_error("无法创建临时目录");
}

// 退出时递归删除临时目录
struct TempDirGuard {
    std::string path;
    ~TempDirGuard() {
        if (path.empty()) return;
        std::error_code ec;
        fsp::remove_all(to_path(path), ec);
    }
};

// ---------------- 版本比较 ----------------

std::vector<long long> version_tuple(const std::string& text) {
    std::vector<long long> out;
    std::size_t index = 0;
    while (index < text.size() && out.size() < 4) {
        const unsigned char ch = static_cast<unsigned char>(text[index]);
        if (ch >= '0' && ch <= '9') {
            long long value = 0;
            while (index < text.size()) {
                const unsigned char digit = static_cast<unsigned char>(text[index]);
                if (digit < '0' || digit > '9') break;
                if (value < 1000000000000LL) value = value * 10 + (digit - '0');
                ++index;
            }
            out.push_back(value);
        } else {
            ++index;
        }
    }
    if (out.empty()) out.push_back(0);
    return out;
}

bool tuple_greater(const std::vector<long long>& left, const std::vector<long long>& right) {
    const std::size_t count = std::min(left.size(), right.size());
    for (std::size_t i = 0; i < count; ++i) {
        if (left[i] != right[i]) return left[i] > right[i];
    }
    return left.size() > right.size();
}

bool is_newer(const std::string& version) {
    return tuple_greater(version_tuple(version), version_tuple(kVersion));
}

// 清单里的 Windows 渲染版本：以 site.windows_version 为准，兼容顶层 render_version
std::string remote_render_version(const Json& manifest) {
    std::string out = text_of(manifest["site"]["windows_version"]);
    if (out.empty()) out = text_of(manifest["render_version"]);
    return trim(out);
}

Json load_manifest();  // 定义在下方「代码清单」一节

// 本机已安装的 Windows 渲染版本：优先读 version.json，未打包时用编译期常量兜底
std::string local_render_version() {
    const Json manifest = load_manifest();
    std::string out = text_of(manifest["render_version"]);
    if (out.empty()) out = text_of(manifest["windows_version"]);
    if (out.empty()) out = kRenderVersion;
    return trim(out);
}

// 双版本比对：引擎版本更高，或引擎版本相同而渲染版本更高，都算需要更新
struct VersionCompare {
    bool update_available = false;
    bool engine_newer = false;
    bool render_newer = false;
    std::string local_engine = kVersion;
    std::string local_render;
    std::string remote_engine;
    std::string remote_render;
};

VersionCompare compare_versions(const Json& manifest) {
    VersionCompare out;
    out.local_render = local_render_version();
    out.remote_engine = trim(text_of(manifest["version"]));
    out.remote_render = remote_render_version(manifest);
    const std::vector<long long> local_e = version_tuple(out.local_engine);
    const std::vector<long long> remote_e = version_tuple(out.remote_engine);
    out.engine_newer = tuple_greater(remote_e, local_e);
    out.render_newer = remote_e == local_e && !out.remote_render.empty() &&
                       tuple_greater(version_tuple(out.remote_render),
                                     version_tuple(out.local_render));
    out.update_available = out.engine_newer || out.render_newer;
    return out;
}

Json version_compare_json(const Json& manifest) {
    const VersionCompare c = compare_versions(manifest);
    Json out = Json::object();
    out.set("update_available", Json(c.update_available));
    out.set("engine_newer", Json(c.engine_newer));
    out.set("render_newer", Json(c.render_newer));
    out.set("local_engine", Json(c.local_engine));
    out.set("local_render", Json(c.local_render));
    out.set("remote_engine", Json(c.remote_engine));
    out.set("remote_render", Json(c.remote_render));
    return out;
}

bool is_newer_pair(const std::string& engine, const std::string& render) {
    Json m = Json::object();
    m.set("version", Json(engine));
    if (!render.empty()) {
        Json site = Json::object();
        site.set("windows_version", Json(render));
        m.set("site", site);
    }
    return compare_versions(m).update_available;
}

Json version_tuple_json(const std::string& text) {
    Json out = Json::array();
    for (long long value : version_tuple(text)) out.push_back(Json(value));
    return out;
}

// ---------------- 状态文件 ----------------

Json state() {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    Json data = read_json_file(state_path(), Json::object());
    if (!data.is_object()) data = Json::object();
    return data;
}

void save_state(const Json& patch) {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    Json data = read_json_file(state_path(), Json::object());
    if (!data.is_object()) data = Json::object();
    if (patch.is_object()) {
        for (const auto& item : patch.items()) data.set(item.first, item.second);
    }
    write_json_file(state_path(), data);
}

// ---------------- 清单 ----------------

std::string manifest_url() {
    const Json settings = read_json_file(settings_path(), Json::object());
    const std::string url = settings["update_manifest"].as_string("");
    if (url.rfind("http://", 0) == 0 || url.rfind("https://", 0) == 0) return url;
    return kManifestUrl;
}

Json fetch_manifest() {
    std::map<std::string, std::string> headers;
    headers["User-Agent"] = std::string("ClassSchedule/") + kVersion;
    headers["Cache-Control"] = "no-cache";
    const http::Response resp = http::request("GET", manifest_url(), "", headers, kHttpTimeoutMs);
    if (!resp.ok()) return Json();  // 任何网络错误都静默
    std::string body = resp.body;
    if (body.size() > kMaxManifestBytes) body.resize(kMaxManifestBytes);
    Json data;
    if (!Json::try_parse(body, &data, nullptr)) return Json();
    if (!data.is_object() || !truthy(data["version"])) return Json();
    return data;
}

Json check(bool force) {
    const double now = now_seconds();
    if (!force) {
        const Json st = state();
        if (now - st["last_check"].as_double(0.0) < kCheckInterval) return Json();
    }
    const Json manifest = fetch_manifest();
    if (manifest.is_null()) return Json();
    Json patch = Json::object();
    patch.set("last_check", Json(now));
    save_state(patch);
    if (!compare_versions(manifest).update_available) return Json();
    return manifest;
}

// "renew" / "setup"，无可下载项返回空串
std::string choose_kind(const Json& manifest) {
    const Json setup = manifest["setup"].is_object() ? manifest["setup"] : Json::object();
    const Json renew = manifest["renew"].is_object() ? manifest["renew"] : Json::object();
    const bool same_as_previous = text_of(manifest["previous_version"]) == kVersion &&
                                  truthy(renew["url"]) && truthy(renew["sha256"]);
    if (same_as_previous && !truthy(manifest["exe_changed"])) return "renew";
    if (truthy(setup["url"]) && truthy(setup["sha256"])) return "setup";
    if (same_as_previous) return "renew";  // 没提供完整包时，增量仍可用
    return std::string();
}

// ---------------- 下载进度对象 ----------------

void begin_download(const std::string& path, long long done) {
    std::lock_guard<std::mutex> guard(g_progress_mutex);
    g_download_active = true;
    g_download_cancel = false;
    g_download_path = path;
    g_download_done = done;
    g_download_total = 0;
}

void update_download_progress(long long done, long long total) {
    std::lock_guard<std::mutex> guard(g_progress_mutex);
    g_download_done = done;
    g_download_total = total;
}

void end_download(long long done, long long total) {
    std::lock_guard<std::mutex> guard(g_progress_mutex);
    g_download_active = false;
    g_download_cancel = false;
    g_download_done = done;
    g_download_total = total;
}

bool cancel_requested() {
    std::lock_guard<std::mutex> guard(g_progress_mutex);
    return g_download_cancel;
}

Json progress_json() {
    std::lock_guard<std::mutex> guard(g_progress_mutex);
    Json out = Json::object();
    out.set("active", Json(g_download_active));
    out.set("path", Json(g_download_path));
    out.set("done", Json(g_download_done));
    out.set("total", Json(g_download_total));
    out.set("cancelled", Json(g_download_cancel));
    return out;
}

bool cancel_download() {
    std::lock_guard<std::mutex> guard(g_progress_mutex);
    if (!g_download_active) return false;
    g_download_cancel = true;
    return true;
}

// ---------------- 下载 ----------------

struct DownloadResult {
    bool ok = false;
    std::string error;
};

std::string transfer_error_text(const std::string& raw) {
    const std::string probe = lower(raw);
    if (probe.find("timeout") != std::string::npos || probe.find("timed out") != std::string::npos ||
        raw.find("超时") != std::string::npos) {
        return "下载超时（连接中断），请检查网络后重试";
    }
    return raw.empty() ? "网络请求失败" : raw;
}

// 下载到 dest，支持断点续传；用户取消时保留 .part 供下次继续
DownloadResult download(const std::string& url, const std::string& dest,
                        const std::string& expect_sha) {
    // 清单里的 sha256 可能是大写，统一转小写再比较
    const std::string expect = lower(trim(expect_sha));
    if (!expect.empty() && expect.size() != 64) {
        return {false, "清单里的 sha256 无效（可能还没上传附件）"};
    }
    const std::string tmp = dest + ".part";
    long long existing = static_cast<long long>(file_size(tmp));
    const double deadline = now_seconds() + kDownloadTimeoutMs / 1000.0;

    std::map<std::string, std::string> headers;
    headers["User-Agent"] = std::string("ClassSchedule/") + kVersion;
    if (existing > 0) headers["Range"] = "bytes=" + std::to_string(existing) + "-";

    begin_download(tmp, existing);
    http::Response resp = http::request("GET", url, "", headers, kDownloadTimeoutMs);

    if (resp.status == 416) {
        // .part 已经和远端一样大：直接校验收尾
        if (file_size(tmp) > 0) {
            if (expect.empty() || sha256_of_file(tmp) == expect) {
                end_download(static_cast<long long>(file_size(tmp)),
                             static_cast<long long>(file_size(tmp)));
                try {
                    move_file(tmp, dest);
                    return {true, std::string()};
                } catch (const std::exception& exc) {
                    return {false, exc.what()};
                }
            }
            fs::remove(tmp);
        }
        end_download(existing, 0);
        return {false, "HTTP 416"};
    }
    if (!resp.ok()) {
        end_download(existing, 0);
        if (resp.status == 0) return {false, transfer_error_text(resp.error)};
        return {false, "HTTP " + std::to_string(resp.status)};
    }

    // 服务器不认 Range（返回 200）时整体重写
    const bool resuming = existing > 0 && resp.status == 206;
    const long long base = resuming ? existing : 0;
    const long long size = base + static_cast<long long>(resp.body.size());
    if (size > static_cast<long long>(kMaxDownload)) {
        fs::remove(tmp);
        end_download(size, size);
        return {false, "安装包超过 300MB，已中止"};
    }
    try {
        if (resuming) {
            std::ofstream out(to_path(tmp), std::ios::binary | std::ios::app);
            if (!out) throw std::runtime_error("无法写入文件：" + tmp);
            out.write(resp.body.data(), static_cast<std::streamsize>(resp.body.size()));
            out.flush();
            if (!out) throw std::runtime_error("写入失败：" + tmp);
        } else {
            fs::write_bytes(tmp, resp.body);
        }
    } catch (const std::exception& exc) {
        end_download(existing, 0);
        return {false, exc.what()};
    }
    update_download_progress(size, size);

    // 已写入的部分保留，下次可从断点继续
    if (cancel_requested()) {
        end_download(size, size);
        return {false, kCancelMessage};
    }
    if (now_seconds() > deadline) {
        end_download(size, size);
        return {false, "下载超时（超过 5 分钟仍未下载完成），请检查网络后重试"};
    }
    if (!expect.empty()) {
        try {
            if (sha256_of_file(tmp) != expect) {
                fs::remove(tmp);
                end_download(size, size);
                return {false, "sha256 校验失败，文件可能损坏"};
            }
        } catch (const std::exception& exc) {
            end_download(size, size);
            return {false, exc.what()};
        }
    }
    try {
        move_file(tmp, dest);
    } catch (const std::exception& exc) {
        end_download(size, size);
        return {false, exc.what()};
    }
    end_download(size, size);
    return {true, std::string()};
}

// ---------------- 准备更新 ----------------

Json prepare(const Json& manifest) {
    const std::string kind = choose_kind(manifest);
    if (kind.empty()) return pair(false, "清单里没有可用的下载地址");
    const Json item = manifest[kind].is_object() ? manifest[kind] : Json::object();
    const std::string version = text_of(manifest["version"]);
    const std::string suffix = kind == "renew" ? ".zip" : ".exe";
    const std::string dest = fs::join(updates_dir(), version + "_" + kind + suffix);
    const std::string want = lower(trim(item["sha256"].as_string("")));
    const std::string url = item["url"].as_string("");
    if (url.empty()) return pair(false, "清单里没有可用的下载地址");

    DownloadResult result;
    if (fs::exists(dest) && sha256_of_file(dest) == want) {
        result.ok = true;
    } else {
        result = download(url, dest, item["sha256"].as_string(""));
        const std::string fallback = item["fallback_url"].as_string("");
        // 主通道（Gitee Release）没找到对应版本或下载失败，退回官网自建下载
        if (!result.ok && result.error != kCancelMessage && !fallback.empty()) {
            result = download(fallback, dest, item["sha256"].as_string(""));
        }
    }
    if (!result.ok) {
        if (result.error == kCancelMessage) return pair(false, kCancelMessage);
        return pair(false, std::string("下载") + (kind == "renew" ? "补丁" : "安装包") +
                               "失败：" + result.error);
    }

    Json pending = Json::object();
    pending.set("version", Json(version));
    pending.set("render_version", Json(remote_render_version(manifest)));
    pending.set("kind", Json(kind));
    pending.set("path", Json(dest));
    pending.set("sha256", Json(item["sha256"].as_string("")));
    pending.set("notes", Json(manifest["notes"].as_string("")));
    pending.set("release_url", Json(manifest["release_url"].as_string("")));
    pending.set("downloaded_at", Json(now_local_text()));
    {
        std::lock_guard<std::mutex> guard(g_file_mutex);
        write_json_file(pending_path(), pending);
    }
    return pair(true, "已下载 " + version + "（" + kind + "）");
}

Json load_pending() {
    Json data;
    {
        std::lock_guard<std::mutex> guard(g_file_mutex);
        data = read_json_file(pending_path(), Json());
    }
    if (!data.is_object()) return Json();
    const std::string path = data["path"].as_string("");
    if (!fs::exists(path)) return Json();
    if (!is_newer_pair(text_of(data["version"]), text_of(data["render_version"]))) return Json();
    return data;
}

void clear_pending() {
    std::lock_guard<std::mutex> guard(g_file_mutex);
    fs::remove(pending_path());
}

Json check_and_prepare(bool force) {
    try {
        const Json pending = load_pending();
        if (pending.is_object()) {
            return pair(true, "已有待安装更新 " + text_of(pending["version"]));
        }
        const Json manifest = check(force);
        if (manifest.is_null()) return pair(false, "暂无更新");
        return prepare(manifest);
    } catch (const std::exception& exc) {
        return pair(false, std::string("检查更新异常：") + exc.what());
    }
}

std::string manual_download_hint(const Json& pending) {
    std::string url = pending.is_object() ? pending["release_url"].as_string("") : std::string();
    if (url.empty()) {
        url = state()["release_url"].as_string("");
        if (url.empty()) return std::string("https://gitee.com/") + kRepo + "/releases";
    }
    return url;
}

// ---------------- 代码清单与整体哈希（version_manager） ----------------

const char* const kCodePackages[] = {"core", "store", "view", "net", "plug", "win", "update"};

std::string app_dir() {
    const std::string dir = fs::join(base_dir(), "app");
    return fs::is_dir(dir) ? dir : base_dir();
}

std::string bundle_hash(const Json& files) {
    std::vector<std::string> names = files.keys();
    std::sort(names.begin(), names.end());
    std::string payload;
    for (const std::string& name : names) {
        payload += name;
        payload.push_back('\0');
        payload += files[name].as_string("");
        payload.push_back('\n');
    }
    return crypto::sha256_hex(payload);
}

Json load_manifest() {
    const Json data = read_json_file(manifest_path(), Json());
    return data.is_object() ? data : Json();
}

// 兼容 {"a.py": "hash"} 与 {"a.py": {"sha256": "hash"}} 两种写法
Json manifest_files(const Json& manifest) {
    Json out = Json::object();
    const Json& files = manifest["files"];
    if (!files.is_object()) return out;
    for (const auto& item : files.items()) {
        out.set(item.first, item.second.is_object() ? Json(item.second["sha256"].as_string(""))
                                                   : item.second);
    }
    return out;
}

using CodeFile = std::pair<std::string, std::string>;  // 绝对路径, / 分隔的相对路径

void collect_py(const std::string& dir, const std::string& prefix, std::vector<CodeFile>* out) {
    for (const std::string& name : fs::list_dir(dir)) {
        const std::string full = fs::join(dir, name);
        if (fs::is_dir(full)) {
            if (name == "__pycache__") continue;
            collect_py(full, prefix + "/" + name, out);
        } else if (fs::extension(name) == ".py" && fs::exists(full)) {
            out->push_back({full, prefix + "/" + name});
        }
    }
}

std::vector<CodeFile> iter_code_files(const std::string& root) {
    const std::string base = root.empty() ? app_dir() : root;
    std::vector<CodeFile> out;
    for (const char* pkg : kCodePackages) {
        const std::string dir = fs::join(base, pkg);
        if (fs::is_dir(dir)) collect_py(dir, pkg, &out);
    }
    const std::string compat = fs::join(base, "compat.py");
    if (fs::exists(compat) && !fs::is_dir(compat)) out.push_back({compat, "compat.py"});
    return out;
}

Json scan_code() {
    Json out = Json::object();
    for (const CodeFile& file : iter_code_files(std::string())) {
        out.set(file.second, Json(sha256_of_file(file.first)));
    }
    return out;
}

Json status() {
    const Json manifest = load_manifest();
    const Json current = scan_code();
    const std::string current_hash = bundle_hash(current);

    Json out = Json::object();
    if (manifest.is_null()) {
        out.set("packaged", Json(false));
        out.set("version", Json(kVersion));
        out.set("render_version", Json(local_render_version()));
        out.set("current_hash", Json(current_hash));
        out.set("files", current);
        out.set("matches", Json());
        out.set("modified", Json::array());
        out.set("missing", Json::array());
        out.set("extra", Json::array());
        out.set("exe_changed", Json::array());
        return out;
    }

    const Json expected = manifest_files(manifest);
    std::vector<std::string> modified;
    std::vector<std::string> missing;
    std::vector<std::string> extra;
    std::vector<std::string> exe_changed;
    for (const auto& item : expected.items()) {
        const Json* found = current.find(item.first);
        if (found == nullptr) {
            missing.push_back(item.first);
        } else if (found->as_string("") != item.second.as_string("")) {
            modified.push_back(item.first);
        }
    }
    for (const auto& item : current.items()) {
        if (!expected.contains(item.first)) extra.push_back(item.first);
    }
    for (const auto& item : manifest["exe"].items()) {
        const std::string file = fs::join(base_dir(), item.first);
        if (!fs::exists(file) || sha256_of_file(file) != item.second.as_string("")) {
            exe_changed.push_back(item.first);
        }
    }
    std::sort(modified.begin(), modified.end());
    std::sort(missing.begin(), missing.end());
    std::sort(extra.begin(), extra.end());
    std::sort(exe_changed.begin(), exe_changed.end());

    const std::string bundle = manifest["bundle_hash"].as_string("");
    out.set("packaged", Json(true));
    out.set("version", manifest.contains("version") ? manifest["version"] : Json(kVersion));
    out.set("render_version", local_render_version());
    out.set("bundle_hash", Json(bundle));
    out.set("current_hash", Json(current_hash));
    out.set("files", current);
    out.set("matches", Json(modified.empty() && missing.empty() && current_hash == bundle));
    out.set("modified", name_array(modified));
    out.set("missing", name_array(missing));
    out.set("extra", name_array(extra));
    out.set("exe_changed", name_array(exe_changed));
    return out;
}

std::string describe() {
    const Json st = status();
    std::vector<std::string> lines;
    lines.push_back("课程表 " + text_of(st["version"]) + "（引擎版本） / " +
                    text_of(st["render_version"]) + "（渲染版本）");
    lines.push_back("安装目录：" + base_dir());
    if (!st["packaged"].as_bool()) {
        lines.push_back("代码校验：未打包（开发模式，无 version.json）");
        lines.push_back("当前代码哈希：" + st["current_hash"].as_string(""));
        return join_lines(lines);
    }
    if (st["matches"].as_bool()) {
        lines.push_back("代码校验：通过（" + text_of(st["version"]) + "）");
    } else {
        lines.push_back("代码校验：未通过（文件被修改或缺失）");
        if (st["modified"].size()) lines.push_back("  已修改：" + join_names(st["modified"]));
        if (st["missing"].size()) lines.push_back("  缺失：" + join_names(st["missing"]));
        if (st["extra"].size()) lines.push_back("  额外：" + join_names(st["extra"]));
    }
    lines.push_back("整包哈希：" + st["current_hash"].as_string(""));
    const std::string bundle = st["bundle_hash"].as_string("");
    if (!bundle.empty() && bundle != st["current_hash"].as_string("")) {
        lines.push_back("发布哈希：" + bundle);
    }
    if (st["exe_changed"].size()) {
        lines.push_back("运行文件：有更新（" + join_names(st["exe_changed"]) + "）");
    } else {
        lines.push_back("运行文件：一致");
    }
    return join_lines(lines);
}

// ---------------- ZIP 解压（自带 inflate，避免引入第三方库） ----------------

class BitReader {
public:
    BitReader(const unsigned char* data, std::size_t size) : data_(data), size_(size) {}

    int bit() {
        if (count_ == 0) {
            if (pos_ >= size_) return -1;
            buffer_ = data_[pos_++];
            count_ = 8;
        }
        const int value = static_cast<int>(buffer_ & 1u);
        buffer_ >>= 1;
        --count_;
        return value;
    }

    int bits(int count) {
        int value = 0;
        for (int i = 0; i < count; ++i) {
            const int next = bit();
            if (next < 0) return -1;
            value |= next << i;
        }
        return value;
    }

    // 存储块前必须字节对齐
    int byte() {
        count_ = 0;
        if (pos_ >= size_) return -1;
        return data_[pos_++];
    }

private:
    const unsigned char* data_;
    std::size_t size_;
    std::size_t pos_ = 0;
    unsigned int buffer_ = 0;
    int count_ = 0;
};

struct Huffman {
    short count_[16] = {0};
    short symbol_[288] = {0};
    bool build(const short* lengths, int count);
    int decode(BitReader& reader) const;
};

bool Huffman::build(const short* lengths, int count) {
    for (int i = 0; i < 16; ++i) count_[i] = 0;
    for (int i = 0; i < count; ++i) ++count_[lengths[i]];
    if (count_[0] == count) return true;  // 全部长度为 0：没有符号
    int left = 1;
    for (int len = 1; len < 16; ++len) {
        left <<= 1;
        left -= count_[len];
        if (left < 0) return false;  // 码表超额
    }
    short offsets[16] = {0};
    for (int len = 1; len < 15; ++len) offsets[len + 1] = offsets[len] + count_[len];
    for (int i = 0; i < count; ++i) {
        if (lengths[i] != 0) symbol_[offsets[lengths[i]]++] = static_cast<short>(i);
    }
    return true;
}

int Huffman::decode(BitReader& reader) const {
    int code = 0;
    int first = 0;
    int index = 0;
    for (int len = 1; len < 16; ++len) {
        const int next = reader.bit();
        if (next < 0) return -1;
        code |= next;
        const int count = count_[len];
        if (code - count < first) return symbol_[index + (code - first)];
        index += count;
        first += count;
        first <<= 1;
        code <<= 1;
    }
    return -1;
}

// raw deflate 解压（不依赖 zlib）
bool inflate_raw(const unsigned char* data, std::size_t size, std::size_t expect, std::string* out,
                 std::string* err) {
    static const short kLenBase[29] = {3,  4,  5,  6,  7,  8,  9,  10, 11,  13,  15,  17,  19, 23, 27,
                                       31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258};
    static const short kLenExtra[29] = {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2,
                                        2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0};
    static const short kDistBase[30] = {1,    2,    3,    4,    5,    7,     9,     13,   17,
                                        25,   33,   49,   65,   97,   129,   193,   257,  385,
                                        513,  769,  1025, 1537, 2049, 3073,  4097,  6145, 8193,
                                        12289, 16385, 24577};
    static const short kDistExtra[30] = {0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6,
                                         6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13};
    static const short kOrder[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};

    BitReader reader(data, size);
    out->clear();
    out->reserve(expect > 0 && expect < (16u << 20) ? expect : 4096);

    int last = 0;
    while (!last) {
        last = reader.bit();
        if (last < 0) {
            *err = "deflate 数据意外结束";
            return false;
        }
        const int type = reader.bits(2);
        if (type < 0) {
            *err = "deflate 数据意外结束";
            return false;
        }
        if (type == 0) {  // 存储块
            const int length = reader.bits(16);
            const int nlength = reader.bits(16);
            if (length < 0 || nlength < 0) {
                *err = "deflate 数据意外结束";
                return false;
            }
            if ((length ^ 0xFFFF) != nlength) {
                *err = "deflate 存储块长度校验失败";
                return false;
            }
            for (int i = 0; i < length; ++i) {
                const int value = reader.byte();
                if (value < 0) {
                    *err = "deflate 数据意外结束";
                    return false;
                }
                out->push_back(static_cast<char>(value));
            }
            continue;
        }
        if (type == 3) {
            *err = "deflate 块类型无效";
            return false;
        }

        Huffman lencode;
        Huffman distcode;
        if (type == 1) {  // 固定码表
            short lengths[288];
            for (int i = 0; i < 144; ++i) lengths[i] = 8;
            for (int i = 144; i < 256; ++i) lengths[i] = 9;
            for (int i = 256; i < 280; ++i) lengths[i] = 7;
            for (int i = 280; i < 288; ++i) lengths[i] = 8;
            short dist_lengths[30];
            for (int i = 0; i < 30; ++i) dist_lengths[i] = 5;
            if (!lencode.build(lengths, 288) || !distcode.build(dist_lengths, 30)) {
                *err = "deflate 固定码表非法";
                return false;
            }
        } else {  // 动态码表
            int nlen = reader.bits(5);
            int ndist = reader.bits(5);
            int ncode = reader.bits(4);
            if (nlen < 0 || ndist < 0 || ncode < 0) {
                *err = "deflate 数据意外结束";
                return false;
            }
            nlen += 257;
            ndist += 1;
            ncode += 4;
            if (nlen > 286 || ndist > 30) {
                *err = "deflate 码表不合法";
                return false;
            }
            short lengths[320] = {0};
            for (int i = 0; i < ncode; ++i) {
                const int value = reader.bits(3);
                if (value < 0) {
                    *err = "deflate 数据意外结束";
                    return false;
                }
                lengths[kOrder[i]] = static_cast<short>(value);
            }
            Huffman codecode;
            if (!codecode.build(lengths, 19)) {
                *err = "deflate 码长码表非法";
                return false;
            }
            int index = 0;
            while (index < nlen + ndist) {
                const int symbol = codecode.decode(reader);
                if (symbol < 0) {
                    *err = "deflate 数据损坏";
                    return false;
                }
                if (symbol < 16) {
                    lengths[index++] = static_cast<short>(symbol);
                    continue;
                }
                short length = 0;
                int repeat = 0;
                if (symbol == 16) {
                    if (index == 0) {
                        *err = "deflate 重复码缺少前值";
                        return false;
                    }
                    length = lengths[index - 1];
                    const int extra = reader.bits(2);
                    if (extra < 0) {
                        *err = "deflate 数据意外结束";
                        return false;
                    }
                    repeat = 3 + extra;
                } else if (symbol == 17) {
                    const int extra = reader.bits(3);
                    if (extra < 0) {
                        *err = "deflate 数据意外结束";
                        return false;
                    }
                    repeat = 3 + extra;
                } else {
                    const int extra = reader.bits(7);
                    if (extra < 0) {
                        *err = "deflate 数据意外结束";
                        return false;
                    }
                    repeat = 11 + extra;
                }
                if (index + repeat > nlen + ndist) {
                    *err = "deflate 码长溢出";
                    return false;
                }
                while (repeat-- > 0) lengths[index++] = length;
            }
            if (lengths[256] == 0) {
                *err = "deflate 缺少块结束码";
                return false;
            }
            if (!lencode.build(lengths, nlen) || !distcode.build(lengths + nlen, ndist)) {
                *err = "deflate 码表非法";
                return false;
            }
        }

        while (true) {
            const int symbol = lencode.decode(reader);
            if (symbol < 0) {
                *err = "deflate 数据损坏";
                return false;
            }
            if (symbol < 256) {
                out->push_back(static_cast<char>(symbol));
            } else if (symbol == 256) {
                break;
            } else {
                const int code = symbol - 257;
                if (code >= 29) {
                    *err = "deflate 长度码无效";
                    return false;
                }
                const int len_extra = reader.bits(kLenExtra[code]);
                if (len_extra < 0) {
                    *err = "deflate 数据意外结束";
                    return false;
                }
                const std::size_t length = static_cast<std::size_t>(kLenBase[code] + len_extra);
                const int dist_symbol = distcode.decode(reader);
                if (dist_symbol < 0 || dist_symbol >= 30) {
                    *err = "deflate 距离码无效";
                    return false;
                }
                const int dist_extra = reader.bits(kDistExtra[dist_symbol]);
                if (dist_extra < 0) {
                    *err = "deflate 数据意外结束";
                    return false;
                }
                const std::size_t distance =
                    static_cast<std::size_t>(kDistBase[dist_symbol] + dist_extra);
                if (distance > out->size()) {
                    *err = "deflate 回溯距离越界";
                    return false;
                }
                for (std::size_t i = 0; i < length; ++i) {
                    out->push_back((*out)[out->size() - distance]);
                }
            }
            if (out->size() > kMaxUnzipBytes || (expect > 0 && out->size() > expect)) {
                *err = "解压后大小超出预期";
                return false;
            }
        }
    }
    if (expect > 0 && out->size() != expect) {
        *err = "解压后大小与 zip 记录不一致";
        return false;
    }
    return true;
}

std::uint32_t u32_at(const std::string& data, std::size_t offset) {
    if (offset + 4 > data.size()) return 0;
    return static_cast<std::uint32_t>(static_cast<unsigned char>(data[offset])) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(data[offset + 1])) << 8) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(data[offset + 2])) << 16) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(data[offset + 3])) << 24);
}

std::uint32_t u16_at(const std::string& data, std::size_t offset) {
    if (offset + 2 > data.size()) return 0;
    return static_cast<std::uint32_t>(static_cast<unsigned char>(data[offset])) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(data[offset + 1])) << 8);
}

// 只允许相对路径，防止补丁包写到解压目录之外
bool safe_entry_name(const std::string& name) {
    if (name.empty()) return false;
    if (name[0] == '/' || name[0] == '\\') return false;
    if (name.size() > 1 && name[1] == ':') return false;
    std::size_t start = 0;
    while (start <= name.size()) {
        const std::size_t end = name.find_first_of("/\\", start);
        const std::string part = name.substr(start, end == std::string::npos ? std::string::npos
                                                                             : end - start);
        if (part == "..") return false;
        if (end == std::string::npos) break;
        start = end + 1;
    }
    return true;
}

bool extract_zip(const std::string& zip_path, const std::string& dest_dir, std::string* err) {
    std::string data;
    try {
        data = fs::read_bytes(zip_path);
    } catch (const std::exception& exc) {
        *err = exc.what();
        return false;
    }
    if (data.size() < 22) {
        *err = "补丁包不是有效的 zip";
        return false;
    }
    // 末尾中央目录结束记录（EOCD）
    std::size_t eocd = std::string::npos;
    const std::size_t floor = data.size() > (22 + 65535) ? data.size() - (22 + 65535) : 0;
    for (std::size_t i = data.size() - 22 + 1; i > floor;) {
        --i;
        if (u32_at(data, i) == 0x06054b50u) {
            eocd = i;
            break;
        }
    }
    if (eocd == std::string::npos) {
        *err = "补丁包不是有效的 zip";
        return false;
    }
    const std::size_t count = u16_at(data, eocd + 10);
    std::size_t pos = u32_at(data, eocd + 16);
    for (std::size_t index = 0; index < count; ++index) {
        if (u32_at(data, pos) != 0x02014b50u) {
            *err = "zip 中央目录损坏";
            return false;
        }
        const std::size_t method = u16_at(data, pos + 10);
        const std::size_t comp_size = u32_at(data, pos + 20);
        const std::size_t raw_size = u32_at(data, pos + 24);
        const std::size_t name_len = u16_at(data, pos + 28);
        const std::size_t extra_len = u16_at(data, pos + 30);
        const std::size_t comment_len = u16_at(data, pos + 32);
        const std::size_t local = u32_at(data, pos + 42);
        if (pos + 46 + name_len > data.size()) {
            *err = "zip 中央目录损坏";
            return false;
        }
        std::string name = data.substr(pos + 46, name_len);
        pos += 46 + name_len + extra_len + comment_len;
        if (!name.empty() && name.back() == '/') continue;  // 目录项
        std::replace(name.begin(), name.end(), '\\', '/');
        if (!safe_entry_name(name)) {
            *err = "zip 内含非法路径：" + name;
            return false;
        }
        if (u32_at(data, local) != 0x04034b50u) {
            *err = "zip 局部文件头损坏";
            return false;
        }
        const std::size_t local_name = u16_at(data, local + 26);
        const std::size_t local_extra = u16_at(data, local + 28);
        const std::size_t start = local + 30 + local_name + local_extra;
        if (start + comp_size > data.size()) {
            *err = "zip 数据越界";
            return false;
        }
        std::string content;
        if (method == 0) {
            content = data.substr(start, comp_size);
        } else if (method == 8) {
            std::string why;
            if (!inflate_raw(reinterpret_cast<const unsigned char*>(data.data()) + start, comp_size,
                             raw_size, &content, &why)) {
                *err = "解压 " + name + " 失败：" + why;
                return false;
            }
        } else {
            *err = "不支持的压缩方式（" + std::to_string(method) + "）：" + name;
            return false;
        }
        const std::string out_path = fs::join(dest_dir, name);
        fs::ensure_dir(fs::parent(out_path));
        try {
            fs::write_bytes(out_path, content);
        } catch (const std::exception& exc) {
            *err = exc.what();
            return false;
        }
    }
    return true;
}

// ---------------- 应用补丁 ----------------

Json apply_patch(const std::string& patch_path) {
    const std::string src_zip = patch_path;
    if (!fs::exists(src_zip)) return pair(false, "补丁文件不存在：" + src_zip);

    TempDirGuard tmp_guard;
    TempDirGuard backup_guard;
    const std::string target = app_dir();
    fs::ensure_dir(target);
    const std::string old_manifest = manifest_path();
    try {
        tmp_guard.path = make_temp_dir("cs_patch_");
        backup_guard.path = make_temp_dir("cs_backup_");
        const std::string tmp = tmp_guard.path;
        const std::string backup = backup_guard.path;

        std::string why;
        if (!extract_zip(src_zip, tmp, &why)) {
            return pair(false, std::string("补丁应用失败：") + why + "\n请使用完整安装包覆盖。");
        }
        const std::string patch_file = fs::join(tmp, "patch.json");
        const std::string payload = fs::join(tmp, "app");
        const std::string new_manifest = fs::join(tmp, "version.json");
        if (!fs::exists(patch_file) || !fs::is_dir(payload) || !fs::exists(new_manifest)) {
            return pair(false, "补丁格式错误：需要 patch.json、version.json 和 app/ 目录");
        }

        const Json patch = read_json_file(patch_file, Json::object());
        const Json before = status();
        const bool incremental = before["current_hash"].as_string("") == patch["base_hash"].as_string("");
        const Json new_manifest_data = read_json_file(new_manifest, Json::object());
        const Json full_expected = manifest_files(new_manifest_data);

        // 备份当前代码与清单，校验失败时回滚（保留 core/ view/ 等子目录结构）
        std::vector<std::string> backed;
        for (const CodeFile& file : iter_code_files(target)) {
            copy_file_to(file.first, fs::join(backup, file.second));
            backed.push_back(file.second);
        }
        if (fs::exists(old_manifest)) copy_file_to(old_manifest, fs::join(backup, "version.json"));

        Json after;
        try {
            std::vector<std::string> names = string_list(patch["changed"]);
            for (const std::string& name : string_list(patch["added"])) {
                if (std::find(names.begin(), names.end(), name) == names.end()) names.push_back(name);
            }
            for (const std::string& name : names) {
                const std::string from = fs::join(payload, name);
                if (fs::exists(from)) copy_file_to(from, fs::join(target, name));
            }
            for (const std::string& name : string_list(patch["removed"])) {
                fs::remove(fs::join(target, name));
            }

            // 清掉新版本清单之外的多余 .py（老版本残留会让整包哈希永远对不上）
            if (!full_expected.empty()) {
                for (const CodeFile& file : iter_code_files(target)) {
                    if (!full_expected.contains(file.second)) fs::remove(file.first);
                }
            }

            // 以新版本的完整清单校验，不能只看补丁里带的文件
            std::string bad;
            for (const auto& item : full_expected.items()) {
                const std::string file = fs::join(target, item.first);
                if (!fs::exists(file) || sha256_of_file(file) != item.second.as_string("")) {
                    if (!bad.empty()) bad += "、";
                    bad += item.first;
                }
            }
            if (!bad.empty()) throw std::runtime_error("文件校验失败：" + bad);

            copy_file_to(new_manifest, old_manifest);

            after = status();
            if (!after["matches"].as_bool()) {
                const std::string current = after["current_hash"].as_string("");
                throw std::runtime_error("更新后整包哈希不一致：当前 " + current.substr(0, 12) +
                                         "，应为 " +
                                         after["bundle_hash"].as_string("").substr(0, 12));
            }
        } catch (const std::exception&) {
            for (const CodeFile& file : iter_code_files(target)) fs::remove(file.first);
            for (const std::string& rel : backed) {
                const std::string from = fs::join(backup, rel);
                if (fs::exists(from)) copy_file_to(from, fs::join(target, rel));
            }
            const std::string backup_manifest = fs::join(backup, "version.json");
            if (fs::exists(backup_manifest)) copy_file_to(backup_manifest, old_manifest);
            throw;
        }

        const std::string mode = incremental ? "增量更新" : "整包替换";
        std::vector<std::string> lines;
        lines.push_back("补丁应用成功（" + mode + "）：" +
                        (text_of(before["version"]).empty() ? "未知" : text_of(before["version"])) +
                        " → " + text_of(after["version"]));
        if (truthy(patch["exe_changed"])) {
            lines.push_back("注意：运行文件（exe）也有更新，代码已替换，建议使用完整安装包覆盖 exe。");
        }
        return pair(true, join_lines(lines));
    } catch (const std::exception& exc) {
        return pair(false, std::string("补丁应用失败：") + exc.what() + "\n请使用完整安装包覆盖。");
    }
}

}  // namespace

void register_update() {
    // ---------- update_checker ----------
    register_action("update.version_tuple", [](const Json& args) {
        return version_tuple_json(arg_string(args, "text", ""));
    });
    register_action("update.is_newer",
                    [](const Json& args) { return Json(is_newer(arg_string(args, "version", ""))); });
    register_action("update.compare_versions", [](const Json& args) {
        return version_compare_json(arg_json(args, "manifest"));
    });
    register_action("update.local_versions", [](const Json&) {
        Json out = Json::object();
        out.set("engine", Json(kVersion));
        out.set("render", Json(local_render_version()));
        return out;
    });
    register_action("update.manifest_url", [](const Json&) { return Json(manifest_url()); });
    register_action("update.fetch_manifest", [](const Json&) { return fetch_manifest(); });
    register_action("update.check",
                    [](const Json& args) { return check(arg_bool(args, "force", false)); });
    register_action("update.choose_kind", [](const Json& args) {
        const std::string kind = choose_kind(arg_json(args, "manifest"));
        return kind.empty() ? Json() : Json(kind);
    });
    register_action("update.prepare",
                    [](const Json& args) { return prepare(arg_json(args, "manifest")); });
    register_action("update.check_and_prepare", [](const Json& args) {
        return check_and_prepare(arg_bool(args, "force", false));
    });
    register_action("update.auto_check_background", [](const Json& args) {
        return check_and_prepare(arg_bool(args, "force", false));
    });
    register_action("update.load_pending", [](const Json&) { return load_pending(); });
    register_action("update.clear_pending", [](const Json&) {
        clear_pending();
        return Json();
    });
    register_action("update.manual_download_hint", [](const Json& args) {
        const Json* pending = args.find("pending");
        return Json(manual_download_hint(pending ? *pending : Json()));
    });
    register_action("update.sha256_file",
                    [](const Json& args) { return Json(sha256_of_file(arg_string(args, "path"))); });

    // ---------- 下载进度（替代 Python 的 progress / should_cancel 回调） ----------
    register_action("update.download_progress", [](const Json&) { return progress_json(); });
    register_action("update.cancel_download",
                    [](const Json&) { return Json(cancel_download()); });

    // ---------- updater ----------
    register_action("update.apply_patch", [](const Json& args) {
        return apply_patch(arg_string(args, "patch_path", ""));
    });

    // ---------- version_manager ----------
    register_action("update.version.base_dir", [](const Json&) { return Json(base_dir()); });
    register_action("update.version.app_dir", [](const Json&) { return Json(app_dir()); });
    register_action("update.version.manifest_path", [](const Json&) { return Json(manifest_path()); });
    register_action("update.version.sha256_file",
                    [](const Json& args) { return Json(sha256_of_file(arg_string(args, "path"))); });
    register_action("update.version.bundle_hash",
                    [](const Json& args) { return Json(bundle_hash(arg_json(args, "files"))); });
    register_action("update.version.load_manifest", [](const Json&) { return load_manifest(); });
    register_action("update.version.manifest_files", [](const Json& args) {
        return manifest_files(arg_json(args, "manifest"));
    });
    register_action("update.version.iter_code_files", [](const Json& args) {
        Json out = Json::array();
        for (const CodeFile& file : iter_code_files(arg_string(args, "root", ""))) {
            Json item = Json::array();
            item.push_back(Json(file.first));
            item.push_back(Json(file.second));
            out.push_back(item);
        }
        return out;
    });
    register_action("update.version.scan_code", [](const Json&) { return scan_code(); });
    register_action("update.version.status", [](const Json&) { return status(); });
    register_action("update.version.describe", [](const Json&) { return Json(describe()); });
}

}  // namespace tt
