// 跨平台文件与路径工具：全部以 UTF-8 std::string 作为路径载体。
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace tt {

// 数据根目录（Windows：exe 所在目录；Android：私有 files 目录），由宿主在 init 时注入。
void set_data_root(const std::string& root);
const std::string& data_root();

namespace fs {

bool exists(const std::string& path);
bool is_dir(const std::string& path);
void ensure_dir(const std::string& path);
bool remove(const std::string& path);  // 不存在返回 false，不抛异常

// 读取文件文本；文件不存在抛 std::runtime_error
std::string read_text(const std::string& path);
// 文件不存在或读取失败时返回 fallback
std::string read_text(const std::string& path, const std::string& fallback);

// 先写临时文件再 rename，避免断电/并发读到半个文件
void write_text(const std::string& path, const std::string& data);

// 追加文本（日志用），目录不存在时自动创建
void append_text(const std::string& path, const std::string& data);

// 修改时间（毫秒）；不存在返回 0
long long mtime_ms(const std::string& path);

std::vector<std::string> list_dir(const std::string& path);

std::string join(const std::string& a, const std::string& b);
std::string parent(const std::string& path);
std::string filename(const std::string& path);
std::string stem(const std::string& path);
std::string extension(const std::string& path);

// 二进制读写（图片等）
std::string read_bytes(const std::string& path);
void write_bytes(const std::string& path, const std::string& data);

// base64（图片内联传输用）
std::string base64_encode(const std::string& raw);
std::string base64_decode(const std::string& text);

// 数据目录下常用文件路径
std::string data_file(const std::string& name);

}  // namespace fs
}  // namespace tt
