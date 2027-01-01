// store/homework.py 的 C++ 实现：作业数据、图片保存、30 天自动清理。
// 数据文件 homework_data.json（{"items": [...]}, indent=2），图片在 homework_images/。
#include <algorithm>
#include <cstdio>
#include <ctime>
#include <mutex>
#include <random>
#include <string>
#include <utility>
#include <vector>

#include "tt/api.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

namespace tt {
namespace {

constexpr std::size_t kMaxContent = 2000;                       // 文字上限
constexpr std::size_t kMaxImages = 4;                           // 每条作业最多图片数
constexpr std::size_t kMaxImageBytes = 5 * 1024 * 1024;         // 单张图片上限 5MB
constexpr int kKeepDays = 30;                                   // 只保留最近 30 天

std::mutex g_mutex;

std::string data_path() { return fs::data_file("homework_data.json"); }
std::string image_dir() { return fs::data_file("homework_images"); }

std::string trim(const std::string& text) {
    const char* kSpace = " \t\n\r\f\v";
    const std::size_t begin = text.find_first_not_of(kSpace);
    if (begin == std::string::npos) return std::string();
    const std::size_t end = text.find_last_not_of(kSpace);
    return text.substr(begin, end - begin + 1);
}

// Python 的真值判断（0 / "" / [] / {} / null 为假）
bool truthy(const Json& value) {
    switch (value.type()) {
        case Json::Type::Null: return false;
        case Json::Type::Bool: return value.as_bool();
        case Json::Type::Number: return value.as_double() != 0.0;
        case Json::Type::String: return !value.as_string().empty();
        case Json::Type::Array:
        case Json::Type::Object: return value.size() != 0;
    }
    return false;
}

// Python len(str) 计的是码点，不是字节
std::size_t text_length(const std::string& text) {
    std::size_t count = 0;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if ((static_cast<unsigned char>(text[i]) & 0xC0) != 0x80) ++count;
    }
    return count;
}

std::tm local_now() {
    const std::time_t now = std::time(nullptr);
    const std::tm* value = std::localtime(&now);
    return value ? *value : std::tm{};
}

std::string format_date(const std::tm& value) {
    char buffer[16];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday);
    return std::string(buffer);
}

// 相对今天偏移 days 天的日期（YYYY-MM-DD），用 mktime 归一化跨月/跨年
std::string date_offset(int days) {
    std::tm value = local_now();
    value.tm_mday -= days;
    value.tm_hour = 12;
    value.tm_min = 0;
    value.tm_sec = 0;
    value.tm_isdst = -1;
    const std::time_t shifted = std::mktime(&value);
    if (shifted == static_cast<std::time_t>(-1)) return format_date(value);
    const std::tm* normalized = std::localtime(&shifted);
    return format_date(normalized ? *normalized : value);
}

std::string today_iso() { return date_offset(0); }

std::string now_text() {
    const std::tm value = local_now();
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d-%02d-%02d %02d:%02d:%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return std::string(buffer);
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

// Python: f"{time.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"
std::string new_item_id() {
    const std::tm value = local_now();
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%04d%02d%02d%02d%02d%02d", value.tm_year + 1900,
                  value.tm_mon + 1, value.tm_mday, value.tm_hour, value.tm_min, value.tm_sec);
    return std::string(buffer) + "-" + random_hex(3);
}

Json load_json_or(const std::string& path, const Json& fallback) {
    Json data;
    if (!Json::try_parse(fs::read_text(path, ""), &data, nullptr)) return fallback;
    return data;
}

std::string item_date(const Json& item) { return item["date"].as_string(""); }
std::string item_created(const Json& item) { return item["created_at"].as_string(""); }

std::vector<Json> load_items() {
    const Json data = load_json_or(data_path(), Json::object());
    std::vector<Json> items;
    const Json* list = nullptr;
    if (data.is_object()) {
        list = data.find("items");
    } else if (data.is_array()) {
        list = &data;
    }
    if (!list || !list->is_array()) return items;
    for (const auto& item : list->elements()) {
        if (item.is_object() && truthy(item["date"])) items.push_back(item);
    }
    return items;
}

void write_items(const std::vector<Json>& items) {
    Json list = Json::array();
    for (const auto& item : items) list.push_back(item);
    Json root = Json::object();
    root.set("items", std::move(list));
    fs::write_text(data_path(), root.dump(2));
}

Json to_json(const std::vector<Json>& items) {
    Json list = Json::array();
    for (const auto& item : items) list.push_back(item);
    return list;
}

void sort_items(std::vector<Json>& items, bool descending) {
    std::stable_sort(items.begin(), items.end(), [descending](const Json& left, const Json& right) {
        const std::pair<std::string, std::string> a{item_date(left), item_created(left)};
        const std::pair<std::string, std::string> b{item_date(right), item_created(right)};
        return descending ? b < a : a < b;
    });
}

