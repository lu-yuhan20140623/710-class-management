// http.hpp 的实现：Windows 用 WinHTTP（走系统 TLS 栈），其它平台用注入的 transport。
#include "tt/http.hpp"

#include <exception>
#include <mutex>
#include <string>

#if defined(_WIN32)
#  ifndef WIN32_LEAN_AND_MEAN
#    define WIN32_LEAN_AND_MEAN
#  endif
#  ifndef NOMINMAX
#    define NOMINMAX
#  endif
#  include <windows.h>
#  include <winhttp.h>
#endif

namespace tt {
namespace http {
namespace {

std::mutex g_mutex;
Transport g_transport;

#if defined(_WIN32)

std::wstring to_wide(const std::string& text) {
    if (text.empty()) return std::wstring();
    const int count = MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                          nullptr, 0);
    if (count <= 0) return std::wstring();
    std::wstring out(static_cast<std::size_t>(count), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()), &out[0], count);
    return out;
}

std::string last_error_text(const char* step) {
    return std::string(step) + " 失败（WinHTTP 错误 " + std::to_string(GetLastError()) + "）";
}

// WinHTTP 句柄的 RAII 包装
class Handle {
public:
    Handle() = default;
    explicit Handle(HINTERNET value) : value_(value) {}
    ~Handle() {
        if (value_) WinHttpCloseHandle(value_);
    }
    Handle(const Handle&) = delete;
    Handle& operator=(const Handle&) = delete;
    HINTERNET get() const { return value_; }
    explicit operator bool() const { return value_ != nullptr; }

private:
    HINTERNET value_ = nullptr;
};

struct ParsedUrl {
    bool secure = true;
    std::string host;
    INTERNET_PORT port = 0;
    std::string path = "/";
};

bool parse_url(const std::string& url, ParsedUrl* out) {
    const std::size_t scheme_end = url.find("://");
    if (scheme_end == std::string::npos) return false;
    std::string scheme = url.substr(0, scheme_end);
    for (char& ch : scheme) {
        if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    }
    if (scheme != "https" && scheme != "http") return false;
    out->secure = scheme == "https";
    const std::string rest = url.substr(scheme_end + 3);
    const std::size_t path_start = rest.find_first_of("/?");
    std::string authority = path_start == std::string::npos ? rest : rest.substr(0, path_start);
    out->path = path_start == std::string::npos ? "/" : rest.substr(path_start);
    if (!out->path.empty() && out->path[0] == '?') out->path = "/" + out->path;
    const std::size_t colon = authority.rfind(':');
    if (colon != std::string::npos) {
        out->port = static_cast<INTERNET_PORT>(std::atoi(authority.c_str() + colon + 1));
        authority = authority.substr(0, colon);
    }
    if (out->port == 0) out->port = out->secure ? 443 : 80;
    out->host = authority;
    return !out->host.empty();
}

Response winhttp_request(const std::string& method, const std::string& url,
                         const std::string& body,
                         const std::map<std::string, std::string>& headers, int timeout_ms) {
    Response response;
    ParsedUrl parsed;
    if (!parse_url(url, &parsed)) {
        response.error = "URL 不合法：" + url;
        return response;
    }
    const int timeout = timeout_ms > 0 ? timeout_ms : 10000;
    Handle session(WinHttpOpen(L"ClassSchedulePC/1.0", WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
                               WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0));
    if (!session) {
        response.error = last_error_text("WinHttpOpen");
        return response;
    }
    WinHttpSetTimeouts(session.get(), timeout, timeout, timeout, timeout);

    const std::wstring host = to_wide(parsed.host);
    Handle connect(WinHttpConnect(session.get(), host.c_str(), parsed.port, 0));
    if (!connect) {
        response.error = last_error_text("WinHttpConnect");
        return response;
    }

    const std::wstring method_wide = to_wide(method);
    const std::wstring path_wide = to_wide(parsed.path);
    Handle request(WinHttpOpenRequest(connect.get(), method_wide.c_str(), path_wide.c_str(), nullptr,
                                     WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES,
                                     parsed.secure ? WINHTTP_FLAG_SECURE : 0));
    if (!request) {
        response.error = last_error_text("WinHttpOpenRequest");
        return response;
    }

    // 与 Python urllib 一致：跟随 3xx 重定向
    DWORD redirect_policy = WINHTTP_OPTION_REDIRECT_POLICY_ALWAYS;
    WinHttpSetOption(request.get(), WINHTTP_OPTION_REDIRECT_POLICY, &redirect_policy,
                     sizeof(redirect_policy));

    std::string header_block;
    for (const auto& item : headers) {
        if (item.first.empty()) continue;
        header_block += item.first + ": " + item.second + "\r\n";
    }
    if (!header_block.empty()) {
        const std::wstring wide_headers = to_wide(header_block);
        WinHttpAddRequestHeaders(request.get(), wide_headers.c_str(),
                                 static_cast<DWORD>(wide_headers.size()),
                                 WINHTTP_ADDREQ_FLAG_ADD | WINHTTP_ADDREQ_FLAG_REPLACE);
    }

    void* body_data = body.empty() ? WINHTTP_NO_REQUEST_DATA
                                   : const_cast<char*>(body.data());
    if (!WinHttpSendRequest(request.get(), WINHTTP_NO_ADDITIONAL_HEADERS, 0, body_data,
                            static_cast<DWORD>(body.size()), static_cast<DWORD>(body.size()),
                            0)) {
        response.error = last_error_text("WinHttpSendRequest");
        return response;
    }
    if (!WinHttpReceiveResponse(request.get(), nullptr)) {
        response.error = last_error_text("WinHttpReceiveResponse");
        return response;
    }

    DWORD status = 0;
    DWORD status_size = sizeof(status);
    if (WinHttpQueryHeaders(request.get(),
                            WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                            WINHTTP_HEADER_NAME_BY_INDEX, &status, &status_size,
                            WINHTTP_NO_HEADER_INDEX)) {
        response.status = static_cast<int>(status);
    } else {
        response.error = last_error_text("WinHttpQueryHeaders");
        return response;
    }

    DWORD available = 0;
    while (WinHttpQueryDataAvailable(request.get(), &available) && available > 0) {
        std::string chunk(available, '\0');
        DWORD received = 0;
        if (!WinHttpReadData(request.get(), &chunk[0], available, &received)) {
            response.error = last_error_text("WinHttpReadData");
            return response;
        }
        if (received == 0) break;
        response.body.append(chunk.data(), received);
    }
    return response;
}

#endif  // _WIN32

}  // namespace

Response request(const std::string& method, const std::string& url, const std::string& body,
                 const std::map<std::string, std::string>& headers, int timeout_ms) {
    Transport transport;
    {
        std::lock_guard<std::mutex> guard(g_mutex);
        transport = g_transport;
    }
    if (transport) {
        try {
            return transport(method, url, body, headers, timeout_ms);
        } catch (const std::exception& exc) {
            Response failed;
            failed.error = exc.what();
            return failed;
        }
    }
#if defined(_WIN32)
    return winhttp_request(method, url, body, headers, timeout_ms);
#else
    (void)method;
    (void)url;
    (void)body;
    (void)headers;
    (void)timeout_ms;
    Response failed;
    failed.error = "transport not configured";
    return failed;
#endif
}

void set_transport(Transport transport) {
    std::lock_guard<std::mutex> guard(g_mutex);
    g_transport = std::move(transport);
}

bool has_transport() {
    std::lock_guard<std::mutex> guard(g_mutex);
    return static_cast<bool>(g_transport);
}

}  // namespace http
}  // namespace tt
