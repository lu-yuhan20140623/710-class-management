// 核心动作路由：所有业务能力以 "域.动作" 名称注册，由 C ABI / JNI 统一调用。
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "tt/json.hpp"

namespace tt {

// 业务异常：code 建议用 "bad_args" / "not_found" / "conflict" / "internal" 等稳定标识
class ApiError : public std::runtime_error {
public:
    ApiError(std::string code, const std::string& message)
        : std::runtime_error(message), code_(std::move(code)) {}
    const std::string& code() const { return code_; }

private:
    std::string code_;
};

using Handler = std::function<Json(const Json& args)>;

// 注册动作；同名重复注册会覆盖旧实现（便于测试替换）
void register_action(const std::string& name, Handler handler);

// 调用动作；未注册抛 ApiError("unknown_action")
Json dispatch(const std::string& action, const Json& args);

bool has_action(const std::string& name);
std::vector<std::string> action_names();

// ---------- 各模块注册入口（modules.cpp 统一调用） ----------
void register_store_schedule();
void register_store_roster();
void register_store_score();
void register_store_homework();
void register_core_auth();
void register_core_roles();
void register_core_misc();
void register_update();
void register_plugin();
void register_net_lan();
void register_net_cloud();
void register_win_service();

}  // namespace tt
