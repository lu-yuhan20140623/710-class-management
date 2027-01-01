#include "tt/log.hpp"

#include <chrono>
#include <cstdio>
#include <ctime>
#include <mutex>
#include <string>

#include "tt/fs.hpp"

namespace tt {
namespace {

std::mutex g_mutex;

std::string timestamp() {
    auto now = std::chrono::system_clock::now();
    std::time_t secs = std::chrono::system_clock::to_time_t(now);
    auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(now.time_since_epoch()) % 1000;
    std::tm tm_buf{};
#ifdef _WIN32
    localtime_s(&tm_buf, &secs);
#else
    localtime_r(&secs, &tm_buf);
#endif
    char buf[48];
    std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d %02d:%02d:%02d.%03lld",
                  tm_buf.tm_year + 1900, tm_buf.tm_mon + 1, tm_buf.tm_mday, tm_buf.tm_hour,
                  tm_buf.tm_min, tm_buf.tm_sec, static_cast<long long>(ms.count()));
    return buf;
}

void write_line(const char* level, const std::string& message) {
    const std::string line = timestamp() + " [" + level + "] " + message + "\n";
    std::lock_guard<std::mutex> guard(g_mutex);
    fs::append_text(fs::join(data_root().empty() ? std::string(".") : data_root(), "logs/native.log"),
                    line);
#ifndef NDEBUG
    std::fputs(line.c_str(), stderr);
#endif
}

}  // namespace

void log_info(const std::string& message) { write_line("INFO", message); }
void log_warn(const std::string& message) { write_line("WARN", message); }
void log_error(const std::string& message) { write_line("ERROR", message); }

void log_shutdown() {}

}  // namespace tt
