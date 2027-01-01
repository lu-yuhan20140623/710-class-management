#include "tt/json.hpp"

#include <charconv>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace tt {
namespace {

const Json& null_json() {
    static const Json kNull;
    return kNull;
}

void append_utf8(std::string& out, unsigned int cp) {
    if (cp <= 0x7F) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FF) {
        out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp <= 0xFFFF) {
        out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
}

void append_quoted(std::string& out, const std::string& s) {
    out.push_back('"');
    for (unsigned char ch : s) {
        switch (ch) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            default:
                if (ch < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", ch);
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(ch));
                }
        }
    }
    out.push_back('"');
}

void append_number(std::string& out, bool is_int, long long i, double d) {
    if (is_int) {
        out += std::to_string(i);
        return;
    }
    if (!std::isfinite(d)) {  // JSON 不支持 nan/inf，按 Python 风格写 null
        out += "null";
        return;
    }
    char buf[64];
    auto result = std::to_chars(buf, buf + sizeof(buf), d);
    std::string text(buf, result.ptr);
    if (text.find('.') == std::string::npos && text.find('e') == std::string::npos &&
        text.find("inf") == std::string::npos && text.find("nan") == std::string::npos) {
        text += ".0";  // 与 Python repr(float) 对齐
    }
    out += text;
}

class Parser {
public:
    explicit Parser(const std::string& text) : s_(text) {}

    Json parse() {
        if (s_.size() >= 3 && static_cast<unsigned char>(s_[0]) == 0xEF &&
            static_cast<unsigned char>(s_[1]) == 0xBB && static_cast<unsigned char>(s_[2]) == 0xBF) {
            pos_ = 3;  // 跳过 UTF-8 BOM
        }
        skip_ws();
        Json value = parse_value();
        skip_ws();
        if (pos_ != s_.size()) fail("尾部存在多余内容");
        return value;
    }

private:
    [[noreturn]] void fail(const std::string& why) {
        throw JsonError("JSON 解析失败（位置 " + std::to_string(pos_) + "）：" + why);
    }

    void skip_ws() {
        while (pos_ < s_.size()) {
            char ch = s_[pos_];
            if (ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r') {
                ++pos_;
            } else {
                break;
            }
        }
    }

    char peek() {
        if (pos_ >= s_.size()) fail("意外结束");
        return s_[pos_];
    }

    bool consume(const char* literal) {
        std::size_t len = std::strlen(literal);
        if (s_.compare(pos_, len, literal) == 0) {
            pos_ += len;
            return true;
        }
        return false;
    }

    Json parse_value() {
        if (pos_ >= s_.size()) fail("意外结束");
        char ch = s_[pos_];
        switch (ch) {
            case '{': return parse_object();
            case '[': return parse_array();
            case '"': return Json(parse_string());
            case 't':
                if (consume("true")) return Json(true);
                fail("非法字面量");
            case 'f':
                if (consume("false")) return Json(false);
                fail("非法字面量");
            case 'n':
                if (consume("null")) return Json();
                fail("非法字面量");
            default: return parse_number();
        }
    }

    Json parse_object() {
        ++pos_;  // '{'
        Json out = Json::object();
        skip_ws();
        if (pos_ < s_.size() && s_[pos_] == '}') {
            ++pos_;
            return out;
        }
        while (true) {
            skip_ws();
            if (pos_ >= s_.size() || s_[pos_] != '"') fail("对象的键必须是字符串");
            std::string key = parse_string();
            skip_ws();
            if (pos_ >= s_.size() || s_[pos_] != ':') fail("缺少冒号");
            ++pos_;
            skip_ws();
            out.set(key, parse_value());
            skip_ws();
            if (pos_ >= s_.size()) fail("对象未闭合");
            if (s_[pos_] == ',') {
                ++pos_;
                continue;
            }
            if (s_[pos_] == '}') {
                ++pos_;
                return out;
            }
            fail("对象成员之间缺少逗号");
        }
    }

