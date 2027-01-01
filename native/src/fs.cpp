#include "tt/fs.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <system_error>

#ifdef _WIN32
#include <windows.h>
#endif

namespace tt {
namespace {

std::string g_data_root;

#ifdef _WIN32
std::wstring utf8_to_wide(const std::string& text) {
    if (text.empty()) return std::wstring();
    const int size = ::MultiByteToWideChar(CP_UTF8, 0, text.data(),
                                           static_cast<int>(text.size()), nullptr, 0);
    std::wstring wide(static_cast<std::size_t>(size), L'\0');
    ::MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                          wide.data(), size);
    return wide;
}

std::string wide_to_utf8(const std::wstring& wide) {
    if (wide.empty()) return std::string();
    const int size = ::WideCharToMultiByte(CP_UTF8, 0, wide.data(),
                                           static_cast<int>(wide.size()), nullptr, 0,
                                           nullptr, nullptr);
    std::string text(static_cast<std::size_t>(size), '\0');
    ::WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()),
                          text.data(), size, nullptr, nullptr);
    return text;
}
#endif

std::filesystem::path to_path(const std::string& text) {
#ifdef _WIN32
    return std::filesystem::path(utf8_to_wide(text));
#else
    return std::filesystem::path(text);
#endif
}

std::string from_path(const std::filesystem::path& path) {
#ifdef _WIN32
    return wide_to_utf8(path.wstring());
#else
    return path.string();
#endif
}

}  // namespace

void set_data_root(const std::string& root) {
    g_data_root = root;
    while (!g_data_root.empty() && (g_data_root.back() == '/' || g_data_root.back() == '\\')) {
        g_data_root.pop_back();
    }
    if (!g_data_root.empty()) {
        fs::ensure_dir(g_data_root);
    }
}

const std::string& data_root() { return g_data_root; }