// class_data.txt 里的第一个非空班级名
std::string class_name() {
    const Json data = load_json_or(fs::data_file("class_data.txt"), Json::array());
    if (data.is_array()) {
        for (const auto& entry : data.elements()) {
            if (!entry.is_string()) continue;
            const std::string text = trim(entry.as_string());
            if (!text.empty()) return text;
        }
    }
    return "课程表";
}

std::string guess_ext(const std::string& raw) {
    auto starts_with = [&raw](const char* magic, std::size_t length) {
        return raw.size() >= length && raw.compare(0, length, magic, length) == 0;
    };
    if (starts_with("\x89" "PNG\r\n\x1a\n", 8)) return ".png";
    if (starts_with("\xff\xd8\xff", 3)) return ".jpg";
    if (starts_with("GIF87a", 6) || starts_with("GIF89a", 6)) return ".gif";
    if (raw.size() >= 12 && raw.compare(0, 4, "RIFF", 4) == 0 &&
        raw.compare(8, 4, "WEBP", 4) == 0) {
        return ".webp";
    }
    return ".png";
}

// base64（可带 data:image/...;base64, 前缀）→ 原始字节
bool decode_image(const std::string& token, std::string* out) {
    std::string text = trim(token);
    if (text.empty()) return false;
    if (text.size() > 5 && text.compare(0, 5, "data:") == 0) {
        const std::size_t comma = text.find(',');
        if (comma != std::string::npos) text = text.substr(comma + 1);
    }
    std::string compact;
    compact.reserve(text.size());
    for (char ch : text) {
        if (ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r' || ch == '\f' || ch == '\v') continue;
        compact.push_back(ch);
    }
    std::string raw = fs::base64_decode(compact);
    if (raw.empty()) return false;
    *out = std::move(raw);
    return true;
}

std::vector<std::string> save_images(const std::string& item_id, const Json& images) {
    std::vector<std::string> saved;
    if (!images.is_array()) return saved;
    const std::string dir = image_dir();
    fs::ensure_dir(dir);
    const std::size_t count = std::min(images.size(), kMaxImages);
    for (std::size_t index = 0; index < count; ++index) {
        const Json& token = images[index];
        std::string raw;
        if (!decode_image(token.is_string() ? token.as_string() : std::string(), &raw)) continue;
        if (raw.size() > kMaxImageBytes) continue;
        const std::string name = item_id + "_" + std::to_string(index) + guess_ext(raw);
        try {
            fs::write_bytes(fs::join(dir, name), raw);
        } catch (const std::exception&) {
            continue;
        }
        saved.push_back("homework_images/" + name);
    }
    return saved;
}

// 相对路径 → homework_images/ 下的绝对路径，防止目录穿越
bool image_path(const std::string& rel, std::string* out) {
    const std::string name = fs::filename(rel);
    if (name.empty()) return false;
    const std::string path = fs::join(image_dir(), name);
    if (!fs::exists(path) || fs::is_dir(path)) return false;
    *out = path;
    return true;
}

std::vector<Json> prune(const std::vector<Json>& items) {
    const std::string cutoff = date_offset(kKeepDays);
    std::vector<Json> kept;
    std::vector<std::string> removed;
    for (const auto& item : items) {
        const std::string day = item_date(item);
        if (!day.empty() && day < cutoff) {
            const Json& images = item["images"];
            if (images.is_array()) {
                for (const auto& rel : images.elements()) removed.push_back(rel.as_string(""));
            }
            continue;
        }
        kept.push_back(item);
    }
    for (const auto& rel : removed) {
        std::string path;
        if (image_path(rel, &path)) fs::remove(path);
    }
    return kept;
}

std::vector<Json> items_on(const std::string& day) {
    std::vector<Json> result;
    for (const auto& item : load_items()) {
        if (item_date(item) == day) result.push_back(item);
    }
    return result;
}

Json ok_message(const std::string& message) {
    Json out = Json::array();
    out.push_back(Json(false));
    out.push_back(Json(message));
    out.push_back(Json());
    return out;
}

}  // namespace