    Json parse_array() {
        ++pos_;  // '['
        Json out = Json::array();
        skip_ws();
        if (pos_ < s_.size() && s_[pos_] == ']') {
            ++pos_;
            return out;
        }
        while (true) {
            skip_ws();
            out.push_back(parse_value());
            skip_ws();
            if (pos_ >= s_.size()) fail("数组未闭合");
            if (s_[pos_] == ',') {
                ++pos_;
                continue;
            }
            if (s_[pos_] == ']') {
                ++pos_;
                return out;
            }
            fail("数组元素之间缺少逗号");
        }
    }

    std::string parse_string() {
        ++pos_;  // '"'
        std::string out;
        while (true) {
            if (pos_ >= s_.size()) fail("字符串未闭合");
            unsigned char ch = static_cast<unsigned char>(s_[pos_]);
            if (ch == '"') {
                ++pos_;
                return out;
            }
            if (ch == '\\') {
                ++pos_;
                if (pos_ >= s_.size()) fail("转义符后意外结束");
                char esc = s_[pos_++];
                switch (esc) {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': {
                        unsigned int cp = parse_hex4();
                        if (cp >= 0xD800 && cp <= 0xDBFF) {
                            // 代理对：需要紧跟一个低位 \uXXXX
                            if (pos_ + 1 < s_.size() && s_[pos_] == '\\' && s_[pos_ + 1] == 'u') {
                                pos_ += 2;
                                unsigned int low = parse_hex4();
                                if (low >= 0xDC00 && low <= 0xDFFF) {
                                    cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00);
                                } else {
                                    append_utf8(out, cp);
                                    cp = low;
                                }
                            }
                        }
                        append_utf8(out, cp);
                        break;
                    }
                    default: fail("未知转义字符");
                }
                continue;
            }
            out.push_back(static_cast<char>(ch));
            ++pos_;
        }
    }

    unsigned int parse_hex4() {
        if (pos_ + 4 > s_.size()) fail("\\u 转义不足 4 位");
        unsigned int value = 0;
        for (int k = 0; k < 4; ++k) {
            char ch = s_[pos_++];
            value <<= 4;
            if (ch >= '0' && ch <= '9') {
                value |= static_cast<unsigned int>(ch - '0');
            } else if (ch >= 'a' && ch <= 'f') {
                value |= static_cast<unsigned int>(ch - 'a' + 10);
            } else if (ch >= 'A' && ch <= 'F') {
                value |= static_cast<unsigned int>(ch - 'A' + 10);
            } else {
                fail("\\u 转义含非法字符");
            }
        }
        return value;
    }

    Json parse_number() {
        std::size_t start = pos_;
        if (pos_ < s_.size() && (s_[pos_] == '-' || s_[pos_] == '+')) ++pos_;
        bool is_int = true;
        bool any = false;
        while (pos_ < s_.size() && s_[pos_] >= '0' && s_[pos_] <= '9') {
            ++pos_;
            any = true;
        }
        if (pos_ < s_.size() && s_[pos_] == '.') {
            is_int = false;
            ++pos_;
            while (pos_ < s_.size() && s_[pos_] >= '0' && s_[pos_] <= '9') {
                ++pos_;
                any = true;
            }
        }
        if (pos_ < s_.size() && (s_[pos_] == 'e' || s_[pos_] == 'E')) {
            is_int = false;
            ++pos_;
            if (pos_ < s_.size() && (s_[pos_] == '-' || s_[pos_] == '+')) ++pos_;
            while (pos_ < s_.size() && s_[pos_] >= '0' && s_[pos_] <= '9') ++pos_;
        }
        if (!any) fail("非法数字");
        std::string text = s_.substr(start, pos_ - start);
        if (is_int) {
            long long value = 0;
            auto result = std::from_chars(text.data(), text.data() + text.size(), value);
            if (result.ec == std::errc() && result.ptr == text.data() + text.size()) {
                return Json(value);
            }
        }
        return Json(std::strtod(text.c_str(), nullptr));
    }

    const std::string& s_;
    std::size_t pos_ = 0;
};

}  // namespace

