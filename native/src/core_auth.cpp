// core/auth.py 的 C++ 实现：教师密钥（SHA256 + 随机 salt）、备份恢复、改密请求处理。
// 数据文件 password.json（{"salt","hash"}，紧凑 JSON），备份在用户目录 ClassSchedule/ 下。
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <mutex>
#include <random>
#include <stdexcept>
#include <string>
#include <thread>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif

#include "tt/api.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

namespace tt {
namespace {

const char kDefaultPassword[] = "710";
constexpr int kChangeTimeoutMs = 6000;  // 等后台响应的上限

// 密码文件损坏 / 被篡改
class PasswordFileError : public std::runtime_error {
public:
    explicit PasswordFileError(const std::string& message) : std::runtime_error(message) {}
};

std::mutex g_mutex;

// 备份内容的缓存，避免每次校验密码都重复落盘
bool g_backup_valid = false;
std::string g_backup_text;

// “锁定”句柄：持有打开的文件，其他进程无法删除 / 改名 password.json
std::fstream g_lock_stream;

std::string pw_file() { return fs::data_file("password.json"); }
std::string pw_request() { return fs::data_file(".pwd_request.json"); }
std::string pw_response() { return fs::data_file(".pwd_response.json"); }

// 备份放在用户目录，避免与安装目录里的 password.json 一起被误删
std::string backup_dir() {
    const char* base = std::getenv("LOCALAPPDATA");
    if (!base || !*base) base = std::getenv("APPDATA");
    if (base && *base) return fs::join(base, "ClassSchedule");
    const char* home = std::getenv("HOME");
    if (home && *home) return fs::join(home, ".class_schedule");
    // Android 没有 HOME，退回数据目录，避免写到根目录
    return fs::join(data_root(), ".class_schedule");
}

std::string backup_file() { return fs::join(backup_dir(), "password.bak.json"); }
std::string init_mark() { return fs::join(backup_dir(), "initialized.marker"); }

std::filesystem::path to_path(const std::string& text) {
#ifdef _WIN32
    if (text.empty()) return std::filesystem::path();
    const int size = ::MultiByteToWideChar(CP_UTF8, 0, text.data(),
                                           static_cast<int>(text.size()), nullptr, 0);
    std::wstring wide(static_cast<std::size_t>(size), L'\0');
    ::MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()), wide.data(),
                          size);
    return std::filesystem::path(wide);
#else
    return std::filesystem::path(text);
#endif
}

std::string trim(const std::string& text) {
    const char* kSpace = " \t\n\r\f\v";
    const std::size_t begin = text.find_first_not_of(kSpace);
    if (begin == std::string::npos) return std::string();
    const std::size_t end = text.find_last_not_of(kSpace);
    return text.substr(begin, end - begin + 1);
}

std::uint32_t rotr(std::uint32_t value, int bits) {
    return (value >> bits) | (value << (32 - bits));
}

