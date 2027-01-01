#include "tt/api.hpp"

#include <map>
#include <mutex>

#include "tt/log.hpp"

namespace tt {
namespace {

std::mutex g_mutex;

std::map<std::string, Handler>& table() {
    static std::map<std::string, Handler> instance;
    return instance;
}

}  // namespace

void register_action(const std::string& name, Handler handler) {
    std::lock_guard<std::mutex> guard(g_mutex);
    table()[name] = std::move(handler);
}

Json dispatch(const std::string& action, const Json& args) {
    Handler handler;
    {
        std::lock_guard<std::mutex> guard(g_mutex);
        auto it = table().find(action);
        if (it == table().end()) {
            throw ApiError("unknown_action", "未实现的动作：" + action);
        }
        handler = it->second;
    }
    try {
        return handler(args);
    } catch (const ApiError&) {
        throw;
    } catch (const JsonError& exc) {
        throw ApiError("bad_args", exc.what());
    } catch (const std::exception& exc) {
        log_error("动作 " + action + " 执行失败：" + exc.what());
        throw ApiError("internal", exc.what());
    }
}

bool has_action(const std::string& name) {
    std::lock_guard<std::mutex> guard(g_mutex);
    return table().find(name) != table().end();
}

std::vector<std::string> action_names() {
    std::lock_guard<std::mutex> guard(g_mutex);
    std::vector<std::string> names;
    names.reserve(table().size());
    for (const auto& item : table()) names.push_back(item.first);
    return names;
}

}  // namespace tt
