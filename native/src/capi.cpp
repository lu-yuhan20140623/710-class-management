#include "tt/capi.h"

#include <cstdlib>
#include <cstring>
#include <string>

#include "tt/api.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

namespace {

char* dup_string(const std::string& text) {
    char* buffer = static_cast<char*>(std::malloc(text.size() + 1));
    if (!buffer) return nullptr;
    std::memcpy(buffer, text.data(), text.size());
    buffer[text.size()] = '\0';
    return buffer;
}

std::string envelope_ok(tt::Json data) {
    tt::Json out = tt::Json::object();
    out.set("ok", tt::Json(true));
    out.set("data", std::move(data));
    return out.dump();
}

std::string envelope_error(const std::string& code, const std::string& message) {
    tt::Json error = tt::Json::object();
    error.set("code", tt::Json(code));
    error.set("message", tt::Json(message));
    tt::Json out = tt::Json::object();
    out.set("ok", tt::Json(false));
    out.set("error", std::move(error));
    return out.dump();
}

}  // namespace

extern "C" {

TT_API int tt_init(const char* data_root_utf8) {
    try {
        if (data_root_utf8 && *data_root_utf8) {
            tt::set_data_root(data_root_utf8);
        }
        tt::register_store_schedule();
        tt::register_store_roster();
        tt::register_store_score();
        tt::register_store_homework();
        tt::register_core_auth();
        tt::register_core_roles();
        tt::register_core_misc();
        tt::register_update();
        tt::register_plugin();
        tt::register_net_lan();
        tt::register_net_cloud();
        tt::register_win_service();
        tt::log_info("核心初始化完成，数据目录：" + tt::data_root());
        return 0;
    } catch (const std::exception& exc) {
        tt::log_error(std::string("核心初始化失败：") + exc.what());
        return 1;
    }
}

TT_API const char* tt_call(const char* request_json) {
    if (!request_json) {
        return dup_string(envelope_error("bad_request", "请求为空"));
    }
    tt::Json request;
    std::string parse_error;
    if (!tt::Json::try_parse(request_json, &request, &parse_error)) {
        return dup_string(envelope_error("bad_request", parse_error));
    }
    if (!request.is_object()) {
        return dup_string(envelope_error("bad_request", "请求必须是 JSON 对象"));
    }
    const std::string action = request["action"].as_string();
    if (action.empty()) {
        return dup_string(envelope_error("bad_request", "缺少 action"));
    }
    const tt::Json& args = request.contains("args") ? request["args"] : tt::Json::object();
    try {
        tt::Json data = tt::dispatch(action, args);
        return dup_string(envelope_ok(std::move(data)));
    } catch (const tt::ApiError& exc) {
        return dup_string(envelope_error(exc.code(), exc.what()));
    } catch (const std::exception& exc) {
        return dup_string(envelope_error("internal", exc.what()));
    }
}

TT_API void tt_free(const char* text) { std::free(const_cast<char*>(text)); }

TT_API const char* tt_version(void) {
    static const char* kVersion = "1.0.0";
    return kVersion;
}

TT_API const char* tt_actions(void) {
    tt::Json list = tt::Json::array();
    for (const auto& name : tt::action_names()) {
        list.push_back(tt::Json(name));
    }
    return dup_string(list.dump());
}

}  // extern "C"