namespace fs {

bool exists(const std::string& path) {
    std::error_code ec;
    return std::filesystem::exists(to_path(path), ec);
}

bool is_dir(const std::string& path) {
    std::error_code ec;
    return std::filesystem::is_directory(to_path(path), ec);
}

void ensure_dir(const std::string& path) {
    if (path.empty()) return;
    std::error_code ec;
    std::filesystem::create_directories(to_path(path), ec);
}

bool remove(const std::string& path) {
    std::error_code ec;
    return std::filesystem::remove(to_path(path), ec);
}

std::string read_text(const std::string& path) {
    std::ifstream in(to_path(path), std::ios::binary);
    if (!in) throw std::runtime_error("无法读取文件：" + path);
    std::string data((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return data;
}

std::string read_text(const std::string& path, const std::string& fallback) {
    std::ifstream in(to_path(path), std::ios::binary);
    if (!in) return fallback;
    return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

void write_text(const std::string& path, const std::string& data) {
    const std::string parent_dir = parent(path);
    if (!parent_dir.empty()) ensure_dir(parent_dir);
    const std::string tmp = path + ".tmp";
    {
        std::ofstream out(to_path(tmp), std::ios::binary | std::ios::trunc);
        if (!out) throw std::runtime_error("无法写入文件：" + path);
        out.write(data.data(), static_cast<std::streamsize>(data.size()));
        out.flush();
        if (!out) throw std::runtime_error("写入失败：" + path);
    }
    std::error_code ec;
    std::filesystem::rename(to_path(tmp), to_path(path), ec);
    if (ec) {
        // Windows 上目标已存在时 rename 会失败，退回覆盖写
        std::ofstream out(to_path(path), std::ios::binary | std::ios::trunc);
        if (!out) throw std::runtime_error("无法写入文件：" + path);
        out.write(data.data(), static_cast<std::streamsize>(data.size()));
        out.flush();
        std::filesystem::remove(to_path(tmp), ec);
    }
}

void append_text(const std::string& path, const std::string& data) {
    const std::string parent_dir = parent(path);
    if (!parent_dir.empty()) ensure_dir(parent_dir);
    std::ofstream out(to_path(path), std::ios::binary | std::ios::app);
    if (!out) return;
    out.write(data.data(), static_cast<std::streamsize>(data.size()));
    out.flush();
}

long long mtime_ms(const std::string& path) {
    std::error_code ec;
    auto stamp = std::filesystem::last_write_time(to_path(path), ec);
    if (ec) return 0;
    auto since = stamp.time_since_epoch();
    return std::chrono::duration_cast<std::chrono::milliseconds>(since).count();
}

std::vector<std::string> list_dir(const std::string& path) {
    std::vector<std::string> names;
    std::error_code ec;
    std::filesystem::directory_iterator it(to_path(path), ec);
    if (ec) return names;
    for (const auto& entry : it) {
        names.push_back(from_path(entry.path().filename()));
    }
    std::sort(names.begin(), names.end());
    return names;
}

std::string join(const std::string& a, const std::string& b) {
    if (a.empty()) return b;
    if (b.empty()) return a;
    if (a.back() == '/' || a.back() == '\\') return a + b;
    return a + "/" + b;
}

std::string parent(const std::string& path) { return from_path(to_path(path).parent_path()); }

std::string filename(const std::string& path) { return from_path(to_path(path).filename()); }

std::string stem(const std::string& path) { return from_path(to_path(path).stem()); }

std::string extension(const std::string& path) { return from_path(to_path(path).extension()); }

std::string read_bytes(const std::string& path) {
    std::ifstream in(to_path(path), std::ios::binary);
    if (!in) throw std::runtime_error("无法读取文件：" + path);
    return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

void write_bytes(const std::string& path, const std::string& data) {
    const std::string parent_dir = parent(path);
    if (!parent_dir.empty()) ensure_dir(parent_dir);
    std::ofstream out(to_path(path), std::ios::binary | std::ios::trunc);
    if (!out) throw std::runtime_error("无法写入文件：" + path);
    out.write(data.data(), static_cast<std::streamsize>(data.size()));
}

namespace {
const char kBase64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
}

std::string base64_encode(const std::string& raw) {
    std::string out;
    out.reserve((raw.size() + 2) / 3 * 4);
    std::size_t i = 0;
    while (i + 2 < raw.size()) {
        unsigned int v = (static_cast<unsigned char>(raw[i]) << 16) |
                         (static_cast<unsigned char>(raw[i + 1]) << 8) |
                         static_cast<unsigned char>(raw[i + 2]);
        out.push_back(kBase64[(v >> 18) & 0x3F]);
        out.push_back(kBase64[(v >> 12) & 0x3F]);
        out.push_back(kBase64[(v >> 6) & 0x3F]);
        out.push_back(kBase64[v & 0x3F]);
        i += 3;
    }
    const std::size_t rest = raw.size() - i;
    if (rest == 1) {
        unsigned int v = static_cast<unsigned char>(raw[i]) << 16;
        out.push_back(kBase64[(v >> 18) & 0x3F]);
        out.push_back(kBase64[(v >> 12) & 0x3F]);
        out += "==";
    } else if (rest == 2) {
        unsigned int v = (static_cast<unsigned char>(raw[i]) << 16) |
                         (static_cast<unsigned char>(raw[i + 1]) << 8);
        out.push_back(kBase64[(v >> 18) & 0x3F]);
        out.push_back(kBase64[(v >> 12) & 0x3F]);
        out.push_back(kBase64[(v >> 6) & 0x3F]);
        out.push_back('=');
    }
    return out;
}

std::string base64_decode(const std::string& text) {
    auto value_of = [](char ch) -> int {
        if (ch >= 'A' && ch <= 'Z') return ch - 'A';
        if (ch >= 'a' && ch <= 'z') return ch - 'a' + 26;
        if (ch >= '0' && ch <= '9') return ch - '0' + 52;
        if (ch == '+') return 62;
        if (ch == '/') return 63;
        return -1;
    };
    std::string out;
    int buffer = 0;
    int bits = 0;
    for (char ch : text) {
        int value = value_of(ch);
        if (value < 0) continue;  // 跳过 '=' 与空白
        buffer = (buffer << 6) | value;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            out.push_back(static_cast<char>((buffer >> bits) & 0xFF));
        }
    }
    return out;
}

std::string data_file(const std::string& name) { return join(data_root(), name); }

}  // namespace fs
}  // namespace tt