// 自带的 SHA-256，避免依赖尚未实现的 crypto 模块
std::string sha256_hex(const std::string& data) {
    static const std::uint32_t kRound[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2};

    std::uint32_t h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                          0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::string message = data;
    const std::uint64_t bit_length = static_cast<std::uint64_t>(data.size()) * 8;
    message.push_back(static_cast<char>(0x80));
    while (message.size() % 64 != 56) message.push_back('\0');
    for (int shift = 56; shift >= 0; shift -= 8) {
        message.push_back(static_cast<char>((bit_length >> shift) & 0xFF));
    }

    for (std::size_t offset = 0; offset < message.size(); offset += 64) {
        std::uint32_t w[64];
        for (std::size_t i = 0; i < 16; ++i) {
            const std::size_t base = offset + i * 4;
            w[i] = (static_cast<std::uint32_t>(static_cast<unsigned char>(message[base])) << 24) |
                   (static_cast<std::uint32_t>(static_cast<unsigned char>(message[base + 1])) << 16) |
                   (static_cast<std::uint32_t>(static_cast<unsigned char>(message[base + 2])) << 8) |
                   static_cast<std::uint32_t>(static_cast<unsigned char>(message[base + 3]));
        }
        for (std::size_t i = 16; i < 64; ++i) {
            const std::uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
            const std::uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        std::uint32_t a = h[0], b = h[1], c = h[2], d = h[3];
        std::uint32_t e = h[4], f = h[5], g = h[6], hh = h[7];
        for (std::size_t i = 0; i < 64; ++i) {
            const std::uint32_t s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
            const std::uint32_t ch = (e & f) ^ ((~e) & g);
            const std::uint32_t temp1 = hh + s1 + ch + kRound[i] + w[i];
            const std::uint32_t s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
            const std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            const std::uint32_t temp2 = s0 + maj;
            hh = g;
            g = f;
            f = e;
            e = d + temp1;
            d = c;
            c = b;
            b = a;
            a = temp1 + temp2;
        }
        h[0] += a;
        h[1] += b;
        h[2] += c;
        h[3] += d;
        h[4] += e;
        h[5] += f;
        h[6] += g;
        h[7] += hh;
    }

    std::string out;
    out.reserve(64);
    char buffer[9];
    for (std::size_t i = 0; i < 8; ++i) {
        std::snprintf(buffer, sizeof(buffer), "%08x", h[i]);
        out += buffer;
    }
    return out;
}

// Python: hashlib.sha256((password + salt).encode("utf-8")).hexdigest()
std::string hash_password(const std::string& password, const std::string& salt) {
    return sha256_hex(password + salt);
}

// 等价于 hmac.compare_digest：等长时按位比较，不提前返回
bool secure_equal(const std::string& left, const std::string& right) {
    if (left.size() != right.size()) return false;
    unsigned char diff = 0;
    for (std::size_t i = 0; i < left.size(); ++i) {
        diff |= static_cast<unsigned char>(left[i] ^ right[i]);
    }
    return diff == 0;
}

std::string random_hex(std::size_t bytes) {
    static std::mutex rng_mutex;
    static std::mt19937_64 engine = [] {
        std::random_device device;
        std::uint64_t seed = (static_cast<std::uint64_t>(device()) << 32) ^ device();
        seed ^= static_cast<std::uint64_t>(std::time(nullptr)) << 17;
        return std::mt19937_64(seed);
    }();
    static const char* kHex = "0123456789abcdef";
    std::lock_guard<std::mutex> guard(rng_mutex);
    std::string out;
    out.reserve(bytes * 2);
    for (std::size_t i = 0; i < bytes; ++i) {
        const unsigned int value = static_cast<unsigned int>(engine() & 0xFF);
        out.push_back(kHex[value >> 4]);
        out.push_back(kHex[value & 0x0F]);
    }
    return out;
}

Json load_json_or(const std::string& path, const Json& fallback) {
    Json data;
    if (!Json::try_parse(fs::read_text(path, ""), &data, nullptr)) return fallback;
    return data;
}

Json pair_result(bool ok, const std::string& message) {
    Json out = Json::array();
    out.push_back(Json(ok));
    out.push_back(Json(message));
    return out;
}

// ---------------- 备份 / 恢复 ----------------
void write_backup(const std::string& text) {
    if (g_backup_valid && text == g_backup_text) return;
    try {
        fs::write_text(backup_file(), text);
        if (!fs::exists(init_mark())) fs::write_text(init_mark(), "1");
        g_backup_text = text;
        g_backup_valid = true;
    } catch (const std::exception&) {
        // 备份失败不影响主流程（Python 同样忽略 OSError）
    }
}

bool restore_from_backup(Json* out) {
    if (!fs::exists(backup_file())) return false;
    try {
        Json data;
        if (!Json::try_parse(fs::read_text(backup_file()), &data, nullptr)) return false;
        if (!data.is_object() || !data.contains("salt") || !data.contains("hash")) return false;
        fs::write_text(pw_file(), data.dump());
        if (out) *out = data;
        return true;
    } catch (const std::exception&) {
        return false;
    }
}

Json create_default() {
    const std::string salt = random_hex(16);
    Json data = Json::object();
    data.set("salt", Json(salt));
    data.set("hash", Json(hash_password(kDefaultPassword, salt)));
    const std::string text = data.dump();
    fs::write_text(pw_file(), text);
    write_backup(text);
    return data;
}

// 读取密码配置；损坏 / 被篡改时抛 PasswordFileError，绝不静默回退默认密码
Json load() {
    if (fs::exists(pw_file())) {
        std::string text;
        try {
            text = fs::read_text(pw_file());
        } catch (const std::exception& exc) {
            throw PasswordFileError(std::string("password.json 已损坏或被篡改：") + exc.what());
        }
        Json data;
        std::string error;
        if (!Json::try_parse(text, &data, &error) || !data.is_object() || !data.contains("salt") ||
            !data.contains("hash")) {
            if (error.empty()) error = "缺少 salt/hash 字段";
            throw PasswordFileError("password.json 已损坏或被篡改：" + error);
        }
        // 每次成功读取都刷新备份，保证备份始终对应当前密码
        write_backup(data.dump());
        return data;
    }

    // 密码文件被删除：优先用备份恢复，绝不静默回退到默认密码 "710"
    Json restored;
    if (restore_from_backup(&restored)) return restored;
    if (fs::exists(init_mark())) {
        throw PasswordFileError(
            "password.json 已被删除，备份也不可用。为防止他人绕过密钥，"
            "不会自动恢复默认密码；请用教师绑定手机号重置密钥。");
    }
    return create_default();
}

bool verify_password(const std::string& password) {
    if (password.empty()) return false;
    Json data;
    try {
        data = load();
    } catch (const PasswordFileError&) {
        return false;
    }
    return secure_equal(hash_password(password, data["salt"].as_string("")),
                        data["hash"].as_string(""));
}

// 与 core/roles.verify_phone 一致：读 roles.json 的 phone
bool verify_phone(const std::string& phone) {
    const Json data = load_json_or(fs::data_file("roles.json"), Json::object());
    const std::string saved = data.is_object() ? data["phone"].as_string("") : std::string();
    return !saved.empty() && secure_equal(saved, trim(phone));
}

// ---------------- 锁定句柄 ----------------
bool open_lock_stream() {
    g_lock_stream.close();
    g_lock_stream.clear();
    g_lock_stream.open(to_path(pw_file()), std::ios::in | std::ios::out | std::ios::binary);
    if (!g_lock_stream.is_open()) {
        g_lock_stream.clear();
        return false;
    }
    return true;
}

void close_lock_stream() {
    if (g_lock_stream.is_open()) {
        g_lock_stream.close();
        g_lock_stream.clear();
    }
}

std::string read_locked_text() {
    if (g_lock_stream.is_open()) {
        g_lock_stream.clear();
        g_lock_stream.seekg(0, std::ios::beg);
        return std::string((std::istreambuf_iterator<char>(g_lock_stream)),
                           std::istreambuf_iterator<char>());
    }
    return fs::read_text(pw_file());
}

// 原子写；若持有句柄则写完重新持有（Windows 上持有句柄时 rename 会失败）
void write_locked_text(const std::string& text) {
    const bool relock = g_lock_stream.is_open();
    if (relock) close_lock_stream();
    try {
        fs::write_text(pw_file(), text);
    } catch (...) {
        if (relock) open_lock_stream();
        throw;
    }
    if (relock) open_lock_stream();
    write_backup(text);
}

// 写入改密请求并等待后台响应（老流程：Windows 后台进程持有 password.json 时使用）
bool submit_request(const Json& request, std::string* message) {
    fs::remove(pw_response());
    try {
        fs::write_text(pw_request(), request.dump());
    } catch (const std::exception& exc) {
        *message = std::string("无法提交改密请求：") + exc.what();
        return false;
    }
    const std::string id = request["id"].as_string("");
    const auto deadline =
        std::chrono::steady_clock::now() + std::chrono::milliseconds(kChangeTimeoutMs);
    while (std::chrono::steady_clock::now() < deadline) {
        if (fs::exists(pw_response())) {
            Json response;
            const bool parsed = Json::try_parse(fs::read_text(pw_response(), ""), &response, nullptr);
            fs::remove(pw_response());
            fs::remove(pw_request());
            if (!parsed || !response.is_object() || response["id"].as_string("") != id) {
                *message = "后台响应异常，请重试";
                return false;
            }
            *message = response["msg"].as_string("");
            return response["ok"].as_bool();
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
    fs::remove(pw_request());
    *message = "后台服务未运行或未响应，密钥未修改";
    return false;
}

}  // namespace

void register_core_auth() {
    register_action("core.auth._hash", [](const Json& args) {
        return Json(hash_password(arg_string(args, "password", ""), arg_string(args, "salt", "")));
    });

    register_action("core.auth._load", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        try {
            return load();
        } catch (const PasswordFileError& exc) {
            throw ApiError("conflict", exc.what());
        }
    });

    register_action("core.auth._create_default", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        return create_default();
    });

    register_action("core.auth._write_backup", [](const Json& args) {
        const std::string text = arg_string(args, "text", "");
        std::lock_guard<std::mutex> guard(g_mutex);
        write_backup(text);
        return Json();
    });

    register_action("core.auth._restore_from_backup", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        Json restored;
        if (!restore_from_backup(&restored)) return Json();
        return restored;
    });

    register_action("core.auth._read_locked_text", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        return Json(read_locked_text());
    });

    register_action("core.auth._write_locked_text", [](const Json& args) {
        const std::string text = arg_string(args, "text", "");
        std::lock_guard<std::mutex> guard(g_mutex);
        write_locked_text(text);
        return Json();
    });

    register_action("core.auth.verify", [](const Json& args) {
        const std::string password = arg_string(args, "password", "");
        std::lock_guard<std::mutex> guard(g_mutex);
        return Json(verify_password(password));
    });

    register_action("core.auth.is_default", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        return Json(verify_password(kDefaultPassword));
    });

    register_action("core.auth.change_password", [](const Json& args) -> Json {
        const std::string old_password = arg_string(args, "old_password", "");
        const std::string new_password = arg_string(args, "new_password", "");
        Json request = Json::object();
        {
            std::lock_guard<std::mutex> guard(g_mutex);
            if (old_password.empty()) return pair_result(false, "请输入旧密钥");
            if (new_password.empty()) return pair_result(false, "新密钥不能为空");
            if (old_password == new_password) return pair_result(false, "新密钥不能与旧密钥相同");
            try {
                load();
            } catch (const PasswordFileError& exc) {
                return pair_result(false, exc.what());
            }
            if (!verify_password(old_password)) return pair_result(false, "旧密钥不正确");

            const std::string salt = random_hex(16);
            const std::string new_hash = hash_password(new_password, salt);
            Json payload = Json::object();
            payload.set("salt", Json(salt));
            payload.set("hash", Json(new_hash));
            try {
                write_locked_text(payload.dump());
                return pair_result(true, "密钥已更新");
            } catch (const std::exception&) {
                // 文件被后台进程独占时，退回“请求文件 + 轮询响应”的老流程
                request.set("id", Json(random_hex(8)));
                request.set("old", Json(old_password));
                request.set("salt", Json(salt));
                request.set("hash", Json(new_hash));
                request.set("time", Json(static_cast<double>(std::time(nullptr))));
            }
        }
        std::string message;
        if (submit_request(request, &message)) return pair_result(true, "密钥已更新");
        return pair_result(false, message.empty() ? "密钥未修改" : message);
    });

    register_action("core.auth.reset_password_by_phone", [](const Json& args) -> Json {
        const std::string phone = arg_string(args, "phone", "");
        const std::string new_password = arg_string(args, "new_password", "");
        Json request = Json::object();
        {
            std::lock_guard<std::mutex> guard(g_mutex);
            if (new_password.empty()) return pair_result(false, "新密钥不能为空");
            if (!verify_phone(phone)) return pair_result(false, "手机号与教师绑定的号码不一致");
            try {
                load();
            } catch (const PasswordFileError& exc) {
                return pair_result(false, exc.what());
            }

            const std::string salt = random_hex(16);
            const std::string new_hash = hash_password(new_password, salt);
            Json payload = Json::object();
            payload.set("salt", Json(salt));
            payload.set("hash", Json(new_hash));
            try {
                write_locked_text(payload.dump());
                return pair_result(true, "密钥已重置");
            } catch (const std::exception&) {
                request.set("id", Json(random_hex(8)));
                request.set("action", Json("reset_phone"));
                request.set("phone", Json(trim(phone)));
                request.set("salt", Json(salt));
                request.set("hash", Json(new_hash));
                request.set("time", Json(static_cast<double>(std::time(nullptr))));
            }
        }
        std::string message;
        if (submit_request(request, &message)) return pair_result(true, "密钥已重置");
        return pair_result(false, message.empty() ? "密钥未修改" : message);
    });

    register_action("core.auth.is_locked", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        return Json(g_lock_stream.is_open());
    });

    register_action("core.auth.lock_password_file", [](const Json&) -> Json {
        std::lock_guard<std::mutex> guard(g_mutex);
        if (g_lock_stream.is_open()) return pair_result(true, "password.json 已处于锁定状态");
        if (!fs::exists(pw_file())) {
            try {
                load();
            } catch (const PasswordFileError& exc) {
                return pair_result(false, exc.what());
            } catch (const std::exception& exc) {
                return pair_result(false, std::string("创建 password.json 失败：") + exc.what());
            }
        }
        if (!open_lock_stream()) return pair_result(false, "锁定 password.json 失败：无法打开文件");
        return pair_result(true, "password.json 已锁定（只读共享）");
    });

    register_action("core.auth.unlock_password_file", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        close_lock_stream();
        return Json();
    });

    register_action("core.auth.process_password_requests", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        if (!fs::exists(pw_request())) return Json(false);
        Json request;
        if (!Json::try_parse(fs::read_text(pw_request(), ""), &request, nullptr) ||
            !request.is_object()) {
            fs::remove(pw_request());
            return Json(false);
        }

        Json response = Json::object();
        response.set("id", Json(request["id"].as_string("")));
        response.set("ok", Json(false));
        response.set("msg", Json(""));
        try {
            Json current;
            if (!Json::try_parse(read_locked_text(), &current, nullptr) || !current.is_object()) {
                throw std::runtime_error("内容不是合法 JSON");
            }
            bool ok = false;
            std::string message;
            if (request["action"].as_string("") == "reset_phone") {
                if (!verify_phone(request["phone"].as_string(""))) {
                    message = "手机号与教师绑定的号码不一致";
                } else {
                    const std::string salt = request["salt"].as_string("");
                    const std::string new_hash = request["hash"].as_string("");
                    if (salt.empty() || new_hash.empty()) {
                        message = "请求数据不完整";
                    } else {
                        Json payload = Json::object();
                        payload.set("salt", Json(salt));
                        payload.set("hash", Json(new_hash));
                        write_locked_text(payload.dump());
                        ok = true;
                        message = "密钥已重置";
                    }
                }
            } else {
                const std::string old_password = request["old"].as_string("");
                if (!secure_equal(hash_password(old_password, current["salt"].as_string("")),
                                  current["hash"].as_string(""))) {
                    message = "旧密钥不正确";
                } else {
                    const std::string salt = request["salt"].as_string("");
                    const std::string new_hash = request["hash"].as_string("");
                    if (salt.empty() || new_hash.empty()) {
                        message = "请求数据不完整";
                    } else {
                        Json payload = Json::object();
                        payload.set("salt", Json(salt));
                        payload.set("hash", Json(new_hash));
                        write_locked_text(payload.dump());
                        ok = true;
                        message = "密钥已更新";
                    }
                }
            }
            response.set("ok", Json(ok));
            response.set("msg", Json(message));
        } catch (const std::exception& exc) {
            response.set("msg", Json(std::string("密钥文件已损坏或被篡改：") + exc.what()));
        }

        try {
            fs::write_text(pw_response(), response.dump());
            fs::remove(pw_request());
        } catch (const std::exception&) {
            // 响应写入失败时保留下次重试（Python 同样静默忽略）
        }
        return Json(true);
    });
}

}  // namespace tt
