// HTTP 客户端：Windows 走 WinHTTP（系统 TLS）；Android 由 Kotlin 侧注入实现（OkHttp）。
#pragma once

#include <functional>
#include <map>
#include <string>

namespace tt {
namespace http {

struct Response {
    int status = 0;          // HTTP 状态码，0 表示传输层失败
    std::string body;
    std::string error;       // 传输层失败原因
    bool ok() const { return status >= 200 && status < 300; }
};

// 发送请求；timeout_ms 为整次请求超时
Response request(const std::string& method, const std::string& url, const std::string& body,
                 const std::map<std::string, std::string>& headers, int timeout_ms = 10000);

// 平台注入点（Android）：status 用 HTTP 状态码，返回体写进 body，失败时写 error
using Transport =
    std::function<Response(const std::string& method, const std::string& url,
                           const std::string& body,
                           const std::map<std::string, std::string>& headers, int timeout_ms)>;

void set_transport(Transport transport);
bool has_transport();

}  // namespace http
}  // namespace tt
