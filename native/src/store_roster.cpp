// 积分 / 卫生归档（XLSX）、定时重置、设置项与名册辅助。
// 归档写出使用自实现的最小 XLSX 写出器（ZIP stored + inlineStr），不依赖第三方库。
#include "tt/api.hpp"
#include "tt/fs.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <map>
#include <mutex>
#include <set>
#include <string>
#include <utility>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#else
#include <fcntl.h>
#include <unistd.h>
#endif

namespace tt {
namespace {

// ===================== 时间工具 =====================
struct Dt {
    int y = 1970, m = 1, d = 1, hh = 0, mi = 0, ss = 0;
};

bool is_leap(int y) { return (y % 4 == 0 && y % 100 != 0) || y % 400 == 0; }

int days_in_month(int y, int m) {
    static const int kDays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (m == 2 && is_leap(y)) return 29;
    return (m >= 1 && m <= 12) ? kDays[m - 1] : 31;
}

long long days_from_civil(int y, int m, int d) {  // Howard Hinnant 历法算法
    y -= m <= 2 ? 1 : 0;
    const long long era = (y >= 0 ? y : y - 399) / 400;
    const unsigned yoe = static_cast<unsigned>(y - era * 400);
    const unsigned doy = static_cast<unsigned>((153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1);
    const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + static_cast<long long>(doe) - 719468;
}

void civil_from_days(long long z, int* y, int* m, int* d) {
    z += 719468;
    const long long era = (z >= 0 ? z : z - 146096) / 146097;
    const unsigned doe = static_cast<unsigned>(z - era * 146097);
    const unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    const long long yy = static_cast<long long>(yoe) + era * 400;
    const unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    const unsigned mp = (5 * doy + 2) / 153;
    const unsigned dd = doy - (153 * mp + 2) / 5 + 1;
    const unsigned mm = mp < 10 ? mp + 3 : mp - 9;
    *y = static_cast<int>(yy + (mm <= 2 ? 1 : 0));
    *m = static_cast<int>(mm);
    *d = static_cast<int>(dd);
}

std::string pad2(int v) {
    std::string s = v < 10 ? "0" : "";
    return s + std::to_string(v);
}

// strftime("%Y-%m-%d %H:%M:%S") / "%Y-%m-%d" / "%Y%m%d" / "%m-%d %H:%M" 等常用形态
std::string fmt_dt(const Dt& t, const std::string& pattern) {
    std::string out;
    for (std::size_t i = 0; i < pattern.size(); ++i) {
        if (pattern[i] != '%' || i + 1 >= pattern.size()) {
            out.push_back(pattern[i]);
            continue;
        }
        switch (pattern[++i]) {
            case 'Y': out += std::to_string(t.y); break;
            case 'm': out += pad2(t.m); break;
            case 'd': out += pad2(t.d); break;
            case 'H': out += pad2(t.hh); break;
            case 'M': out += pad2(t.mi); break;
            case 'S': out += pad2(t.ss); break;
            case '%': out.push_back('%'); break;
            default: out.push_back('%'); out.push_back(pattern[i]); break;
        }
    }
    return out;
}

std::string fmt_time(const Dt& t) { return fmt_dt(t, "%Y-%m-%d %H:%M:%S"); }
std::string fmt_day(const Dt& t) { return fmt_dt(t, "%Y-%m-%d"); }

Dt dt_add_days(const Dt& t, long long days) {
    Dt out = t;
    civil_from_days(days_from_civil(t.y, t.m, t.d) + days, &out.y, &out.m, &out.d);
    return out;
}

long long dt_key(const Dt& t) {
    return (((days_from_civil(t.y, t.m, t.d) * 24 + t.hh) * 60 + t.mi) * 60 + t.ss);
}

// 周一 = 0，与 Python datetime.weekday() 一致
int weekday_of(const Dt& t) {
    long long days = days_from_civil(t.y, t.m, t.d);
    long long rem = (days + 3) % 7;  // 1970-01-01 是周四
    if (rem < 0) rem += 7;
    return static_cast<int>(rem);
}

// 解析 "YYYY-MM-DD HH:MM:SS"；也接受纯日期与 'T' 分隔。失败返回 false
bool parse_dt_text(const std::string& text, Dt* out) {
    int y = 0, m = 0, d = 0, hh = 0, mi = 0, ss = 0;
    if (std::sscanf(text.c_str(), "%d-%d-%d%*c%d:%d:%d", &y, &m, &d, &hh, &mi, &ss) == 6) {
        // 完整时间
    } else if (std::sscanf(text.c_str(), "%d-%d-%d", &y, &m, &d) == 3) {
        hh = mi = ss = 0;
    } else {
        return false;
    }
    if (y < 1 || m < 1 || m > 12 || d < 1 || d > days_in_month(y, m) || hh < 0 || hh > 23 ||
        mi < 0 || mi > 59 || ss < 0 || ss > 60) {
        return false;
    }
    out->y = y;
    out->m = m;
    out->d = d;
    out->hh = hh;
    out->mi = mi;
    out->ss = ss;
    return true;
}

bool parse_dt_json(const Json& value, Dt* out) {
    if (!value.is_string()) return false;
    return parse_dt_text(value.as_string(), out);
}

void utc_from_epoch(long long epoch_sec, Dt* out) {
    std::time_t stamp = static_cast<std::time_t>(epoch_sec);
    std::tm tmv{};
#ifdef _WIN32
    gmtime_s(&tmv, &stamp);
#else
    gmtime_r(&stamp, &tmv);
#endif
    out->y = tmv.tm_year + 1900;
    out->m = tmv.tm_mon + 1;
    out->d = tmv.tm_mday;
    out->hh = tmv.tm_hour;
    out->mi = tmv.tm_min;
    out->ss = tmv.tm_sec;
}

Dt dt_now() {
#ifdef _WIN32
    FILETIME ft;
    ::GetSystemTimeAsFileTime(&ft);
    const long long ticks = (static_cast<long long>(ft.dwHighDateTime) << 32) |
                            static_cast<long long>(ft.dwLowDateTime);
    Dt out;
    utc_from_epoch(ticks / 10000000LL - 11644473600LL, &out);
    return out;
#else
    Dt out;
    utc_from_epoch(static_cast<long long>(std::time(nullptr)), &out);
    return out;
#endif
}

long long now_epoch_sec() {
#ifdef _WIN32
    FILETIME ft;
    ::GetSystemTimeAsFileTime(&ft);
    const long long ticks = (static_cast<long long>(ft.dwHighDateTime) << 32) |
                            static_cast<long long>(ft.dwLowDateTime);
    return ticks / 10000000LL - 11644473600LL;
#else
    return static_cast<long long>(std::time(nullptr));
#endif
}

// ISO 周（"%G-W%V"）
std::string iso_week(const Dt& t) {
    const long long days = days_from_civil(t.y, t.m, t.d);
    const int wd = weekday_of(t);
    const long long monday = days - wd;
    const Dt monday_dt = [&] {
        Dt m;
        civil_from_days(monday, &m.y, &m.m, &m.d);
        return m;
    }();
    const Dt thursday = dt_add_days(monday_dt, 3);
    // ISO 年第 1 周的周一是「含 1 月 4 日那一周的周一」
    const long long jan4 = days_from_civil(thursday.y, 1, 4);
    const long long week1_monday = jan4 - weekday_of(Dt{thursday.y, 1, 4, 0, 0, 0});
    const long long week =
        (days_from_civil(thursday.y, thursday.m, thursday.d) - week1_monday) / 7 + 1;
    return std::to_string(thursday.y) + "-W" + pad2(static_cast<int>(week));
}

// ===================== ZIP（写出用 stored，保留旧条目时原样搬运） =====================
struct Crc32Table {
    std::uint32_t v[256];
    Crc32Table() {
        for (std::uint32_t i = 0; i < 256; ++i) {
            std::uint32_t c = i;
            for (int k = 0; k < 8; ++k) c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
            v[i] = c;
        }
    }
};

std::uint32_t crc32_of(const std::string& data) {
    static const Crc32Table table;
    std::uint32_t crc = 0xFFFFFFFFu;
    for (unsigned char ch : data) crc = table.v[(crc ^ ch) & 0xFF] ^ (crc >> 8);
    return crc ^ 0xFFFFFFFFu;
}

void put_le16(std::string& out, std::uint32_t value) {
    out.push_back(static_cast<char>(value & 0xFF));
    out.push_back(static_cast<char>((value >> 8) & 0xFF));
}

void put_le32(std::string& out, std::uint32_t value) {
    for (int i = 0; i < 4; ++i) out.push_back(static_cast<char>((value >> (8 * i)) & 0xFF));
}

std::uint32_t get_le16(const std::string& data, std::size_t pos) {
    if (pos + 2 > data.size()) return 0;
    return static_cast<std::uint32_t>(static_cast<unsigned char>(data[pos])) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(data[pos + 1])) << 8);
}

std::uint32_t get_le32(const std::string& data, std::size_t pos) {
    if (pos + 4 > data.size()) return 0;
    std::uint32_t value = 0;
    for (int i = 0; i < 4; ++i) {
        value |= static_cast<std::uint32_t>(static_cast<unsigned char>(data[pos + i])) << (8 * i);
    }
    return value;
}

struct RawEntry {
    std::string name;
    std::string payload;  // 原样搬运时为压缩数据，否则为未压缩内容
    std::uint32_t crc = 0;
    std::uint32_t usize = 0;
    std::uint32_t csize = 0;
    std::uint16_t method = 0;
};

// stored 条目
RawEntry make_stored(const std::string& name, std::string content) {
    RawEntry entry;
    entry.name = name;
    entry.crc = crc32_of(content);
    entry.usize = static_cast<std::uint32_t>(content.size());
    entry.csize = entry.usize;
    entry.method = 0;
    entry.payload = std::move(content);
    return entry;
}

std::string build_zip(const std::vector<RawEntry>& entries) {
    std::string out;
    std::vector<std::uint32_t> offsets;
    offsets.reserve(entries.size());
    for (const auto& entry : entries) {
        offsets.push_back(static_cast<std::uint32_t>(out.size()));
        put_le32(out, 0x04034b50u);
        put_le16(out, 20);
        put_le16(out, 0x0800);  // 文件名按 UTF-8 编码
        put_le16(out, entry.method);
        put_le16(out, 0);       // 时间
        put_le16(out, 0x21);    // 日期：1980-01-01
        put_le32(out, entry.crc);
        put_le32(out, entry.csize);
        put_le32(out, entry.usize);
        put_le16(out, static_cast<std::uint32_t>(entry.name.size()));
        put_le16(out, 0);
        out += entry.name;
        out += entry.payload;
    }
    const std::uint32_t central_start = static_cast<std::uint32_t>(out.size());
    for (std::size_t i = 0; i < entries.size(); ++i) {
        const auto& entry = entries[i];
        put_le32(out, 0x02014b50u);
        put_le16(out, 20);
        put_le16(out, 20);
        put_le16(out, 0x0800);
        put_le16(out, entry.method);
        put_le16(out, 0);
        put_le16(out, 0x21);
        put_le32(out, entry.crc);
        put_le32(out, entry.csize);
        put_le32(out, entry.usize);
        put_le16(out, static_cast<std::uint32_t>(entry.name.size()));
        put_le16(out, 0);
        put_le16(out, 0);
        put_le16(out, 0);
        put_le16(out, 0);
        put_le32(out, 0);
        put_le32(out, offsets[i]);
        out += entry.name;
    }
    const std::uint32_t central_size = static_cast<std::uint32_t>(out.size()) - central_start;
    put_le32(out, 0x06054b50u);
    put_le16(out, 0);
    put_le16(out, 0);
    put_le16(out, static_cast<std::uint32_t>(entries.size()));
    put_le16(out, static_cast<std::uint32_t>(entries.size()));
    put_le32(out, central_size);
    put_le32(out, central_start);
    put_le16(out, 0);
    return out;
}

// ---------- 读取旧工作簿需要的最小 inflate（raw deflate） ----------
class BitReader {
public:
    BitReader(const unsigned char* data, std::size_t size) : data_(data), size_(size) {}

