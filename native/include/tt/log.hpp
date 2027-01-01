// 极简日志：写入 <data_root>/logs/native.log，线程安全。
#pragma once

#include <string>

namespace tt {

void log_info(const std::string& message);
void log_warn(const std::string& message);
void log_error(const std::string& message);

// 关闭日志文件（进程退出前可选调用）
void log_shutdown();

}  // namespace tt
