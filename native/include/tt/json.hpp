// 轻量 JSON：无第三方依赖，保留对象键插入顺序，UTF-8 直通（对应 Python ensure_ascii=False）。
// 序列化格式刻意与 Python json.dump(indent=2) 保持一致，保证已有数据文件可被两种实现互读。
#pragma once

#include <cstdint>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace tt {

class JsonError : public std::runtime_error {
public:
    explicit JsonError(const std::string& what) : std::runtime_error(what) {}
};

class Json {
public:
    enum class Type { Null, Bool, Number, String, Array, Object };

    using Array = std::vector<Json>;
    using Object = std::vector<std::pair<std::string, Json>>;

    Json() : type_(Type::Null) {}
    Json(std::nullptr_t) : type_(Type::Null) {}
    Json(bool value) : type_(Type::Bool), bool_(value) {}
    Json(int value) : type_(Type::Number), int_(true), i_(value) {}
    Json(long long value) : type_(Type::Number), int_(true), i_(value) {}
    Json(double value) : type_(Type::Number), int_(false), d_(value) {}
    Json(const char* value) : type_(Type::String), str_(value ? value : "") {}
    Json(std::string value) : type_(Type::String), str_(std::move(value)) {}

    static Json object() { Json j; j.type_ = Type::Object; return j; }
    static Json array() { Json j; j.type_ = Type::Array; return j; }

    Type type() const { return type_; }
    bool is_null() const { return type_ == Type::Null; }
    bool is_bool() const { return type_ == Type::Bool; }
    bool is_number() const { return type_ == Type::Number; }
    bool is_string() const { return type_ == Type::String; }
    bool is_array() const { return type_ == Type::Array; }
    bool is_object() const { return type_ == Type::Object; }

    // ---------- 取值 ----------
    bool as_bool(bool fallback = false) const;
    long long as_int(long long fallback = 0) const;
    double as_double(double fallback = 0.0) const;
    const std::string& as_string() const;
    std::string as_string(const std::string& fallback) const;

    // ---------- 对象/数组访问 ----------
    std::size_t size() const;
    bool empty() const;

    bool contains(const std::string& key) const;
    const Json& operator[](const std::string& key) const;
    const Json* find(const std::string& key) const;
    Json& set(const std::string& key, Json value);
    void remove_key(const std::string& key);
    std::vector<std::string> keys() const;
    const Object& items() const { return obj_; }
    Object& items() { return obj_; }

    const Json& operator[](std::size_t index) const;
    Json& operator[](std::size_t index);
    void push_back(Json value);
    const Array& elements() const { return arr_; }
    Array& elements() { return arr_; }

    // ---------- 序列化 / 解析 ----------
    // indent < 0：紧凑输出（"{"a": 1, "b": 2}"），indent >= 0：缩进输出（Python indent=2 风格）
    std::string dump(int indent = -1) const;
    // 解析失败抛 JsonError
    static Json parse(const std::string& text);
    // 解析失败返回 false 并写入 err
    static bool try_parse(const std::string& text, Json* out, std::string* err);

private:
    void dump_to(std::string& out, int indent, int depth) const;

    Type type_ = Type::Null;
    bool bool_ = false;
    bool int_ = false;
    long long i_ = 0;
    double d_ = 0.0;
    std::string str_;
    Array arr_;
    Object obj_;
};

// ---------- 参数读取辅助（缺失或类型不符时抛 JsonError） ----------
std::string arg_string(const Json& args, const std::string& key);
std::string arg_string(const Json& args, const std::string& key, const std::string& fallback);
long long arg_int(const Json& args, const std::string& key);
long long arg_int(const Json& args, const std::string& key, long long fallback);
double arg_double(const Json& args, const std::string& key, double fallback);
bool arg_bool(const Json& args, const std::string& key, bool fallback);
const Json& arg_json(const Json& args, const std::string& key);

}  // namespace tt