void register_store_homework() {
    register_action("store.homework.load_items", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_mutex);
        return to_json(load_items());
    });

    register_action("store.homework.add_homework", [](const Json& args) {
        std::string day = trim(arg_string(args, "day", ""));
        if (day.empty()) day = today_iso();
        std::string subject = trim(arg_string(args, "subject", ""));
        if (subject.empty()) subject = "其他";
        const std::string content = trim(arg_string(args, "content", ""));
        const Json* images_arg = args.find("images");
        const Json images = images_arg && images_arg->is_array() ? *images_arg : Json::array();
        if (content.empty() && !truthy(images)) {
            return ok_message("请填写作业内容或添加图片");
        }
        if (text_length(content) > kMaxContent) {
            return ok_message("作业内容不能超过 " + std::to_string(kMaxContent) + " 字");
        }

        const std::string item_id = new_item_id();
        const std::vector<std::string> saved = save_images(item_id, images);

        Json item = Json::object();
        item.set("id", Json(item_id));
        item.set("date", Json(day));
        item.set("class_name", Json(class_name()));
        item.set("subject", Json(subject));
        item.set("content", Json(content));
        Json saved_list = Json::array();
        for (const auto& rel : saved) saved_list.push_back(Json(rel));
        item.set("images", std::move(saved_list));
        item.set("source", Json(arg_string(args, "source", "")));
        item.set("author", Json(arg_string(args, "author", "")));
        item.set("created_at", Json(now_text()));

        {
            std::lock_guard<std::mutex> guard(g_mutex);
            std::vector<Json> items = prune(load_items());
            items.push_back(item);
            sort_items(items, false);
            write_items(items);
        }

        Json out = Json::array();
        out.push_back(Json(true));
        out.push_back(Json("已布置"));
        out.push_back(item);
        return out;
    });

    register_action("store.homework.delete_homework", [](const Json& args) {
        const std::string item_id = arg_string(args, "item_id", "");
        std::lock_guard<std::mutex> guard(g_mutex);
        const std::vector<Json> items = load_items();
        const Json* target = nullptr;
        for (const auto& item : items) {
            if (item["id"].as_string("") == item_id) {
                target = &item;
                break;
            }
        }
        if (!target) return Json(false);
        const Json& images = (*target)["images"];
        if (images.is_array()) {
            for (const auto& rel : images.elements()) {
                std::string path;
                if (image_path(rel.as_string(""), &path)) fs::remove(path);
            }
        }
        std::vector<Json> kept;
        for (const auto& item : items) {
            if (item["id"].as_string("") != item_id) kept.push_back(item);
        }
        write_items(kept);
        return Json(true);
    });

    register_action("store.homework.items_for", [](const Json& args) {
        std::string day = arg_string(args, "day", "");
        if (day.empty()) day = today_iso();
        std::lock_guard<std::mutex> guard(g_mutex);
        return to_json(items_on(day));
    });

    register_action("store.homework.today_items", [](const Json&) {
        const std::string day = today_iso();
        std::lock_guard<std::mutex> guard(g_mutex);
        return to_json(items_on(day));
    });

    register_action("store.homework.recent_items", [](const Json& args) {
        long long days = arg_int(args, "days", 7);
        if (days < 1) days = 1;
        if (days > 36500) days = 36500;
        const std::string cutoff = date_offset(static_cast<int>(days));
        std::lock_guard<std::mutex> guard(g_mutex);
        std::vector<Json> items;
        for (const auto& item : load_items()) {
            if (item_date(item) >= cutoff) items.push_back(item);
        }
        sort_items(items, true);
        return to_json(items);
    });

    register_action("store.homework.snapshot_view", [](const Json&) {
        const std::string day = today_iso();
        std::lock_guard<std::mutex> guard(g_mutex);
        Json view = Json::object();
        view.set("today", Json(day));
        view.set("today_items", to_json(items_on(day)));
        std::vector<Json> recent;
        const std::string cutoff = date_offset(7);
        for (const auto& item : load_items()) {
            if (item_date(item) >= cutoff) recent.push_back(item);
        }
        sort_items(recent, true);
        view.set("recent", to_json(recent));
        return view;
    });

    // 返回图片绝对路径；不存在或越界返回 null
    register_action("store.homework.image_path", [](const Json& args) {
        std::string path;
        if (!image_path(arg_string(args, "rel", ""), &path)) return Json();
        return Json(path);
    });

    register_action("store.homework._save_images", [](const Json& args) {
        const std::string item_id = arg_string(args, "item_id", "");
        const Json* images = args.find("images");
        std::lock_guard<std::mutex> guard(g_mutex);
        Json out = Json::array();
        const std::vector<std::string> saved =
            save_images(item_id, images ? *images : Json::array());
        for (const auto& rel : saved) out.push_back(Json(rel));
        return out;
    });

    register_action("store.homework._prune", [](const Json& args) {
        const Json* items = args.find("items");
        std::lock_guard<std::mutex> guard(g_mutex);
        const Json list = items && items->is_array() ? *items : Json::array();
        std::vector<Json> kept;
        for (const auto& item : list.elements()) {
            if (item.is_object()) kept.push_back(item);
        }
        return to_json(prune(kept));
    });

    // 返回解码后字节的 base64；无法解码返回 null
    register_action("store.homework._decode_image", [](const Json& args) {
        std::string raw;
        if (!decode_image(arg_string(args, "token", ""), &raw)) return Json();
        return Json(fs::base64_encode(raw));
    });

    // data 为原始字节的 base64
    register_action("store.homework._guess_ext", [](const Json& args) {
        const std::string raw = fs::base64_decode(arg_string(args, "data", ""));
        return Json(guess_ext(raw));
    });
}

}  // namespace tt