    long bits(int need) {
        while (count_ < need) {
            if (pos_ >= size_) return -1;
            buffer_ |= static_cast<std::uint32_t>(data_[pos_++]) << count_;
            count_ += 8;
        }
        const long value = static_cast<long>(buffer_ & ((1u << need) - 1));
        buffer_ >>= need;
        count_ -= need;
        return value;
    }

    void align() {
        buffer_ = 0;
        count_ = 0;
    }

private:
    const unsigned char* data_;
    std::size_t size_;
    std::size_t pos_ = 0;
    std::uint32_t buffer_ = 0;
    int count_ = 0;
};

struct Huffman {
    short count[16] = {0};
    short symbol[288] = {0};
};

bool build_huffman(Huffman* h, const short* lengths, int n) {
    for (int i = 0; i < 16; ++i) h->count[i] = 0;
    for (int i = 0; i < n; ++i) h->count[lengths[i]]++;
    if (h->count[0] == n) return true;
    int left = 1;
    for (int len = 1; len < 16; ++len) {
        left <<= 1;
        left -= h->count[len];
        if (left < 0) return false;
    }
    short offs[16] = {0};
    for (int len = 1; len < 15; ++len) offs[len + 1] = static_cast<short>(offs[len] + h->count[len]);
    for (int symbol = 0; symbol < n; ++symbol) {
        if (lengths[symbol]) h->symbol[offs[lengths[symbol]]++] = static_cast<short>(symbol);
    }
    return true;
}

int decode_symbol(BitReader* br, const Huffman* h) {
    int code = 0, first = 0, index = 0;
    for (int len = 1; len < 16; ++len) {
        const long bit = br->bits(1);
        if (bit < 0) return -1;
        code |= static_cast<int>(bit);
        const int count = h->count[len];
        if (code - count < first) return h->symbol[index + (code - first)];
        index += count;
        first = (first + count) << 1;
        code <<= 1;
    }
    return -1;
}

bool inflate_raw(const std::string& input, std::string* out) {
    static const short kLengthBase[29] = {3,  4,  5,  6,  7,  8,  9,  10, 11,  13,  15,  17,
                                          19, 23, 27, 31, 35, 43, 51, 59, 67,  83,  99,  115,
                                          131, 163, 195, 227, 258};
    static const short kLengthExtra[29] = {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2,
                                           2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0};
    static const short kDistBase[30] = {1,    2,    3,    4,    5,    7,     9,     13,    17,
                                        25,   33,   49,   65,   97,   129,   193,   257,   385,
                                        513,  769,  1025, 1537, 2049, 3073,  4097,  6145,  8193,
                                        12289, 16385, 24577};
    static const short kDistExtra[30] = {0, 0, 0, 0, 1, 1, 2, 2,  3,  3,  4,  4,  5,  5,  6,
                                         6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13};
    static const short kOrder[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14,
                                     1,  15};

    BitReader br(reinterpret_cast<const unsigned char*>(input.data()), input.size());
    out->clear();
    Huffman lit, dist;
    short lengths[320];
    long last = 0;
    while (true) {
        last = br.bits(1);
        if (last < 0) return false;
        const long type = br.bits(2);
        if (type < 0) return false;
        if (type == 0) {
            // 非压缩块：长度后是字节对齐的原始数据
            br.align();
            const long len = br.bits(16);
            const long nlen = br.bits(16);
            if (len < 0 || nlen < 0) return false;
            for (long i = 0; i < len; ++i) {
                const long byte = br.bits(8);
                if (byte < 0) return false;
                out->push_back(static_cast<char>(byte));
            }
            if (last) break;
            continue;
        }
        if (type == 1) {
            for (int i = 0; i < 144; ++i) lengths[i] = 8;
            for (int i = 144; i < 256; ++i) lengths[i] = 9;
            for (int i = 256; i < 280; ++i) lengths[i] = 7;
            for (int i = 280; i < 288; ++i) lengths[i] = 8;
            if (!build_huffman(&lit, lengths, 288)) return false;
            for (int i = 0; i < 30; ++i) lengths[i] = 5;
            if (!build_huffman(&dist, lengths, 30)) return false;
        } else if (type == 2) {
            const long hlit = br.bits(5), hdist = br.bits(5), hclen = br.bits(4);
            if (hlit < 0 || hdist < 0 || hclen < 0) return false;
            const int nlen = static_cast<int>(hlit) + 257;
            const int ndist = static_cast<int>(hdist) + 1;
            const int ncode = static_cast<int>(hclen) + 4;
            for (int i = 0; i < 19; ++i) lengths[i] = 0;
            for (int i = 0; i < ncode; ++i) {
                const long value = br.bits(3);
                if (value < 0) return false;
                lengths[kOrder[i]] = static_cast<short>(value);
            }
            Huffman lencode;
            if (!build_huffman(&lencode, lengths, 19)) return false;
            int index = 0;
            while (index < nlen + ndist) {
                const int symbol = decode_symbol(&br, &lencode);
                if (symbol < 0) return false;
                if (symbol < 16) {
                    lengths[index++] = static_cast<short>(symbol);
                    continue;
                }
                short length = 0;
                long repeat = 0;
                if (symbol == 16) {
                    if (index == 0) return false;
                    length = lengths[index - 1];
                    repeat = br.bits(2);
                    if (repeat >= 0) repeat += 3;
                } else if (symbol == 17) {
                    repeat = br.bits(3);
                    if (repeat >= 0) repeat += 3;
                } else {
                    repeat = br.bits(7);
                    if (repeat >= 0) repeat += 11;
                }
                if (repeat < 0) return false;
                if (index + repeat > nlen + ndist) return false;
                while (repeat-- > 0) lengths[index++] = length;
            }
            if (!build_huffman(&lit, lengths, nlen)) return false;
            if (!build_huffman(&dist, lengths + nlen, ndist)) return false;
        } else {
            return false;
        }
        // 解码长度 / 距离，直到块结束符 256
        bool finished = false;
        while (!finished) {
            const int symbol = decode_symbol(&br, &lit);
            if (symbol < 0) return false;
            if (symbol < 256) {
                out->push_back(static_cast<char>(symbol));
            } else if (symbol == 256) {
                finished = true;
            } else {
                const int idx = symbol - 257;
                if (idx >= 29) return false;
                long extra = br.bits(kLengthExtra[idx]);
                if (extra < 0) return false;
                const long length = kLengthBase[idx] + extra;
                const int dsym = decode_symbol(&br, &dist);
                if (dsym < 0 || dsym >= 30) return false;
                extra = br.bits(kDistExtra[dsym]);
                if (extra < 0) return false;
                const long distance = kDistBase[dsym] + extra;
                if (distance <= 0 || static_cast<long>(out->size()) < distance) return false;
                for (long i = 0; i < length; ++i) {
                    out->push_back((*out)[out->size() - static_cast<std::size_t>(distance)]);
                }
            }
        }
        if (last) break;
    }
    return true;
}

// ===================== 数据文件与通用读写 =====================
std::mutex g_lock;

std::string data_path(const std::string& name) { return fs::data_file(name); }

void archive_log(const std::string& message) {
    try {
        const std::string dir = data_path("logs");
        fs::ensure_dir(dir);
        fs::append_text(fs::join(dir, "archive.log"),
                        "[" + fmt_time(dt_now()) + "] " + message + "\n");
    } catch (...) {
        // 日志失败不影响主流程
    }
}

Json read_json_file(const std::string& path, const Json& fallback) {
    if (!fs::exists(path)) return fallback;
    const std::string text = fs::read_text(path, std::string());
    Json value;
    if (text.empty() || !Json::try_parse(text, &value, nullptr)) return fallback;
    return value;
}

void write_json_file(const std::string& path, const Json& value) {
    try {
        fs::write_text(path, value.dump(2));
    } catch (const std::exception& exc) {
        archive_log(std::string("写入 ") + fs::filename(path) + " 失败：" + exc.what());
    }
}

Json load_groups_data() {
    Json value = read_json_file(data_path("group_data.txt"), Json::object());
    return value.is_object() ? value : Json::object();
}

// 兼容历史整数与新小数分值；非数字 / 非有限值按默认值
double as_double_value(const Json& value, double fallback) {
    if (value.is_number()) {
        const double number = value.as_double(fallback);
        return std::isfinite(number) ? number : fallback;
    }
    if (value.is_string()) {
        const std::string& text = value.as_string();
        if (text.empty()) return fallback;
        char* end = nullptr;
        const double number = std::strtod(text.c_str(), &end);
        if (end == text.c_str() || (end && *end != '\0') || !std::isfinite(number)) return fallback;
        return number;
    }
    if (value.is_bool()) return value.as_bool() ? 1.0 : 0.0;
    return fallback;
}

double as_number(const Json& value) { return as_double_value(value, 0.0); }

double round2(double value) { return std::round(value * 100.0) / 100.0; }

std::string num_text(double value) {
    if (std::fabs(value - std::floor(value)) < 1e-9) {
        return std::to_string(static_cast<long long>(std::llround(value)));
    }
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%.10g", value);
    return buf;
}

// 单条记录对总分的贡献（加分正、扣分负）
double record_delta(const Json& rec) {
    if (!rec.is_object()) return 0.0;
    const double score = std::fabs(as_number(rec["score"]));
    return rec["operate"].is_string() && rec["operate"].as_string() == "扣分" ? -score : score;
}

double sum_records(const Json& records) {
    double total = 0.0;
    for (std::size_t i = 0; i < records.size(); ++i) total += record_delta(records[i]);
    return total;
}

double student_total(const Json& info) {
    if (!info.is_object()) return 0.0;
    return sum_records(info["records"]);
}

double group_legacy_total(const Json& group) {
    if (!group.is_object()) return 0.0;
    return sum_records(group["record"]);
}

double group_own_total(const Json& group) {
    if (!group.is_object()) return 0.0;
    return sum_records(group["group_records"]);
}

double group_total(const Json& group, const Json& stu) {
    double total = group_legacy_total(group) + group_own_total(group);
    const Json& members = group["members"];
    for (std::size_t i = 0; i < members.size(); ++i) {
        if (!members[i].is_string()) continue;
        const Json* info = stu.find(members[i].as_string());
        if (info && info->is_object()) total += student_total(*info);
    }
    return total;
}

// 学号 → 小组名
std::map<std::string, std::string> student_group_map(const Json& groups, const Json& stu) {
    std::map<std::string, std::string> result;
    for (const auto& gitem : groups.items()) {
        if (!gitem.second.is_object()) continue;
        const Json& members = gitem.second["members"];
        for (std::size_t i = 0; i < members.size(); ++i) {
            if (!members[i].is_string()) continue;
            const std::string sid = members[i].as_string();
            if (stu.contains(sid) && !result.count(sid)) result[sid] = gitem.first;
        }
    }
    return result;
}

// ===================== XLSX 基础 =====================
// 按 UTF-8 字符截断，避免把多字节汉字切坏（Excel 工作表名上限 31 字符）
std::string truncate_chars(const std::string& text, std::size_t limit) {
    std::size_t count = 0, pos = 0;
    while (pos < text.size() && count < limit) {
        const unsigned char ch = static_cast<unsigned char>(text[pos]);
        std::size_t len = 1;
        if (ch >= 0xF0) {
            len = 4;
        } else if (ch >= 0xE0) {
            len = 3;
        } else if (ch >= 0xC0) {
            len = 2;
        }
        if (pos + len > text.size()) len = text.size() - pos;
        pos += len;
        ++count;
    }
    return text.substr(0, pos);
}

std::string unique_sheet_name(const std::set<std::string>& names, const std::string& base_in) {
    const std::string base = truncate_chars(base_in, 31);
    if (!names.count(base)) return base;
    for (int i = 2; i < 100; ++i) {
        const std::string suffix = "-" + std::to_string(i);
        if (suffix.size() >= 31) continue;
        const std::string cand = truncate_chars(base, 31 - suffix.size()) + suffix;
        if (!names.count(cand)) return cand;
    }
    const std::string stamp = fmt_dt(dt_now(), "%Y%m%d%H%M%S");
    const std::string cand = truncate_chars(base, 28) + stamp.substr(stamp.size() - 3);
    if (!names.count(cand)) return cand;
    return truncate_chars(cand + std::to_string(names.size()), 31);
}

std::string xml_escape(const std::string& text) {
    std::string out;
    out.reserve(text.size() + 8);
    for (char ch : text) {
        switch (ch) {
            case '&': out += "&amp;"; break;
            case '<': out += "&lt;"; break;
            case '>': out += "&gt;"; break;
            case '"': out += "&quot;"; break;
            case '\'': out += "&apos;"; break;
            default: out.push_back(ch); break;
        }
    }
    return out;
}

std::string cell_ref(std::size_t row, std::size_t col) {
    std::string letters;
    std::size_t n = col;
    while (n > 0) {
        letters.insert(letters.begin(), static_cast<char>('A' + static_cast<int>((n - 1) % 26)));
        n = (n - 1) / 26;
    }
    return letters + std::to_string(row);
}

std::string xml_unescape(const std::string& text) {
    std::string out;
    out.reserve(text.size());
    std::size_t pos = 0;
    while (pos < text.size()) {
        if (text[pos] != '&') {
            out.push_back(text[pos++]);
            continue;
        }
        const std::size_t semi = text.find(';', pos);
        if (semi == std::string::npos) {
            out.push_back(text[pos++]);
            continue;
        }
        const std::string name = text.substr(pos + 1, semi - pos - 1);
        if (name == "amp") {
            out.push_back('&');
        } else if (name == "lt") {
            out.push_back('<');
        } else if (name == "gt") {
            out.push_back('>');
        } else if (name == "quot") {
            out.push_back('"');
        } else if (name == "apos") {
            out.push_back('\'');
        } else if (name.size() > 1 && name[0] == '#') {
            const long code = name[1] == 'x' || name[1] == 'X'
                                  ? std::strtol(name.c_str() + 2, nullptr, 16)
                                  : std::strtol(name.c_str() + 1, nullptr, 10);
            if (code > 0 && code <= 0x10FFFF) {
                const unsigned int cp = static_cast<unsigned int>(code);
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
        } else {
            out += text.substr(pos, semi - pos + 1);
        }
        pos = semi + 1;
    }
    return out;
}

struct Cell {
    std::string text;
    double num = 0.0;
    bool numeric = false;
};
using Row = std::vector<Cell>;

Cell text_cell(std::string value) {
    Cell cell;
    cell.text = std::move(value);
    return cell;
}

Cell num_cell(double value) {
    Cell cell;
    cell.num = value;
    cell.numeric = true;
    return cell;
}

std::string cell_xml(const Cell& cell, std::size_t row, std::size_t col) {
    std::string xml = "<c r=\"" + cell_ref(row, col) + "\"";
    if (cell.numeric) {
        xml += "><v>" + num_text(cell.num) + "</v></c>";
        return xml;
    }
    xml += " t=\"inlineStr\"><is><t";
    if (!cell.text.empty() && (cell.text.front() == ' ' || cell.text.back() == ' ')) {
        xml += " xml:space=\"preserve\"";
    }
    xml += ">" + xml_escape(cell.text) + "</t></is></c>";
    return xml;
}

std::string rows_xml(const std::vector<Row>& rows, std::size_t first_row) {
    std::string xml;
    for (std::size_t i = 0; i < rows.size(); ++i) {
        if (rows[i].empty()) continue;
        const std::size_t row_no = first_row + i;
        xml += "<row r=\"" + std::to_string(row_no) + "\">";
        for (std::size_t j = 0; j < rows[i].size(); ++j) xml += cell_xml(rows[i][j], row_no, j + 1);
        xml += "</row>";
    }
    return xml;
}

std::string sheet_xml(const std::vector<Row>& rows) {
    std::size_t max_cols = 0;
    for (const auto& row : rows) max_cols = std::max(max_cols, row.size());
    std::string xml = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>";
    xml += "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">";
    if (!rows.empty() && max_cols > 0) {
        xml += "<dimension ref=\"A1:" + cell_ref(rows.size(), max_cols) + "\"/>";
    }
    xml += "<sheetData>" + rows_xml(rows, 1) + "</sheetData></worksheet>";
    return xml;
}

// ===================== 读取旧工作簿（只解析自己与 openpyxl 产出的结构） =====================
bool inflate_entry(const std::string& raw, std::uint16_t method, std::string* out) {
    if (method == 0) {
        *out = raw;
        return true;
    }
    if (method == 8) return inflate_raw(raw, out);
    return false;
}

class BinBook {
public:
    // 文件不存在返回 false；存在但结构无法识别同样返回 false
    bool open(const std::string& path) {
        if (!fs::exists(path)) return false;
        bytes = fs::read_bytes(path);
        if (bytes.size() < 22) return false;
        std::size_t eocd = std::string::npos;
        const std::size_t last = bytes.size() - 22;
        const std::size_t limit = last > 65535 ? last - 65535 : 0;
        for (std::size_t i = last + 1; i > limit; --i) {
            if (get_le32(bytes, i - 1) == 0x06054b50u) {
                eocd = i - 1;
                break;
            }
        }
        if (eocd == std::string::npos) return false;
        const std::size_t count = get_le16(bytes, eocd + 10);
        std::size_t pos = get_le32(bytes, eocd + 16);
        for (std::size_t i = 0; i < count; ++i) {
            if (pos + 46 > bytes.size() || get_le32(bytes, pos) != 0x02014b50u) return false;
            RawEntry entry;
            entry.method = static_cast<std::uint16_t>(get_le16(bytes, pos + 10));
            entry.crc = get_le32(bytes, pos + 16);
            entry.csize = get_le32(bytes, pos + 20);
            entry.usize = get_le32(bytes, pos + 24);
            const std::size_t name_len = get_le16(bytes, pos + 28);
            const std::size_t extra_len = get_le16(bytes, pos + 30);
            const std::size_t comment_len = get_le16(bytes, pos + 32);
            const std::size_t local = get_le32(bytes, pos + 42);
            if (pos + 46 + name_len > bytes.size()) return false;
            entry.name = bytes.substr(pos + 46, name_len);
            pos += 46 + name_len + extra_len + comment_len;
            if (local + 30 > bytes.size() || get_le32(bytes, local) != 0x04034b50u) return false;
            const std::size_t start = local + 30 + get_le16(bytes, local + 26) +
                                      get_le16(bytes, local + 28);
            if (start + entry.csize > bytes.size()) return false;
            entry.payload = bytes.substr(start, entry.csize);  // 压缩数据原样保留
            index[entry.name] = entries.size();
            entries.push_back(std::move(entry));
        }
        return true;
    }

    bool has(const std::string& name) const { return index.count(name) > 0; }

    std::string text(const std::string& name) const {
        const auto it = index.find(name);
        if (it == index.end()) return std::string();
        std::string out;
        if (!inflate_entry(entries[it->second].payload, entries[it->second].method, &out)) {
            return std::string();
        }
        return out;
    }

    std::string bytes;
    std::vector<RawEntry> entries;
    std::map<std::string, std::size_t> index;
};

std::string attr_text(const std::string& tag, const std::string& key) {
    const std::string needle = " " + key + "=\"";
    std::size_t at = tag.find(needle);
    if (at == std::string::npos) return std::string();
    at += needle.size();
    const std::size_t stop = tag.find('"', at);
    if (stop == std::string::npos) return std::string();
    return tag.substr(at, stop - at);
}

std::size_t attr_int(const std::string& tag, const std::string& key) {
    const std::string text = attr_text(tag, key);
    if (text.empty()) return 0;
    return static_cast<std::size_t>(std::strtoull(text.c_str(), nullptr, 10));
}

int col_index_of(const std::string& ref) {
    int value = 0;
    for (char ch : ref) {
        if (ch >= 'A' && ch <= 'Z') {
            value = value * 26 + (ch - 'A' + 1);
        } else if (ch >= 'a' && ch <= 'z') {
            value = value * 26 + (ch - 'a' + 1);
        } else {
            break;
        }
    }
    return value;
}

struct SheetGrid {
    std::map<std::size_t, std::map<std::size_t, std::string>> rows;
    std::size_t max_row = 0;
    std::size_t max_col = 0;

    std::string at(std::size_t row, std::size_t col) const {
        const auto row_it = rows.find(row);
        if (row_it == rows.end()) return std::string();
        const auto cell_it = row_it->second.find(col);
        return cell_it == row_it->second.end() ? std::string() : cell_it->second;
    }
};

std::string cell_fragment_value(const std::string& fragment, const std::string& type) {
    if (type == "inlineStr" || type == "str") {
        std::string out;
        std::size_t pos = 0;
        while (true) {
            const std::size_t at = fragment.find("<t", pos);
            if (at == std::string::npos) break;
            const std::size_t tag_end = fragment.find('>', at);
            if (tag_end == std::string::npos) break;
            if (fragment[tag_end - 1] == '/') {  // <t/>
                pos = tag_end + 1;
                continue;
            }
            const std::size_t close = fragment.find("</t>", tag_end);
            if (close == std::string::npos) break;
            out += xml_unescape(fragment.substr(tag_end + 1, close - tag_end - 1));
            pos = close + 4;
        }
        return out;
    }
    const std::size_t at = fragment.find("<v>");
    if (at == std::string::npos) return std::string();
    const std::size_t start = at + 3;
    const std::size_t close = fragment.find("</v>", start);
    if (close == std::string::npos) return std::string();
    return xml_unescape(fragment.substr(start, close - start));
}

void parse_sheet_grid(const std::string& xml, SheetGrid* grid) {
    std::size_t pos = 0;
    std::size_t cur_row = 0, cur_col = 0;
    while (true) {
        const std::size_t at = xml.find('<', pos);
        if (at == std::string::npos) break;
        const std::size_t end = xml.find('>', at);
        if (end == std::string::npos) break;
        const std::string tag = xml.substr(at + 1, end - at - 1);
        if (tag.empty()) {
            pos = end + 1;
            continue;
        }
        if (tag.compare(0, 3, "row") == 0 && (tag.size() == 3 || tag[3] == ' ' || tag[3] == '/')) {
            const std::size_t number = attr_int(tag, "r");
            cur_row = number ? number : cur_row + 1;
            cur_col = 0;
            pos = end + 1;
            continue;
        }
        if (tag[0] == 'c' && (tag.size() == 1 || tag[1] == ' ' || tag[1] == '/')) {
            const std::string ref = attr_text(tag, "r");
            cur_col = ref.empty() ? cur_col + 1 : static_cast<std::size_t>(col_index_of(ref));
            if (cur_col == 0) ++cur_col;
            if (cur_row == 0) cur_row = 1;
            std::string value;
            if (tag.back() == '/') {
                pos = end + 1;
            } else {
                const std::size_t close = xml.find("</c>", end);
                if (close == std::string::npos) break;
                value = cell_fragment_value(xml.substr(end + 1, close - end - 1), attr_text(tag, "t"));
                pos = close + 4;
            }
            if (!value.empty()) grid->rows[cur_row][cur_col] = value;
            grid->max_row = std::max(grid->max_row, cur_row);
            grid->max_col = std::max(grid->max_col, cur_col);
            continue;
        }
        pos = end + 1;
    }
}

// 在已有 sheetData 上追加行，并修正 dimension（保留原有样式与表头）
bool patch_sheet_rows(std::string* xml, const std::string& rows_text, std::size_t max_row,
                      std::size_t max_col) {
    const std::size_t tail = xml->find("</sheetData>");
    if (tail == std::string::npos) return false;
    xml->insert(tail, rows_text);
    const std::size_t dim = xml->find("<dimension ref=\"");
    if (dim != std::string::npos) {
        const std::size_t start = dim + 16;
        const std::size_t stop = xml->find('"', start);
        if (stop != std::string::npos) {
            xml->replace(start, stop - start, "A1:" + cell_ref(max_row, max_col));
        }
    }
    return true;
}

struct Relationship {
    std::string id;
    std::string type;
    std::string target;
};

std::vector<Relationship> parse_relationships(const std::string& xml) {
    std::vector<Relationship> list;
    std::size_t pos = 0;
    while (true) {
        const std::size_t at = xml.find("<Relationship ", pos);
        if (at == std::string::npos) break;
        const std::size_t end = xml.find('>', at);
        if (end == std::string::npos) break;
        const std::string tag = xml.substr(at, end - at);
        Relationship rel;
        rel.id = attr_text(tag, "Id");
        rel.type = attr_text(tag, "Type");
        rel.target = attr_text(tag, "Target");
        if (!rel.type.empty()) list.push_back(rel);
        pos = end + 1;
    }
    return list;
}

struct ContentTypes {
    std::vector<std::pair<std::string, std::string>> defaults;
    std::vector<std::pair<std::string, std::string>> overrides;
};

ContentTypes parse_content_types(const std::string& xml) {
    ContentTypes types;
    std::size_t pos = 0;
    while (true) {
        const std::size_t at = xml.find("<", pos);
        if (at == std::string::npos) break;
        const std::size_t end = xml.find('>', at);
        if (end == std::string::npos) break;
        const std::string tag = xml.substr(at, end - at);
        if (tag.compare(0, 8, "<Default") == 0) {
            types.defaults.emplace_back(attr_text(tag, "Extension"), attr_text(tag, "ContentType"));
        } else if (tag.compare(0, 9, "<Override") == 0) {
            types.overrides.emplace_back(attr_text(tag, "PartName"), attr_text(tag, "ContentType"));
        }
        pos = end + 1;
    }
    return types;
}

// ===================== 工作簿（读取旧文件 + 追加工作表） =====================
const char* kRelsNs = "http://schemas.openxmlformats.org/package/2006/relationships";
const char* kMainNs = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
const char* kRelNs = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const char* kWorksheetType = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet";
const char* kWorksheetCt =
    "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml";
const char* kWorkbookCt =
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml";

class XlsxBook {
public:
    explicit XlsxBook(std::string path) : path_(std::move(path)) {}

    // 打开旧文件；文件不存在或结构无法识别时按空工作簿继续
    bool open() {
        if (!bin_.open(path_)) return false;
        const std::string workbook = bin_.text("xl/workbook.xml");
        if (workbook.empty()) return false;
        rels_ = parse_relationships(bin_.text("xl/_rels/workbook.xml.rels"));
        content_types_ = parse_content_types(bin_.text("[Content_Types].xml"));
        std::size_t pos = 0;
        while (true) {
            const std::size_t at = workbook.find("<sheet ", pos);
            if (at == std::string::npos) break;
            const std::size_t end = workbook.find('>', at);
            if (end == std::string::npos) break;
            const std::string tag = workbook.substr(at, end - at);
            const std::string name = xml_unescape(attr_text(tag, "name"));
            std::string path = relationship_target(attr_text(tag, "r:id"));
            if (!path.empty()) {
                while (!path.empty() && path.front() == '/') path.erase(path.begin());
                if (path.compare(0, 2, "xl") != 0) path = "xl/" + path;
            }
            if (!name.empty()) {
                names_.push_back(name);
                path_by_name_[name] = path;
            }
            pos = end + 1;
        }
        return true;
    }

    const std::vector<std::string>& sheet_names() const { return names_; }

    std::string sheet_path(const std::string& name) const {
        const auto it = path_by_name_.find(name);
        return it == path_by_name_.end() ? std::string() : it->second;
    }

    SheetGrid read_grid(const std::string& path) const {
        SheetGrid grid;
        parse_sheet_grid(bin_.text(path), &grid);
        return grid;
    }

    std::string read_text(const std::string& path) const { return bin_.text(path); }

    void override_sheet(const std::string& path, const std::string& xml) { overrides_[path] = xml; }

    std::string create_sheet(const std::string& name, const std::string& xml) {
        std::size_t index = bin_.entries.size() + added_order_.size() + 1;
        std::string path = "xl/worksheets/sheet" + std::to_string(index) + ".xml";
        while (bin_.has(path) || added_.count(path)) {
            ++index;
            path = "xl/worksheets/sheet" + std::to_string(index) + ".xml";
        }
        added_[path] = xml;
        added_order_.push_back(path);
        names_.push_back(name);
        path_by_name_[name] = path;
        return path;
    }

    void remove_sheet(const std::string& name) { removed_.insert(name); }

    bool save() {
        std::vector<std::string> final_names;
        std::set<std::string> dropped_paths;
        for (const auto& name : names_) {
            if (removed_.count(name)) {
                dropped_paths.insert(sheet_path(name));
                continue;
            }
            final_names.push_back(name);
        }
        std::vector<RawEntry> entries;
        std::set<std::string> written;
        for (const auto& entry : bin_.entries) {
            if (is_structure(entry.name) || dropped_paths.count(entry.name)) continue;
            const auto it = overrides_.find(entry.name);
            entries.push_back(it != overrides_.end() ? make_stored(entry.name, it->second) : entry);
            written.insert(entry.name);
        }
        for (const auto& path : added_order_) {
            if (dropped_paths.count(path) || written.count(path)) continue;
            entries.push_back(make_stored(path, added_[path]));
            written.insert(path);
        }

        std::string rels_xml = std::string("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?><Relationships xmlns=\"") + kRelsNs + "\">";
        for (const auto& rel : rels_) {
            if (rel.type.find("/worksheet") != std::string::npos) continue;
            rels_xml += "<Relationship Id=\"" + xml_escape(rel.id) + "\" Type=\"" + xml_escape(rel.type) +
                        "\" Target=\"" + xml_escape(rel.target) + "\"/>";
        }
        std::string workbook_xml = std::string("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?><workbook xmlns=\"") + kMainNs + "\" xmlns:r=\"" + kRelNs + "\"><sheets>";
        for (std::size_t i = 0; i < final_names.size(); ++i) {
            const std::string rid = "ttSheet" + std::to_string(i + 1);
            rels_xml += std::string("<Relationship Id=\"") + rid + "\" Type=\"" + kWorksheetType +
                        "\" Target=\"/" + sheet_path(final_names[i]) + "\"/>";
            workbook_xml += "<sheet name=\"" + xml_escape(final_names[i]) + "\" sheetId=\"" +
                            std::to_string(i + 1) + "\" r:id=\"" + rid + "\"/>";
        }
        rels_xml += "</Relationships>";
        workbook_xml += "</sheets></workbook>";

        std::string types_xml = std::string("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?><Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/>");
        std::set<std::string> extensions{"rels", "xml"};
        for (const auto& item : content_types_.defaults) {
            if (item.first.empty() || extensions.count(item.first)) continue;
            types_xml += "<Default Extension=\"" + xml_escape(item.first) + "\" ContentType=\"" +
                         xml_escape(item.second) + "\"/>";
            extensions.insert(item.first);
        }
        types_xml += std::string("<Override PartName=\"/xl/workbook.xml\" ContentType=\"") +
                     kWorkbookCt + "\"/>";
        for (const auto& name : final_names) {
            types_xml += "<Override PartName=\"/" + sheet_path(name) + "\" ContentType=\"" +
                         kWorksheetCt + "\"/>";
        }
        for (const auto& item : content_types_.overrides) {
            if (item.first == "/xl/workbook.xml" || item.first.empty()) continue;
            if (item.second.find("worksheet") != std::string::npos) continue;
            types_xml += "<Override PartName=\"" + xml_escape(item.first) + "\" ContentType=\"" +
                         xml_escape(item.second) + "\"/>";
        }
        types_xml += "</Types>";

        entries.push_back(make_stored("[Content_Types].xml", types_xml));
        entries.push_back(make_stored("xl/workbook.xml", workbook_xml));
        entries.push_back(make_stored("xl/_rels/workbook.xml.rels", rels_xml));
        if (!bin_.has("_rels/.rels")) {
            entries.push_back(make_stored(
                "_rels/.rels",
                std::string("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?><Relationships xmlns=\"") +
                    kRelsNs + "\"><Relationship Id=\"rId1\" Type=\"" + kRelNs +
                    "/officeDocument\" Target=\"xl/workbook.xml\"/></Relationships>"));
        }
        fs::write_bytes(path_, build_zip(entries));
        return true;
    }

private:
    static bool is_structure(const std::string& name) {
        return name == "[Content_Types].xml" || name == "xl/workbook.xml" ||
               name == "xl/_rels/workbook.xml.rels";
    }

    std::string relationship_target(const std::string& id) const {
        if (id.empty()) return std::string();
        for (const auto& rel : rels_) {
            if (rel.id == id) return rel.target;
        }
        return std::string();
    }

    std::string path_;
    BinBook bin_;
    std::vector<Relationship> rels_;
    ContentTypes content_types_;
    std::vector<std::string> names_;
    std::map<std::string, std::string> path_by_name_;
    std::map<std::string, std::string> overrides_;
    std::map<std::string, std::string> added_;
    std::vector<std::string> added_order_;
    std::set<std::string> removed_;
};

// 损坏的工作簿先改名备份，再按新文件重建（与 Python 行为一致）
void open_workbook(XlsxBook& book, const std::string& path) {
    if (!fs::exists(path)) return;
    if (book.open()) return;
    const std::string backup = fs::join(
        fs::parent(path),
        fs::stem(path) + "_损坏_" + fmt_dt(dt_now(), "%Y%m%d%H%M%S") + fs::extension(path));
    try {
        fs::write_bytes(backup, fs::read_bytes(path));
        fs::remove(path);
        archive_log(fs::filename(path) + " 读取失败，已备份为 " + fs::filename(backup));
    } catch (const std::exception&) {
        // 备份失败就继续用新文件覆盖
    }
}

// ===================== 明细表 / 汇总表 =====================
struct PersonItem {
    std::string cls, sid, name, group;
    double value = 0.0;
    long long count = 0;
};

struct GroupItem {
    std::string cls, name;
    long long count = 0;
    double value = 0.0;
    double own = 0.0;
    bool has_own = false;
};

double text_number(const std::string& text) {
    if (text.empty()) return 0.0;
    char* end = nullptr;
    const double number = std::strtod(text.c_str(), &end);
    if (end == text.c_str() || (end && *end != '\0') || !std::isfinite(number)) return 0.0;
    return number;
}

std::vector<Row> grid_to_rows(const SheetGrid& grid) {
    std::vector<Row> rows;
    if (grid.max_col == 0) return rows;
    std::size_t row_no = 1;
    for (const auto& item : grid.rows) {
        while (row_no < item.first) {
            rows.push_back(Row(grid.max_col, text_cell(std::string())));
            ++row_no;
        }
        Row row(grid.max_col, text_cell(std::string()));
        for (const auto& cell : item.second) {
            if (cell.first >= 1 && cell.first <= grid.max_col) row[cell.first - 1] = text_cell(cell.second);
        }
        rows.push_back(row);
        ++row_no;
    }
    return rows;
}

std::vector<Row> build_detail_rows(const std::string& title, const std::string& period_text,
                                   const std::vector<PersonItem>& persons,
                                   const std::vector<GroupItem>& groups,
                                   const std::string& value_label) {
    std::vector<Row> rows;
    rows.push_back(Row{text_cell(title)});
    rows.push_back(Row{text_cell("周期：" + period_text)});
    rows.push_back(Row{text_cell("个人统计")});
    rows.push_back(Row{text_cell("班级"), text_cell("学号"), text_cell("姓名"), text_cell("小组"),
                       text_cell(value_label), text_cell("记录数")});
    for (const auto& item : persons) {
        rows.push_back(Row{text_cell(item.cls), text_cell(item.sid), text_cell(item.name),
                           text_cell(item.group), num_cell(item.value),
                           num_cell(static_cast<double>(item.count))});
    }
    if (persons.empty()) rows.push_back(Row{text_cell("（本期无个人记录）")});

    rows.push_back(Row{});
    rows.push_back(Row{text_cell("小组统计")});
    bool has_own = false;
    for (const auto& item : groups) has_own = has_own || item.has_own;
    Row header{text_cell("班级"), text_cell("小组"), text_cell("人数"), text_cell(value_label),
               text_cell("人均")};
    if (has_own) header.push_back(text_cell("其中小组专项"));
    rows.push_back(header);
    for (const auto& item : groups) {
        const double avg =
            item.count ? round2(item.value / static_cast<double>(item.count)) : 0.0;
        Row row{text_cell(item.cls), text_cell(item.name), num_cell(static_cast<double>(item.count)),
                num_cell(item.value), num_cell(avg)};
        if (has_own) row.push_back(num_cell(item.own));
        rows.push_back(row);
    }
    if (groups.empty()) rows.push_back(Row{text_cell("（本期无小组记录）")});
    return rows;
}

// 汇总表：累计值来自已有 total 表的「累计」列，本期按「类型+班级+编号」累加
void append_total_rows(XlsxBook& book, const std::string& period_text,
                       const std::vector<PersonItem>& persons,
                       const std::vector<GroupItem>& groups) {
    const std::string path = book.sheet_path("total");
    std::map<std::string, double> cumulative;
    SheetGrid grid;
    std::string original;
    if (!path.empty()) {
        original = book.read_text(path);
        grid = book.read_grid(path);
        for (const auto& item : grid.rows) {
            if (item.first < 2) continue;
            const std::string typ = grid.at(item.first, 3);
            const std::string cls = grid.at(item.first, 4);
            const std::string key = grid.at(item.first, 5);
            if (typ.empty() || cls.empty() || key.empty()) continue;
            cumulative[typ + "\x1f" + cls + "\x1f" + key] = text_number(grid.at(item.first, 9));
        }
    }

    std::vector<Row> added;
    const std::string now_text = fmt_time(dt_now());
    auto append_row = [&](const std::string& typ, const std::string& cls, const std::string& key,
                          const std::string& name, const std::string& group, double value) {
        const std::string composite = typ + "\x1f" + cls + "\x1f" + key;
        const double prev = cumulative.count(composite) ? cumulative[composite] : 0.0;
        const double total = prev + value;
        cumulative[composite] = total;
        added.push_back(Row{text_cell(now_text), text_cell(period_text), text_cell(typ), text_cell(cls),
                            text_cell(key), text_cell(name), text_cell(group), num_cell(value),
                            num_cell(total)});
    };
    for (const auto& item : persons) {
        if (item.value == 0) continue;
        append_row("个人", item.cls, item.sid, item.name, item.group, item.value);
    }
    for (const auto& item : groups) {
        if (item.value != 0) append_row("小组", item.cls, item.name, item.name, item.name, item.value);
        if (item.own != 0) {
            append_row("小组专项", item.cls, item.name, item.name, item.name, item.own);
        }
    }

    if (path.empty()) {
        std::vector<Row> rows;
        rows.push_back(Row{text_cell("归档时间"), text_cell("周期"), text_cell("类型"), text_cell("班级"),
                           text_cell("编号"), text_cell("名称"), text_cell("小组"), text_cell("本期"),
                           text_cell("累计")});
        rows.insert(rows.end(), added.begin(), added.end());
        book.create_sheet("total", sheet_xml(rows));
        return;
    }
    std::string xml = original;
    const std::size_t start_row = std::max<std::size_t>(grid.max_row, 1) + 1;
    const std::size_t max_col = std::max<std::size_t>(grid.max_col, 9);
    const std::size_t end_row = start_row + added.size() - (added.empty() ? 0 : 1);
    if (patch_sheet_rows(&xml, rows_xml(added, start_row), end_row, max_col)) {
        book.override_sheet(path, xml);
        return;
    }
    // 兜底：原表结构异常时按网格重建
    std::vector<Row> rebuilt = grid_to_rows(grid);
    rebuilt.insert(rebuilt.end(), added.begin(), added.end());
    book.override_sheet(path, sheet_xml(rebuilt));
}

void remove_default_sheet(XlsxBook& book) {
    const std::vector<std::string> names = book.sheet_names();
    if (names.size() <= 1) return;
    for (const auto& name : names) {
        if (name == "Sheet") {
            book.remove_sheet(name);
            break;
        }
    }
}

// ===================== 归档数据采集 =====================
std::string json_text(const Json& value) {
    return value.is_string() ? value.as_string() : value.as_string(std::string());
}

// 对应 Python int(...)：非法值按 0
long long as_int_strict(const Json& value) {
    if (value.is_number()) return static_cast<long long>(value.as_double(0.0));
    if (value.is_string()) {
        const std::string& text = value.as_string();
        if (text.empty()) return 0;
        char* end = nullptr;
        const long long number = std::strtoll(text.c_str(), &end, 10);
        if (end == text.c_str() || (end && *end != '\0')) return 0;
        return number;
    }
    if (value.is_bool()) return value.as_bool() ? 1 : 0;
    return 0;
}

void collect_points(const Json& students, const Json& groups, std::vector<PersonItem>* persons,
                    std::vector<GroupItem>* group_rows) {
    std::vector<std::string> class_order;
    auto push_class = [&](const std::string& cls) {
        if (std::find(class_order.begin(), class_order.end(), cls) == class_order.end()) {
            class_order.push_back(cls);
        }
    };
    for (const auto& item : groups.items()) push_class(item.first);
    for (const auto& item : students.items()) push_class(item.first);

    for (const auto& cls : class_order) {
        const Json* stu_ptr = students.find(cls);
        const Json stu = (stu_ptr && stu_ptr->is_object()) ? *stu_ptr : Json::object();
        const Json* group_ptr = groups.find(cls);
        const Json class_groups =
            (group_ptr && group_ptr->is_object()) ? *group_ptr : Json::object();
        const std::map<std::string, std::string> gmap = student_group_map(class_groups, stu);

        for (const auto& item : stu.items()) {
            if (!item.second.is_object()) continue;
            const Json& info = item.second;
            const Json& records = info["records"];
            long long count = 0;
            for (std::size_t i = 0; i < records.size(); ++i) {
                if (records[i].is_object()) ++count;
            }
            const double total = student_total(info);
            if (count == 0 && total == 0) continue;
            PersonItem person;
            person.cls = cls;
            person.sid = item.first;
            person.name = json_text(info["name"]);
            const auto found = gmap.find(item.first);
            person.group = found == gmap.end() ? "未分组" : found->second;
            person.value = total;
            person.count = count;
            persons->push_back(person);
        }

        std::vector<GroupItem> rows;
        for (const auto& gitem : class_groups.items()) {
            if (!gitem.second.is_object()) continue;
            const Json& group = gitem.second;
            long long members = 0;
            const Json& list = group["members"];
            for (std::size_t i = 0; i < list.size(); ++i) {
                if (list[i].is_string() && stu.contains(list[i].as_string())) ++members;
            }
            GroupItem item;
            item.cls = cls;
            item.name = gitem.first;
            item.count = members;
            item.value = group_total(group, stu);
            item.own = group_own_total(group);
            item.has_own = true;
            rows.push_back(item);
        }
        std::stable_sort(rows.begin(), rows.end(),
                         [](const GroupItem& a, const GroupItem& b) { return a.value > b.value; });
        for (const auto& item : rows) {
            if (item.value != 0 || item.own != 0) group_rows->push_back(item);
        }
    }
}

void collect_hygiene(const Json& students, const Json& data, std::vector<PersonItem>* persons,
                     std::vector<GroupItem>* group_rows) {
    const Json groups = load_groups_data();
    for (const auto& block_item : data.items()) {
        const std::string& cls = block_item.first;
        if (!block_item.second.is_object()) continue;
        const Json& block = block_item.second;
        const Json* stu_ptr = students.find(cls);
        const Json stu = (stu_ptr && stu_ptr->is_object()) ? *stu_ptr : Json::object();
        const Json* group_ptr = groups.find(cls);
        const Json class_groups =
            (group_ptr && group_ptr->is_object()) ? *group_ptr : Json::object();
        const std::map<std::string, std::string> gmap = student_group_map(class_groups, stu);

        std::vector<std::string> order;
        std::map<std::string, double> totals;
        std::map<std::string, long long> counts;
        std::map<std::string, double> group_totals;
        std::map<std::string, long long> group_counts;
        const Json& records = block["records"];
        for (std::size_t i = 0; i < records.size(); ++i) {
            const Json& rec = records[i];
            if (!rec.is_object()) continue;
            const double score = std::fabs(static_cast<double>(as_int_strict(rec["score"])));
            const std::string gname = json_text(rec["group"]).empty() ? "未分组" : json_text(rec["group"]);
            group_totals[gname] += score;
            group_counts[gname] += 1;
            const std::string sid = json_text(rec["sid"]);
            if (sid.empty()) continue;
            if (!totals.count(sid)) order.push_back(sid);
            totals[sid] += score;
            counts[sid] += 1;
        }

        for (const auto& sid : order) {
            if (totals[sid] == 0) continue;
            PersonItem person;
            person.cls = cls;
            person.sid = sid;
            const Json* info = stu.find(sid);
            person.name = (info && info->is_object()) ? json_text((*info)["name"]) : std::string();
            const auto found = gmap.find(sid);
            person.group = found == gmap.end() ? "未分组" : found->second;
            person.value = totals[sid];
            person.count = counts[sid];
            persons->push_back(person);
        }

        std::vector<std::pair<std::string, double>> ranking(group_totals.begin(), group_totals.end());
        std::stable_sort(ranking.begin(), ranking.end(),
                         [](const std::pair<std::string, double>& a,
                            const std::pair<std::string, double>& b) {
                             if (a.second != b.second) return a.second > b.second;
                             return a.first < b.first;
                         });
        for (const auto& entry : ranking) {
            if (entry.second == 0) continue;
            GroupItem item;
            item.cls = cls;
            item.name = entry.first;
            item.count = group_counts[entry.first];
            item.value = entry.second;
            group_rows->push_back(item);
        }
    }
}

// ===================== 归档入口 =====================
bool save_book(XlsxBook& book, const std::string& filename) {
    try {
        return book.save();
    } catch (const std::exception& exc) {
        archive_log("保存 " + filename + " 失败：" + exc.what());
        return false;
    }
}

bool archive_points(const Json& students, const Json& groups, const Dt& period) {
    const std::string path = data_path("积分记录.xlsx");
    XlsxBook book(path);
    open_workbook(book, path);
    const std::string label = fmt_day(period);
    const std::string period_text = label + "（" + iso_week(period) + "）";
    const std::vector<std::string> existing = book.sheet_names();
    const std::set<std::string> names(existing.begin(), existing.end());
    const std::string sheet = unique_sheet_name(names, "积分" + fmt_dt(period, "%Y%m%d"));

    std::vector<PersonItem> persons;
    std::vector<GroupItem> group_rows;
    collect_points(students, groups, &persons, &group_rows);
    book.create_sheet(sheet, sheet_xml(build_detail_rows("积分归档 · " + period_text, period_text,
                                                         persons, group_rows, "本期得分")));
    remove_default_sheet(book);
    append_total_rows(book, period_text, persons, group_rows);
    return save_book(book, fs::filename(path));
}

bool archive_hygiene(const Json& students, const Json& data, const Dt& period) {
    const std::string path = data_path("卫生记录.xlsx");
    XlsxBook book(path);
    open_workbook(book, path);
    const std::string label = fmt_day(period);
    const std::vector<std::string> existing = book.sheet_names();
    const std::set<std::string> names(existing.begin(), existing.end());
    const std::string sheet = unique_sheet_name(names, "卫生" + fmt_dt(period, "%Y%m%d"));

    std::vector<PersonItem> persons;
    std::vector<GroupItem> group_rows;
    collect_hygiene(students, data, &persons, &group_rows);
    book.create_sheet(sheet, sheet_xml(build_detail_rows("卫生归档 · " + label, label, persons,
                                                         group_rows, "本期扣分")));
    remove_default_sheet(book);
    append_total_rows(book, label, persons, group_rows);
    return save_book(book, fs::filename(path));
}

// ===================== 定时重置 =====================
Dt last_noon(const Dt& now) {
    Dt noon = now;
    noon.hh = 12;
    noon.mi = 0;
    noon.ss = 0;
    return dt_key(now) >= dt_key(noon) ? noon : dt_add_days(noon, -1);
}

Dt last_monday_noon(const Dt& now) {
    Dt noon = now;
    noon.hh = 12;
    noon.mi = 0;
    noon.ss = 0;
    noon = dt_add_days(noon, -weekday_of(now));
    if (dt_key(now) < dt_key(noon)) noon = dt_add_days(noon, -7);
    return noon;
}

bool hygiene_has_records(const Json& data) {
    for (const auto& block : data.items()) {
        if (!block.second.is_object()) continue;
        if (block.second["records"].size() > 0) return true;
    }
    return false;
}

long long point_record_count(const Json& students) {
    long long count = 0;
    for (const auto& cls : students.items()) {
        if (!cls.second.is_object()) continue;
        for (const auto& info : cls.second.items()) {
            if (!info.second.is_object()) continue;
            const Json& records = info.second["records"];
            for (std::size_t i = 0; i < records.size(); ++i) {
                if (records[i].is_object()) ++count;
            }
        }
    }
    return count;
}

// 数据读写优先走 store.score 模块的动作，未提供时回退到直接读写数据文件
Json score_object(const std::string& action, const std::string& filename) {
    const std::string full = "store.score." + action;
    if (has_action(full)) {
        try {
            const Json value = dispatch(full, Json::object());
            if (value.is_object()) return value;
        } catch (const ApiError&) {
            // 对方实现不可用，退回文件读取
        }
    }
    Json value = read_json_file(data_path(filename), Json::object());
    return value.is_object() ? value : Json::object();
}

void score_save(const std::string& action, const std::string& filename, const Json& data) {
    const std::string full = "store.score." + action;
    if (has_action(full)) {
        try {
            dispatch(full, Json::object().set("data", data));
            return;
        } catch (const ApiError&) {
            // 退回文件写入
        }
    }
    write_json_file(data_path(filename), data);
}

bool reset_hygiene(const Dt& period) {
    Json data = score_object("load_hygiene", "hygiene_data.txt");
    const Json students = score_object("load_students", "student_data.txt");
    if (hygiene_has_records(data)) {
        if (!archive_hygiene(students, data, period)) return false;
    }
    for (auto& block : data.items()) {
        if (block.second.is_object()) block.second.set("records", Json::array());
    }
    score_save("save_hygiene", "hygiene_data.txt", data);
    archive_log("卫生已重置（周期 " + fmt_dt(period, "%Y-%m-%d %H:%M") + "）");
    return true;
}

bool reset_points(const Dt& period) {
    Json students = score_object("load_students", "student_data.txt");
    Json groups = score_object("load_groups", "group_data.txt");
    bool has_records = point_record_count(students) > 0;
    if (!has_records) {
        for (const auto& block : groups.items()) {
            if (!block.second.is_object()) continue;
            for (const auto& group : block.second.items()) {
                if (!group.second.is_object()) continue;
                if (group.second["record"].size() > 0 || group.second["group_records"].size() > 0) {
                    has_records = true;
                    break;
                }
            }
            if (has_records) break;
        }
    }
    if (has_records && !archive_points(students, groups, period)) return false;
    for (auto& block : students.items()) {
        if (!block.second.is_object()) continue;
        for (auto& info : block.second.items()) {
            if (!info.second.is_object()) continue;
            info.second.set("records", Json::array());
            info.second.set("total_score", Json(0));
        }
    }
    for (auto& block : groups.items()) {
        if (!block.second.is_object()) continue;
        for (auto& group : block.second.items()) {
            if (!group.second.is_object()) continue;
            group.second.set("record", Json::array());
            group.second.set("group_records", Json::array());
            group.second.set("total_score", Json(0));
        }
    }
    score_save("save_students", "student_data.txt", students);
    score_save("save_groups", "group_data.txt", groups);
    archive_log("积分已重置（周期 " + fmt_dt(period, "%Y-%m-%d %H:%M") + "）");
    return true;
}

#ifdef _WIN32
std::wstring utf8_to_wide(const std::string& text) {
    if (text.empty()) return std::wstring();
    const int size = ::MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                           nullptr, 0);
    std::wstring wide(static_cast<std::size_t>(size), L'\0');
    ::MultiByteToWideChar(CP_UTF8, 0, text.data(), static_cast<int>(text.size()), wide.data(), size);
    return wide;
}
#endif

// O_EXCL 语义的独占创建，保证跨进程互斥
bool create_exclusive(const std::string& path, const std::string& content) {
    fs::ensure_dir(fs::parent(path));
#ifdef _WIN32
    const std::wstring wide = utf8_to_wide(path);
    HANDLE handle = ::CreateFileW(wide.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                  FILE_ATTRIBUTE_NORMAL, nullptr);
    if (handle == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    ::WriteFile(handle, content.data(), static_cast<DWORD>(content.size()), &written, nullptr);
    ::CloseHandle(handle);
    return true;
#else
    const int fd = ::open(path.c_str(), O_CREAT | O_EXCL | O_WRONLY, 0644);
    if (fd < 0) return false;
    const ssize_t ignored = ::write(fd, content.data(), content.size());
    (void)ignored;
    ::close(fd);
    return true;
#endif
}

bool acquire_lock() {
    const std::string path = data_path(".archive.lock");
    const std::string content = [] {
#ifdef _WIN32
        return std::to_string(static_cast<long long>(::GetCurrentProcessId()));
#else
        return std::to_string(static_cast<long long>(::getpid()));
#endif
    }();
    if (create_exclusive(path, content)) return true;
    // 锁文件超过 180 秒视为上次异常退出留下的残留
    const long long mtime = fs::mtime_ms(path);
    if (mtime > 0 && now_epoch_sec() - mtime / 1000 > 180) {
        fs::remove(path);
        return create_exclusive(path, content);
    }
    return false;
}

void release_lock() { fs::remove(data_path(".archive.lock")); }

struct LockGuard {
    ~LockGuard() { release_lock(); }
};

std::vector<std::string> run_scheduled_resets(const Dt& now) {
    const std::string state_path = data_path("archive_state.json");
    Json state = read_json_file(state_path, Json::object());
    if (!state.is_object() || state["hygiene_last_reset"].as_string().empty()) {
        // 首次运行只记录基线，避免刚装好就把已有数据清掉
        Json fresh = Json::object();
        fresh.set("points_last_reset", fmt_time(now));
        fresh.set("hygiene_last_reset", fmt_time(now));
        write_json_file(state_path, fresh);
        return {};
    }
    if (!acquire_lock()) return {};
    LockGuard guard;

    std::vector<std::string> messages;
    state = read_json_file(state_path, Json::object());
    if (!state.is_object()) state = Json::object();

    Dt last_hygiene;
    const Dt due_hygiene = last_noon(now);
    if (parse_dt_json(state["hygiene_last_reset"], &last_hygiene) &&
        dt_key(due_hygiene) > dt_key(last_hygiene) && reset_hygiene(due_hygiene)) {
        state.set("hygiene_last_reset", fmt_time(due_hygiene));
        write_json_file(state_path, state);
        messages.push_back("卫生已重置并归档（" + fmt_dt(due_hygiene, "%m-%d %H:%M") + "）");
    }

    Dt last_points;
    const Dt due_points = last_monday_noon(now);
    if (parse_dt_json(state["points_last_reset"], &last_points) &&
        dt_key(due_points) > dt_key(last_points) && reset_points(due_points)) {
        state.set("points_last_reset", fmt_time(due_points));
        write_json_file(state_path, state);
        messages.push_back("积分已重置并归档（" + fmt_dt(due_points, "%m-%d %H:%M") + "）");
    }
    return messages;
}

std::string next_reset_text(const Dt& now) {
    const std::string next_hygiene = fmt_dt(dt_add_days(last_noon(now), 1), "%m-%d %H:%M");
    const std::string next_points = fmt_dt(dt_add_days(last_monday_noon(now), 7), "%m-%d %H:%M");
    return "卫生每天中午 12:00 重置（下次 " + next_hygiene + "） · 积分每周一中午 12:00 重置（下次 " +
           next_points + "）";
}

// ===================== 设置项 =====================
const long long kLowScoreLimit = 60;

Json load_settings() {
    const std::string path = data_path("settings.json");
    Json data = read_json_file(path, Json());
    if (!data.is_object()) {
        Json fresh = Json::object();
        fresh.set("low_score_limit", Json(kLowScoreLimit));
        write_json_file(path, fresh);
        return fresh;
    }
    if (!data.contains("low_score_limit")) data.set("low_score_limit", Json(kLowScoreLimit));
    return data;
}

std::string trim_text(const std::string& text) {
    std::size_t begin = 0, end = text.size();
    while (begin < end && static_cast<unsigned char>(text[begin]) <= ' ') ++begin;
    while (end > begin && static_cast<unsigned char>(text[end - 1]) <= ' ') --end;
    return text.substr(begin, end - begin);
}

long long low_score_limit() {
    const Json settings = load_settings();
    const Json* value = settings.find("low_score_limit");
    if (!value) return kLowScoreLimit;
    if (value->is_number()) return static_cast<long long>(value->as_double(static_cast<double>(kLowScoreLimit)));
    if (value->is_bool()) return value->as_bool() ? 1 : 0;
    if (value->is_string()) {
        const std::string text = trim_text(value->as_string());
        if (text.empty()) return kLowScoreLimit;
        char* end = nullptr;
        const long long number = std::strtoll(text.c_str(), &end, 10);
        if (end == text.c_str() || (end && *end != '\0')) return kLowScoreLimit;
        return number;
    }
    return kLowScoreLimit;
}

Json custom_reasons() {
    const Json settings = load_settings();
    const Json& values = settings["custom_reasons"];
    Json out = Json::array();
    if (!values.is_array()) return out;
    for (std::size_t i = 0; i < values.size(); ++i) {
        out.push_back(Json(values[i].as_string(std::string())));
    }
    return out;
}

void add_custom_reason(const std::string& raw_reason) {
    const std::string reason = trim_text(raw_reason);
    if (reason.empty()) return;
    Json data = load_settings();
    Json values = data["custom_reasons"];
    if (!values.is_array()) values = Json::array();
    for (std::size_t i = 0; i < values.size(); ++i) {
        if (values[i].is_string() && values[i].as_string() == reason) return;
    }
    values.push_back(Json(reason));
    data.set("custom_reasons", values);
    write_json_file(data_path("settings.json"), data);
}

// ===================== 参数解析 =====================
// 支持 "YYYY-MM-DD HH:MM:SS" / [年,月,日] / [年,月,日,时,分,秒]，缺省取当前时间
Dt dt_from_args(const Json& args, const std::string& key) {
    const Json* value = args.find(key);
    if (value) {
        if (value->is_string()) {
            Dt parsed;
            if (parse_dt_text(value->as_string(), &parsed)) return parsed;
        }
        if (value->is_array() && value->size() >= 3) {
            Dt parsed;
            parsed.y = static_cast<int>((*value)[0].as_int(parsed.y));
            parsed.m = static_cast<int>((*value)[1].as_int(parsed.m));
            parsed.d = static_cast<int>((*value)[2].as_int(parsed.d));
            if (value->size() >= 6) {
                parsed.hh = static_cast<int>((*value)[3].as_int(0));
                parsed.mi = static_cast<int>((*value)[4].as_int(0));
                parsed.ss = static_cast<int>((*value)[5].as_int(0));
            }
            if (parsed.m >= 1 && parsed.m <= 12 && parsed.d >= 1) return parsed;
        }
    }
    return dt_now();
}

Json object_arg(const Json& args, const std::string& key, const std::string& load_action,
                const std::string& filename) {
    const Json* value = args.find(key);
    if (value && value->is_object()) return *value;
    return score_object(load_action, filename);
}

}  // namespace

void register_store_roster() {
    const std::string prefix = "store.roster.";

    register_action(prefix + "archive_points", [](const Json& args) {
        std::lock_guard<std::mutex> guard(g_lock);
        const Json students = object_arg(args, "students", "load_students", "student_data.txt");
        const Json groups = object_arg(args, "groups", "load_groups", "group_data.txt");
        return Json(archive_points(students, groups, dt_from_args(args, "period")));
    });

    register_action(prefix + "archive_hygiene", [](const Json& args) {
        std::lock_guard<std::mutex> guard(g_lock);
        const Json students = object_arg(args, "students", "load_students", "student_data.txt");
        const Json data = object_arg(args, "data", "load_hygiene", "hygiene_data.txt");
        return Json(archive_hygiene(students, data, dt_from_args(args, "period")));
    });

    register_action(prefix + "reset_hygiene", [](const Json& args) {
        std::lock_guard<std::mutex> guard(g_lock);
        return Json(reset_hygiene(dt_from_args(args, "period")));
    });

    register_action(prefix + "reset_points", [](const Json& args) {
        std::lock_guard<std::mutex> guard(g_lock);
        return Json(reset_points(dt_from_args(args, "period")));
    });

    register_action(prefix + "run_scheduled_resets", [](const Json& args) {
        std::lock_guard<std::mutex> guard(g_lock);
        Json out = Json::array();
        for (const auto& message : run_scheduled_resets(dt_from_args(args, "now"))) {
            out.push_back(Json(message));
        }
        return out;
    });

    register_action(prefix + "next_reset_text", [](const Json& args) {
        return Json(next_reset_text(dt_from_args(args, "now")));
    });

    register_action(prefix + "last_noon", [](const Json& args) {
        return Json(fmt_time(last_noon(dt_from_args(args, "now"))));
    });

    register_action(prefix + "last_monday_noon", [](const Json& args) {
        return Json(fmt_time(last_monday_noon(dt_from_args(args, "now"))));
    });

    register_action(prefix + "load_settings", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_lock);
        return load_settings();
    });

    register_action(prefix + "low_score_limit", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_lock);
        return Json(low_score_limit());
    });

    register_action(prefix + "custom_reasons", [](const Json&) {
        std::lock_guard<std::mutex> guard(g_lock);
        return custom_reasons();
    });

    register_action(prefix + "add_custom_reason", [](const Json& args) {
        std::lock_guard<std::mutex> guard(g_lock);
        add_custom_reason(arg_string(args, "reason", std::string()));
        return Json();
    });
}

}  // namespace tt