// ---------- 取值 ----------

bool Json::as_bool(bool fallback) const {
    if (type_ == Type::Bool) return bool_;
    if (type_ == Type::Number) return int_ ? i_ != 0 : d_ != 0.0;
    if (type_ == Type::String) return !str_.empty();
    return fallback;
}

long long Json::as_int(long long fallback) const {
    if (type_ == Type::Number) return int_ ? i_ : static_cast<long long>(d_);
    if (type_ == Type::Bool) return bool_ ? 1 : 0;
    if (type_ == Type::String && !str_.empty()) {
        char* end = nullptr;
        long long value = std::strtoll(str_.c_str(), &end, 10);
        if (end && *end == '\0') return value;
    }
    return fallback;
}

double Json::as_double(double fallback) const {
    if (type_ == Type::Number) return int_ ? static_cast<double>(i_) : d_;
    if (type_ == Type::String && !str_.empty()) {
        char* end = nullptr;
        double value = std::strtod(str_.c_str(), &end);
        if (end && *end == '\0') return value;
    }
    return fallback;
}

const std::string& Json::as_string() const {
    if (type_ != Type::String) return null_json().as_string();
    return str_;
}

std::string Json::as_string(const std::string& fallback) const {
    if (type_ == Type::String) return str_;
    if (type_ == Type::Number) return dump();
    if (type_ == Type::Bool) return bool_ ? "true" : "false";
    return fallback;
}

std::size_t Json::size() const {
    if (type_ == Type::Array) return arr_.size();
    if (type_ == Type::Object) return obj_.size();
    if (type_ == Type::String) return str_.size();
    return 0;
}

bool Json::empty() const { return size() == 0; }

bool Json::contains(const std::string& key) const {
    if (type_ != Type::Object) return false;
    for (const auto& item : obj_) {
        if (item.first == key) return true;
    }
    return false;
}

const Json& Json::operator[](const std::string& key) const {
    const Json* found = find(key);
    return found ? *found : null_json();
}

const Json* Json::find(const std::string& key) const {
    if (type_ != Type::Object) return nullptr;
    for (const auto& item : obj_) {
        if (item.first == key) return &item.second;
    }
    return nullptr;
}

Json& Json::set(const std::string& key, Json value) {
    if (type_ != Type::Object) {
        type_ = Type::Object;
        arr_.clear();
        str_.clear();
    }
    for (auto& item : obj_) {
        if (item.first == key) {
            item.second = std::move(value);
            return item.second;
        }
    }
    obj_.emplace_back(key, std::move(value));
    return obj_.back().second;
}

void Json::remove_key(const std::string& key) {
    if (type_ != Type::Object) return;
    for (auto it = obj_.begin(); it != obj_.end(); ++it) {
        if (it->first == key) {
            obj_.erase(it);
            return;
        }
    }
}

std::vector<std::string> Json::keys() const {
    std::vector<std::string> out;
    out.reserve(obj_.size());
    for (const auto& item : obj_) out.push_back(item.first);
    return out;
}

const Json& Json::operator[](std::size_t index) const {
    if (type_ != Type::Array || index >= arr_.size()) return null_json();
    return arr_[index];
}

Json& Json::operator[](std::size_t index) { return arr_[index]; }

void Json::push_back(Json value) {
    if (type_ != Type::Array) {
        type_ = Type::Array;
        obj_.clear();
        str_.clear();
    }
    arr_.push_back(std::move(value));
}

// ---------- 序列化 ----------

std::string Json::dump(int indent) const {
    std::string out;
    dump_to(out, indent, 0);
    return out;
}

