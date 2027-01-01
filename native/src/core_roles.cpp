// 身份与密钥存储：教师手机号、学生自定义密钥、值日生任命（对应 Python core/roles.py）。
// roles.json 的结构、字段顺序（{phone, students, duties}；任命 {id,sid,name,role,kind,salt,hash,created}）
// 与 SHA-256(key + salt) 的哈希方式都保持与 Python 一致，两种实现可互读同一份数据文件。
#include "tt/api.hpp"

#include <chrono>
#include <mutex>
#include <random>
#include <string>

#include "tt/crypto.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"

namespace tt {
namespace {

const char* const KIND_SCORE = "score";
const char* const KIND_HYGIENE = "hygiene";

std::mutex g_mutex;

std::string roles_path() { return fs::data_file("roles.json"); }

// ---------- 字符串工具 ----------

bool is_space(unsigned char ch) {
    return ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r' || ch == '\v' || ch == '\f';
}

std::string trim(const std::string& text) {
    std::size_t begin = 0;
    std::size_t end = text.size();
    while (begin < end && is_space(static_cast<unsigned char>(text[begin]))) ++begin;
    while (end > begin && is_space(static_cast<unsigned char>(text[end - 1]))) --end;
    return text.substr(begin, end - begin);
}

// 近似 Python str()：用于学号、职务等可能以数字形式传入的值
std::string to_text(const Json& value) {
    switch (value.type()) {
        case Json::Type::Null: return "None";
        case Json::Type::Bool: return value.as_bool() ? "True" : "False";
        case Json::Type::Number: return value.dump();
        default: return value.as_string("");
    }
}

// Python 的真值判断：None / 空串 / 0 / false / 空容器均为假
bool is_falsy(const Json& value) {
    switch (value.type()) {
        case Json::Type::Null: return true;
        case Json::Type::Bool: return !value.as_bool();
        case Json::Type::Number: return value.as_double() == 0.0;
        case Json::Type::String: return value.as_string().empty();
        default: return value.empty();
    }
}

std::string arg_text_or_empty(const Json& args, const std::string& key) {
    const Json* found = args.find(key);
    if (!found || found->is_null()) return "";
    return to_text(*found);
}

// 读取对象字段，等价于 dict.get(key, "")
std::string field_text(const Json& object, const std::string& key) {
    const Json* found = object.find(key);
    return found ? to_text(*found) : "";
}

bool is_true_digits(const std::string& text) {
    if (text.empty()) return false;
    for (char ch : text) {
        if (ch < '0' || ch > '9') return false;
    }
    return true;
}

// ---------- 随机数 ----------

std::mt19937_64& rng() {
    static thread_local std::mt19937_64 engine(std::random_device{}());
    return engine;
}

// 小写十六进制，对应 Python secrets.token_hex(bytes)
std::string random_hex(std::size_t bytes) {
    static const char* const digits = "0123456789abcdef";
    std::uniform_int_distribution<int> dist(0, 255);
    std::string out;
    out.reserve(bytes * 2);
    for (std::size_t i = 0; i < bytes; ++i) {
        const int value = dist(rng());
        out.push_back(digits[value >> 4]);
        out.push_back(digits[value & 0x0F]);
    }
    return out;
}

std::string random_digits(std::size_t count) {
    std::uniform_int_distribution<int> dist(0, 9);
    std::string out;
    out.reserve(count);
    for (std::size_t i = 0; i < count; ++i) out.push_back(static_cast<char>('0' + dist(rng())));
    return out;
}

// ---------- 哈希 ----------

std::string hash_key(const std::string& key, const std::string& salt) {
    return crypto::sha256_hex(key + salt);
}

std::string new_salt() { return random_hex(16); }  // 32 位十六进制，与 Python 一致

// ---------- 数据文件 ----------

Json default_data() {
    Json data = Json::object();
    data.set("phone", Json(""));
    data.set("students", Json::object());
    data.set("duties", Json::array());
    return data;
}

Json load() {
    const std::string path = roles_path();
    if (!fs::exists(path)) return default_data();
    Json data;
    if (!Json::try_parse(fs::read_text(path, ""), &data, nullptr) || !data.is_object()) {
        return default_data();
    }
    // 与 dict.setdefault 一致：只补缺失的键，不改变已有键的顺序
    if (!data.contains("phone")) data.set("phone", Json(""));
    if (!data.contains("students")) data.set("students", Json::object());
    if (!data.contains("duties")) data.set("duties", Json::array());
    if (!data["students"].is_object()) data.set("students", Json::object());
    if (!data["duties"].is_array()) data.set("duties", Json::array());
    return data;
}

// 保存失败不抛异常，改写进 error（调用方转成 (false, "保存失败：...")）
bool try_save(const Json& data, std::string* error) {
    try {
        fs::write_text(roles_path(), data.dump(2));
        return true;
    } catch (const std::exception& exc) {
        *error = std::string("保存失败：") + exc.what();
        return false;
    }
}

double now_epoch() {
    const auto since = std::chrono::system_clock::now().time_since_epoch();
    return static_cast<double>(std::chrono::duration_cast<std::chrono::microseconds>(since).count()) /
           1000000.0;
}

// ---------- 返回结构 ----------

Json pair(bool ok, const std::string& message) {
    Json out = Json::array();
    out.push_back(Json(ok));
    out.push_back(Json(message));
    return out;
}

Json triple(bool ok, const std::string& message, const Json& extra) {
    Json out = Json::array();
    out.push_back(Json(ok));
    out.push_back(Json(message));
    out.push_back(extra);
    return out;
}

// ---------- 教师手机号 ----------

Json do_get_phone(const Json&) {
    std::lock_guard<std::mutex> guard(g_mutex);
    return Json(to_text(load()["phone"]));
}

Json do_set_phone(const Json& args) {
    const std::string phone = trim(arg_text_or_empty(args, "phone"));
    if (!phone.empty() && (!is_true_digits(phone) || phone.size() < 6)) {
        return pair(false, "手机号格式不正确");
    }
    std::lock_guard<std::mutex> guard(g_mutex);
    Json data = load();
    data.set("phone", Json(phone));
    std::string error;
    if (!try_save(data, &error)) return pair(false, error);
    return pair(true, phone.empty() ? "已解绑手机号" : "手机号已绑定");
}

// 调用方已持有锁时不可用：内部自行加锁
bool verify_phone_bool(const std::string& phone) {
    const std::string target = trim(phone);
    std::lock_guard<std::mutex> guard(g_mutex);
    const std::string saved = to_text(load()["phone"]);
    return !saved.empty() && saved == target;
}

Json do_verify_phone(const Json& args) {
    return Json(verify_phone_bool(arg_text_or_empty(args, "phone")));
}

// ---------- 学生密钥 ----------

Json do_student_is_custom(const Json& args) {
    const std::string sid = to_text(arg_json(args, "sid"));
    std::lock_guard<std::mutex> guard(g_mutex);
    return Json(load()["students"].contains(sid));
}

Json do_student_verify(const Json& args) {
    const std::string sid = to_text(arg_json(args, "sid"));
    const std::string key = arg_text_or_empty(args, "key");
    if (key.empty()) return Json(false);
    std::lock_guard<std::mutex> guard(g_mutex);
    const Json record = load()["students"][sid];
    if (is_falsy(record)) return Json(sid.empty() ? false : key == sid);  // 默认密钥 = 学号
    return Json(hash_key(key, field_text(record, "salt")) == field_text(record, "hash"));
}

Json do_student_set_key(const Json& args) {
    const std::string sid = to_text(arg_json(args, "sid"));
    const std::string new_key = arg_text_or_empty(args, "new_key");
    if (new_key.empty()) return pair(false, "新密钥不能为空");
    std::lock_guard<std::mutex> guard(g_mutex);
    Json data = load();
    const std::string salt = new_salt();
    Json record = Json::object();
    record.set("salt", Json(salt));
    record.set("hash", Json(hash_key(new_key, salt)));
    Json students = data["students"];
    students.set(sid, record);
    data.set("students", students);
    std::string error;
    if (!try_save(data, &error)) return pair(false, error);
    return pair(true, "学生密钥已更新");
}

Json do_student_reset_with_phone(const Json& args) {
    if (!verify_phone_bool(arg_text_or_empty(args, "phone"))) {
        return pair(false, "手机号与教师绑定的号码不一致");
    }
    return do_student_set_key(args);
}

Json do_rename_student(const Json& args) {
    const std::string old_sid = to_text(arg_json(args, "old_sid"));
    const std::string new_sid = to_text(arg_json(args, "new_sid"));
    if (old_sid.empty() || new_sid.empty() || old_sid == new_sid) return pair(true, "无需迁移");
    std::lock_guard<std::mutex> guard(g_mutex);
    Json data = load();
    Json students = data["students"];
    if (students.contains(new_sid)) return pair(false, "新学号已有自定义密钥，无法迁移");
    if (students.contains(old_sid)) {
        const Json record = students[old_sid];
        students.remove_key(old_sid);
        students.set(new_sid, record);  // 与 Python pop + 赋值一致：新键追加到末尾
    }
    data.set("students", students);
    Json duties = data["duties"];
    for (std::size_t i = 0; i < duties.size(); ++i) {
        if (to_text(duties[i]["sid"]) == old_sid) duties[i].set("sid", Json(new_sid));
    }
    data.set("duties", duties);
    std::string error;
    if (!try_save(data, &error)) return pair(false, error);
    return pair(true, "已迁移学生密钥与值日生任命");
}

// ---------- 值日生任命 ----------

Json do_duties(const Json&) {
    std::lock_guard<std::mutex> guard(g_mutex);
    return load()["duties"];
}

Json do_duties_for(const Json& args) {
    const std::string sid = to_text(arg_json(args, "sid"));
    std::lock_guard<std::mutex> guard(g_mutex);
    const Json all = load()["duties"];
    Json out = Json::array();
    for (const auto& duty : all.elements()) {
        if (to_text(duty["sid"]) == sid) out.push_back(duty);
    }
    return out;
}

Json do_add_duty(const Json& args) {
    const std::string sid = trim(arg_text_or_empty(args, "sid"));
    const std::string name = trim(arg_text_or_empty(args, "name"));
    const std::string role = trim(arg_text_or_empty(args, "role"));
    const std::string kind = arg_text_or_empty(args, "kind");
    if (sid.empty() || name.empty() || role.empty()) {
        return triple(false, "学号、姓名、职务都不能为空", Json());
    }
    if (kind != KIND_SCORE && kind != KIND_HYGIENE) return triple(false, "职务类型不正确", Json());
    std::string key = trim(arg_text_or_empty(args, "key"));
    if (key.empty()) key = random_digits(6);

    std::lock_guard<std::mutex> guard(g_mutex);
    Json data = load();
    Json duties = data["duties"];
    for (const auto& duty : duties.elements()) {
        if (to_text(duty["sid"]) == sid && to_text(duty["role"]) == role) {
            return triple(false, name + " 已经是「" + role + "」，请勿重复任命", Json());
        }
    }
    const std::string salt = new_salt();
    Json duty = Json::object();
    duty.set("id", Json(random_hex(6)));
    duty.set("sid", Json(sid));
    duty.set("name", Json(name));
    duty.set("role", Json(role));
    duty.set("kind", Json(kind));
    duty.set("salt", Json(salt));
    duty.set("hash", Json(hash_key(key, salt)));
    duty.set("created", Json(now_epoch()));
    duties.push_back(duty);
    data.set("duties", duties);
    std::string error;
    if (!try_save(data, &error)) return triple(false, error, Json());
    Json with_key = duty;
    with_key.set("plain_key", Json(key));
    return triple(true, "已任命 " + name + " 为「" + role + "」，专用密钥：" + key, with_key);
}

bool duty_id_matches(const Json& duty, const std::string& duty_id) {
    const Json* value = duty.find("id");
    return value && value->is_string() && value->as_string() == duty_id;
}

Json do_remove_duty(const Json& args) {
    const std::string duty_id = arg_text_or_empty(args, "duty_id");
    std::lock_guard<std::mutex> guard(g_mutex);
    Json data = load();
    const Json before = data["duties"];
    Json kept = Json::array();
    for (const auto& duty : before.elements()) {
        if (!duty_id_matches(duty, duty_id)) kept.push_back(duty);
    }
    if (kept.size() == before.size()) return pair(false, "未找到该任命");
    data.set("duties", kept);
    std::string error;
    if (!try_save(data, &error)) return pair(false, error);
    return pair(true, "任命已撤销");
}

Json do_find_duty(const Json& args) {
    const std::string duty_id = arg_text_or_empty(args, "duty_id");
    std::lock_guard<std::mutex> guard(g_mutex);
    const Json all = load()["duties"];
    for (const auto& duty : all.elements()) {
        if (duty_id_matches(duty, duty_id)) return duty;
    }
    return Json();
}

Json do_duty_verify(const Json& args) {
    const Json& duty = arg_json(args, "duty");
    const std::string key = arg_text_or_empty(args, "key");
    if (is_falsy(duty) || key.empty()) return Json(false);
    return Json(hash_key(key, field_text(duty, "salt")) == field_text(duty, "hash"));
}

Json do_duty_set_key(const Json& args) {
    const std::string duty_id = arg_text_or_empty(args, "duty_id");
    const std::string new_key = arg_text_or_empty(args, "new_key");
    if (new_key.empty()) return pair(false, "新密钥不能为空");
    std::lock_guard<std::mutex> guard(g_mutex);
    Json data = load();
    Json duties = data["duties"];
    bool found = false;
    for (auto& duty : duties.elements()) {
        if (!duty_id_matches(duty, duty_id)) continue;
        const std::string salt = new_salt();
        duty.set("salt", Json(salt));
        duty.set("hash", Json(hash_key(new_key, salt)));
        found = true;
        break;
    }
    if (!found) return pair(false, "未找到该任命");
    data.set("duties", duties);
    std::string error;
    if (!try_save(data, &error)) return pair(false, error);
    return pair(true, "值日生密钥已更新");
}

Json do_duty_reset_with_phone(const Json& args) {
    if (!verify_phone_bool(arg_text_or_empty(args, "phone"))) {
        return pair(false, "手机号与教师绑定的号码不一致");
    }
    return do_duty_set_key(args);
}

Json do_kind_label(const Json& args) {
    const std::string kind = arg_text_or_empty(args, "kind");
    if (kind == KIND_SCORE) return Json("积分管理");
    if (kind == KIND_HYGIENE) return Json("卫生管理");
    return Json(kind);
}

}  // namespace

void register_core_roles() {
    register_action("core.roles.get_phone", do_get_phone);
    register_action("core.roles.set_phone", do_set_phone);
    register_action("core.roles.verify_phone", do_verify_phone);
    register_action("core.roles.student_is_custom", do_student_is_custom);
    register_action("core.roles.student_verify", do_student_verify);
    register_action("core.roles.student_set_key", do_student_set_key);
    register_action("core.roles.student_reset_with_phone", do_student_reset_with_phone);
    register_action("core.roles.rename_student", do_rename_student);
    register_action("core.roles.duties", do_duties);
    register_action("core.roles.duties_for", do_duties_for);
    register_action("core.roles.add_duty", do_add_duty);
    register_action("core.roles.remove_duty", do_remove_duty);
    register_action("core.roles.find_duty", do_find_duty);
    register_action("core.roles.duty_verify", do_duty_verify);
    register_action("core.roles.duty_set_key", do_duty_set_key);
    register_action("core.roles.duty_reset_with_phone", do_duty_reset_with_phone);
    register_action("core.roles.kind_label", do_kind_label);
}

}  // namespace tt