void Json::dump_to(std::string& out, int indent, int depth) const {
    switch (type_) {
        case Type::Null:
            out += "null";
            return;
        case Type::Bool:
            out += bool_ ? "true" : "false";
            return;
        case Type::Number:
            append_number(out, int_, i_, d_);
            return;
        case Type::String:
            append_quoted(out, str_);
            return;
        case Type::Array: {
            if (arr_.empty()) {
                out += "[]";
                return;
            }
            out.push_back('[');
            for (std::size_t i = 0; i < arr_.size(); ++i) {
                if (i) out.push_back(',');
                if (indent >= 0) {
                    out.push_back('\n');
                    out.append(static_cast<std::size_t>(indent) * (depth + 1), ' ');
                } else if (i) {
                    out.push_back(' ');
                }
                arr_[i].dump_to(out, indent, depth + 1);
            }
            if (indent >= 0) {
                out.push_back('\n');
                out.append(static_cast<std::size_t>(indent) * depth, ' ');
            }
            out.push_back(']');
            return;
        }
        case Type::Object: {
            if (obj_.empty()) {
                out += "{}";
                return;
            }
            out.push_back('{');
            for (std::size_t i = 0; i < obj_.size(); ++i) {
                if (i) out.push_back(',');
                if (indent >= 0) {
                    out.push_back('\n');
                    out.append(static_cast<std::size_t>(indent) * (depth + 1), ' ');
                } else if (i) {
                    out.push_back(' ');
                }
                append_quoted(out, obj_[i].first);
                out += ": ";
                obj_[i].second.dump_to(out, indent, depth + 1);
            }
            if (indent >= 0) {
                out.push_back('\n');
                out.append(static_cast<std::size_t>(indent) * depth, ' ');
            }
            out.push_back('}');
            return;
        }
    }
}

Json Json::parse(const std::string& text) { return Parser(text).parse(); }

bool Json::try_parse(const std::string& text, Json* out, std::string* err) {
    try {
        Json value = Parser(text).parse();
        if (out) *out = std::move(value);
        return true;
    } catch (const std::exception& exc) {
        if (err) *err = exc.what();
        return false;
    }
}

// ---------- 参数辅助 ----------

std::string arg_string(const Json& args, const std::string& key) {
    const Json* found = args.find(key);
    if (!found || !found->is_string()) {
        throw JsonError("参数缺失或类型错误：" + key);
    }
    return found->as_string();
}

std::string arg_string(const Json& args, const std::string& key, const std::string& fallback) {
    const Json* found = args.find(key);
    if (!found || found->is_null()) return fallback;
    return found->as_string(fallback);
}

long long arg_int(const Json& args, const std::string& key) {
    const Json* found = args.find(key);
    if (!found || (!found->is_number() && !found->is_string())) {
        throw JsonError("参数缺失或类型错误：" + key);
    }
    return found->as_int();
}

long long arg_int(const Json& args, const std::string& key, long long fallback) {
    const Json* found = args.find(key);
    if (!found || (!found->is_number() && !found->is_string() && !found->is_bool())) {
        return fallback;
    }
    return found->as_int(fallback);
}

double arg_double(const Json& args, const std::string& key, double fallback) {
    const Json* found = args.find(key);
    if (!found) return fallback;
    return found->as_double(fallback);
}

bool arg_bool(const Json& args, const std::string& key, bool fallback) {
    const Json* found = args.find(key);
    if (!found) return fallback;
    if (found->is_bool()) return found->as_bool(fallback);
    if (found->is_number()) return found->as_int() != 0;
    if (found->is_string()) {
        const std::string& text = found->as_string();
        if (text.empty()) return fallback;
        return !(text == "0" || text == "false" || text == "False" || text == "no");
    }
    return fallback;
}

const Json& arg_json(const Json& args, const std::string& key) {
    const Json* found = args.find(key);
    if (!found) throw JsonError("参数缺失：" + key);
    return *found;
}

}  // namespace tt
