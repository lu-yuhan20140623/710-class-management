// crypto.hpp 的实现：SHA-256、AES-256-GCM、RFC 3526 group 14 上的模幂。
// 全部自实现，不依赖第三方库；与 Python cryptography 的 AESGCM 默认参数一致。
#if defined(_WIN32)
#  define _CRT_RAND_S  // MinGW/UCRT 下声明 rand_s 需要它
#endif

#include "tt/crypto.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>

#include "tt/fs.hpp"

#if defined(_WIN32)
#  include <stdlib.h>
#else
#  include <cstdio>
#endif

namespace tt {
namespace crypto {
namespace {

const char kHex[] = "0123456789abcdef";

int hex_value(char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

// ===================== SHA-256 =====================
const std::uint32_t kSha256Round[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u,
    0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
    0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u, 0xe49b69c1u, 0xefbe4786u,
    0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
    0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
    0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u, 0xa2bfe8a1u, 0xa81a664bu,
    0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au,
    0x5b9cca4fu, 0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u};

inline std::uint32_t rotr(std::uint32_t value, int bits) {
    return (value >> bits) | (value << (32 - bits));
}

class Sha256 {
public:
    Sha256() = default;

    void update(const void* data, std::size_t length) {
        const auto* bytes = static_cast<const std::uint8_t*>(data);
        total_ += length;
        while (length > 0) {
            const std::size_t room = 64 - buffer_length_;
            const std::size_t take = std::min(room, length);
            std::memcpy(buffer_ + buffer_length_, bytes, take);
            buffer_length_ += take;
            bytes += take;
            length -= take;
            if (buffer_length_ == 64) {
                transform(buffer_);
                buffer_length_ = 0;
            }
        }
    }

    std::string final() {
        const std::uint64_t bits = total_ * 8;
        const std::uint8_t pad = 0x80;
        update(&pad, 1);
        const std::uint8_t zero = 0;
        while (buffer_length_ != 56) update(&zero, 1);
        std::uint8_t length_bytes[8];
        for (int i = 0; i < 8; ++i) {
            length_bytes[i] = static_cast<std::uint8_t>(bits >> (56 - 8 * i));
        }
        update(length_bytes, 8);
        std::string out(32, '\0');
        for (int i = 0; i < 8; ++i) {
            out[i * 4 + 0] = static_cast<char>(state_[i] >> 24);
            out[i * 4 + 1] = static_cast<char>(state_[i] >> 16);
            out[i * 4 + 2] = static_cast<char>(state_[i] >> 8);
            out[i * 4 + 3] = static_cast<char>(state_[i]);
        }
        return out;
    }

private:
    void transform(const std::uint8_t* block) {
        std::uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            w[i] = (static_cast<std::uint32_t>(block[i * 4]) << 24) |
                   (static_cast<std::uint32_t>(block[i * 4 + 1]) << 16) |
                   (static_cast<std::uint32_t>(block[i * 4 + 2]) << 8) |
                   static_cast<std::uint32_t>(block[i * 4 + 3]);
        }
        for (int i = 16; i < 64; ++i) {
            const std::uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
            const std::uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        std::uint32_t a = state_[0], b = state_[1], c = state_[2], d = state_[3];
        std::uint32_t e = state_[4], f = state_[5], g = state_[6], h = state_[7];
        for (int i = 0; i < 64; ++i) {
            const std::uint32_t s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
            const std::uint32_t ch = (e & f) ^ (~e & g);
            const std::uint32_t temp1 = h + s1 + ch + kSha256Round[i] + w[i];
            const std::uint32_t s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
            const std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            const std::uint32_t temp2 = s0 + maj;
            h = g;
            g = f;
            f = e;
            e = d + temp1;
            d = c;
            c = b;
            b = a;
            a = temp1 + temp2;
        }
        state_[0] += a;
        state_[1] += b;
        state_[2] += c;
        state_[3] += d;
        state_[4] += e;
        state_[5] += f;
        state_[6] += g;
        state_[7] += h;
    }

    std::uint32_t state_[8] = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
                               0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
    std::uint8_t buffer_[64] = {};
    std::size_t buffer_length_ = 0;
    std::uint64_t total_ = 0;
};

std::string sha256_raw(const std::string& data) {
    Sha256 engine;
    engine.update(data.data(), data.size());
    return engine.final();
}

// ===================== AES-256 =====================
std::uint8_t gmul(std::uint8_t a, std::uint8_t b) {
    std::uint8_t product = 0;
    for (int i = 0; i < 8; ++i) {
        if (b & 1) product ^= a;
        const bool high = (a & 0x80) != 0;
        a = static_cast<std::uint8_t>(a << 1);
        if (high) a ^= 0x1B;
        b = static_cast<std::uint8_t>(b >> 1);
    }
    return product;
}

// S 盒运行时算出来，避免手抄 256 字节表出错：先求 GF(2^8) 乘法逆元，再做仿射变换
const std::array<std::uint8_t, 256>& sbox() {
    static const std::array<std::uint8_t, 256> table = [] {
        std::array<std::uint8_t, 256> out{};
        for (int value = 0; value < 256; ++value) {
            std::uint8_t inverse = 0;
            if (value != 0) {
                for (int candidate = 1; candidate < 256; ++candidate) {
                    if (gmul(static_cast<std::uint8_t>(value),
                             static_cast<std::uint8_t>(candidate)) == 1) {
                        inverse = static_cast<std::uint8_t>(candidate);
                        break;
                    }
                }
            }
            auto rotl = [&inverse](int bits) {
                return static_cast<std::uint8_t>((inverse << bits) | (inverse >> (8 - bits)));
            };
            out[static_cast<std::size_t>(value)] = static_cast<std::uint8_t>(
                inverse ^ rotl(1) ^ rotl(2) ^ rotl(3) ^ rotl(4) ^ 0x63);
        }
        return out;
    }();
    return table;
}

std::uint8_t xtime(std::uint8_t value) {
    return static_cast<std::uint8_t>((value << 1) ^ ((value & 0x80) ? 0x1B : 0x00));
}

class Aes256 {
public:
    explicit Aes256(const std::string& key) {
        if (key.size() != 32) throw std::invalid_argument("AES-256 密钥必须为 32 字节");
        expand(key);
    }

    void encrypt_block(const std::uint8_t in[16], std::uint8_t out[16]) const {
        std::uint8_t state[16];
        for (std::size_t i = 0; i < 16; ++i) state[i] = in[i] ^ round_key_[0][i];
        for (int round = 1; round < 14; ++round) {
            sub_bytes(state);
            shift_rows(state);
            mix_columns(state);
            for (std::size_t i = 0; i < 16; ++i) state[i] ^= round_key_[round][i];
        }
        sub_bytes(state);
        shift_rows(state);
        for (std::size_t i = 0; i < 16; ++i) out[i] = state[i] ^ round_key_[14][i];
    }

private:
    static void sub_bytes(std::uint8_t* state) {
        const auto& table = sbox();
        for (std::size_t i = 0; i < 16; ++i) state[i] = table[state[i]];
    }

    // 列主序：state[row + 4 * col]
    static void shift_rows(std::uint8_t* state) {
        std::uint8_t copy[16];
        std::memcpy(copy, state, 16);
        for (std::size_t row = 1; row < 4; ++row) {
            for (std::size_t col = 0; col < 4; ++col) {
                state[row + 4 * col] = copy[row + 4 * ((col + row) % 4)];
            }
        }
    }

    static void mix_columns(std::uint8_t* state) {
        for (std::size_t col = 0; col < 4; ++col) {
            std::uint8_t* c = state + 4 * col;
            const std::uint8_t a0 = c[0], a1 = c[1], a2 = c[2], a3 = c[3];
            const std::uint8_t all = static_cast<std::uint8_t>(a0 ^ a1 ^ a2 ^ a3);
            c[0] = static_cast<std::uint8_t>(a0 ^ all ^ xtime(static_cast<std::uint8_t>(a0 ^ a1)));
            c[1] = static_cast<std::uint8_t>(a1 ^ all ^ xtime(static_cast<std::uint8_t>(a1 ^ a2)));
            c[2] = static_cast<std::uint8_t>(a2 ^ all ^ xtime(static_cast<std::uint8_t>(a2 ^ a3)));
            c[3] = static_cast<std::uint8_t>(a3 ^ all ^ xtime(static_cast<std::uint8_t>(a3 ^ a0)));
        }
    }

    void expand(const std::string& key) {
        std::uint8_t words[60][4];
        for (int i = 0; i < 8; ++i) {
            for (int j = 0; j < 4; ++j) {
                words[i][j] = static_cast<std::uint8_t>(key[static_cast<std::size_t>(i * 4 + j)]);
            }
        }
        std::uint8_t rcon = 0x01;
        const auto& table = sbox();
        for (int i = 8; i < 60; ++i) {
            std::uint8_t temp[4] = {words[i - 1][0], words[i - 1][1], words[i - 1][2],
                                    words[i - 1][3]};
            if (i % 8 == 0) {
                const std::uint8_t first = temp[0];
                temp[0] = static_cast<std::uint8_t>(table[temp[1]] ^ rcon);
                temp[1] = table[temp[2]];
                temp[2] = table[temp[3]];
                temp[3] = table[first];
                rcon = xtime(rcon);
            } else if (i % 8 == 4) {
                for (int j = 0; j < 4; ++j) temp[j] = table[temp[j]];
            }
            for (int j = 0; j < 4; ++j) {
                words[i][j] = static_cast<std::uint8_t>(words[i - 8][j] ^ temp[j]);
            }
        }
        for (int round = 0; round < 15; ++round) {
            for (int col = 0; col < 4; ++col) {
                for (int row = 0; row < 4; ++row) {
                    round_key_[round][row + 4 * col] = words[round * 4 + col][row];
                }
            }
        }
    }

    std::uint8_t round_key_[15][16] = {};
};

// ===================== GHASH / GCM =====================
void xor_block(std::uint8_t* target, const std::uint8_t* other) {
    for (std::size_t i = 0; i < 16; ++i) target[i] ^= other[i];
}

// Y = (Y xor X) * H，按 GCM 规定的位反射 GF(2^128) 乘法逐位实现
void ghash_block(std::uint8_t* y, const std::uint8_t* h, const std::uint8_t* block) {
    std::uint8_t x[16];
    for (std::size_t i = 0; i < 16; ++i) x[i] = static_cast<std::uint8_t>(y[i] ^ block[i]);
    std::uint8_t v[16];
    std::memcpy(v, h, 16);
    std::uint8_t z[16] = {};
    for (int bit = 0; bit < 128; ++bit) {
        if (x[bit >> 3] & (0x80 >> (bit & 7))) xor_block(z, v);
        const bool low = (v[15] & 1) != 0;
        for (int i = 15; i > 0; --i) v[i] = static_cast<std::uint8_t>((v[i] >> 1) | (v[i - 1] << 7));
        v[0] = static_cast<std::uint8_t>(v[0] >> 1);
        if (low) v[0] ^= 0xE1;
    }
    std::memcpy(y, z, 16);
}

void ghash_update(std::uint8_t* y, const std::uint8_t* h, const std::string& data) {
    std::size_t offset = 0;
    while (offset + 16 <= data.size()) {
        ghash_block(y, h, reinterpret_cast<const std::uint8_t*>(data.data()) + offset);
        offset += 16;
    }
    if (offset < data.size()) {
        std::uint8_t tail[16] = {};
        std::memcpy(tail, data.data() + offset, data.size() - offset);
        ghash_block(y, h, tail);
    }
}

void increment_counter(std::uint8_t* counter) {
    for (int i = 15; i >= 12; --i) {
        if (++counter[i] != 0) break;
    }
}

std::string gcm_crypt(const Aes256& aes, const std::string& nonce, const std::string& input) {
    std::uint8_t counter[16] = {};
    std::memcpy(counter, nonce.data(), 12);
    counter[15] = 1;
    std::string out(input.size(), '\0');
    std::uint8_t stream[16];
    for (std::size_t offset = 0; offset < input.size(); offset += 16) {
        increment_counter(counter);
        aes.encrypt_block(counter, stream);
        const std::size_t chunk = std::min<std::size_t>(16, input.size() - offset);
        for (std::size_t i = 0; i < chunk; ++i) {
            out[offset + i] = static_cast<char>(
                static_cast<unsigned char>(input[offset + i]) ^ stream[i]);
        }
    }
    return out;
}

}  // namespace

std::string hex_encode(const std::string& raw) {
    std::string out;
    out.reserve(raw.size() * 2);
    for (char ch : raw) {
        const unsigned int value = static_cast<unsigned char>(ch);
        out.push_back(kHex[value >> 4]);
        out.push_back(kHex[value & 0x0F]);
    }
    return out;
}

std::string hex_decode(const std::string& text) {
    std::string digits;
    digits.reserve(text.size());
    for (char ch : text) {
        if (hex_value(ch) >= 0) digits.push_back(ch);
    }
    if (digits.size() % 2 != 0) digits.insert(digits.begin(), '0');
    std::string out;
    out.reserve(digits.size() / 2);
    for (std::size_t i = 0; i + 1 < digits.size(); i += 2) {
        out.push_back(static_cast<char>((hex_value(digits[i]) << 4) | hex_value(digits[i + 1])));
    }
    return out;
}

std::string random_bytes(std::size_t count) {
    std::string out(count, '\0');
    if (count == 0) return out;
#if defined(_WIN32)
    std::size_t offset = 0;
    while (offset < count) {
        unsigned int value = 0;
        if (rand_s(&value) != 0) throw std::runtime_error("系统随机数不可用");
        const std::size_t chunk = std::min<std::size_t>(4, count - offset);
        for (std::size_t i = 0; i < chunk; ++i) {
            out[offset + i] = static_cast<char>((value >> (8 * i)) & 0xFF);
        }
        offset += chunk;
    }
#else
    std::FILE* file = std::fopen("/dev/urandom", "rb");
    if (!file) throw std::runtime_error("无法打开 /dev/urandom");
    const std::size_t read = std::fread(&out[0], 1, count, file);
    std::fclose(file);
    if (read != count) throw std::runtime_error("系统随机数读取不足");
#endif
    return out;
}

std::string random_hex(std::size_t count) { return hex_encode(random_bytes(count)); }

std::string sha256(const std::string& data) { return sha256_raw(data); }

std::string sha256_hex(const std::string& data) { return hex_encode(sha256_raw(data)); }

std::string aes256_gcm_encrypt(const std::string& key, const std::string& plaintext,
                               const std::string& aad) {
    const Aes256 aes(key);
    const std::string nonce = random_bytes(12);
    const std::string cipher = gcm_crypt(aes, nonce, plaintext);

    std::uint8_t h[16] = {};
    const std::uint8_t zero[16] = {};
    aes.encrypt_block(zero, h);

    std::uint8_t y[16] = {};
    ghash_update(y, h, aad);
    ghash_update(y, h, cipher);
    std::uint8_t lengths[16] = {};
    const std::uint64_t aad_bits = static_cast<std::uint64_t>(aad.size()) * 8;
    const std::uint64_t text_bits = static_cast<std::uint64_t>(cipher.size()) * 8;
    for (int i = 0; i < 8; ++i) {
        lengths[i] = static_cast<std::uint8_t>(aad_bits >> (56 - 8 * i));
        lengths[8 + i] = static_cast<std::uint8_t>(text_bits >> (56 - 8 * i));
    }
    ghash_block(y, h, lengths);

    std::uint8_t j0[16] = {};
    std::memcpy(j0, nonce.data(), 12);
    j0[15] = 1;
    std::uint8_t mask[16];
    aes.encrypt_block(j0, mask);
    std::string tag(16, '\0');
    for (std::size_t i = 0; i < 16; ++i) tag[i] = static_cast<char>(y[i] ^ mask[i]);

    return fs::base64_encode(nonce + cipher + tag);
}

std::string aes256_gcm_decrypt(const std::string& key, const std::string& token,
                               const std::string& aad) {
    const std::string raw = fs::base64_decode(token);
    if (raw.size() < 12 + 16) throw std::runtime_error("密文长度不合法");
    const Aes256 aes(key);
    const std::string nonce = raw.substr(0, 12);
    const std::string cipher = raw.substr(12, raw.size() - 12 - 16);
    const std::string tag = raw.substr(raw.size() - 16);

    std::uint8_t h[16] = {};
    const std::uint8_t zero[16] = {};
    aes.encrypt_block(zero, h);

    std::uint8_t y[16] = {};
    ghash_update(y, h, aad);
    ghash_update(y, h, cipher);
    std::uint8_t lengths[16] = {};
    const std::uint64_t aad_bits = static_cast<std::uint64_t>(aad.size()) * 8;
    const std::uint64_t text_bits = static_cast<std::uint64_t>(cipher.size()) * 8;
    for (int i = 0; i < 8; ++i) {
        lengths[i] = static_cast<std::uint8_t>(aad_bits >> (56 - 8 * i));
        lengths[8 + i] = static_cast<std::uint8_t>(text_bits >> (56 - 8 * i));
    }
    ghash_block(y, h, lengths);

    std::uint8_t j0[16] = {};
    std::memcpy(j0, nonce.data(), 12);
    j0[15] = 1;
    std::uint8_t mask[16];
    aes.encrypt_block(j0, mask);
    unsigned char diff = 0;
    for (std::size_t i = 0; i < 16; ++i) {
        diff |= static_cast<unsigned char>(y[i] ^ mask[i] ^ static_cast<unsigned char>(tag[i]));
    }
    if (diff != 0) throw std::runtime_error("密文校验失败（密钥或数据被篡改）");
    return gcm_crypt(aes, nonce, cipher);
}

// ===================== Diffie-Hellman（RFC 3526 group 14） =====================
namespace {

using Limb = std::uint32_t;
constexpr std::size_t kLimbs = 64;  // 2048 位 / 32
using Big = std::array<Limb, kLimbs>;

const char* kPrimeHex =
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14"
    "374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406"
    "B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A1"
    "63BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356"
    "208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E"
    "462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2B"
    "CBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FF"
    "FFFFFFFFFFFFFF";

Big from_hex(const std::string& text) {
    Big out{};
    std::size_t limb = 0;
    Limb value = 0;
    int shift = 0;
    for (std::size_t i = text.size(); i > 0; --i) {  // 从最低位十六进制字符往前填
        const int digit = hex_value(text[i - 1]);
        if (digit < 0) continue;
        value |= static_cast<Limb>(digit) << shift;
        shift += 4;
        if (shift == 32) {
            out[limb++] = value;
            value = 0;
            shift = 0;
            if (limb >= kLimbs) return out;  // 超长输入只保留低位
        }
    }
    if (limb < kLimbs) out[limb] = value;
    return out;
}

std::string to_hex(const Big& value) {
    std::size_t top = kLimbs;
    while (top > 0 && value[top - 1] == 0) --top;
    if (top == 0) return "0";
    std::string out;
    out.reserve(top * 8);
    bool started = false;
    for (std::size_t i = top; i > 0; --i) {
        const Limb limb = value[i - 1];
        for (int shift = 28; shift >= 0; shift -= 4) {
            const unsigned int digit = (limb >> shift) & 0xF;
            if (!started) {
                if (digit == 0) continue;
                started = true;
            }
            out.push_back(kHex[digit]);
        }
    }
    return out;
}

int compare(const Big& left, const Big& right) {
    for (std::size_t i = kLimbs; i > 0; --i) {
        if (left[i - 1] != right[i - 1]) return left[i - 1] < right[i - 1] ? -1 : 1;
    }
    return 0;
}

void subtract(Big& left, const Big& right) {
    std::uint64_t borrow = 0;
    for (std::size_t i = 0; i < kLimbs; ++i) {
        const std::uint64_t diff = static_cast<std::uint64_t>(left[i]) - right[i] - borrow;
        left[i] = static_cast<Limb>(diff);
        borrow = (diff >> 63) & 1;
    }
}

void reduce(Big& value, const Big& modulus) {
    while (compare(value, modulus) >= 0) subtract(value, modulus);
}

// value = 2 * value mod modulus（要求 value < modulus）
void double_mod(Big& value, const Big& modulus) {
    Limb carry = 0;
    for (std::size_t i = 0; i < kLimbs; ++i) {
        const Limb next = value[i] >> 31;
        value[i] = static_cast<Limb>((value[i] << 1) | carry);
        carry = next;
    }
    if (carry != 0 || compare(value, modulus) >= 0) subtract(value, modulus);
}

// Montgomery 乘法：out = a * b * 2^-2048 mod modulus
void mont_mul(const Big& a, const Big& b, const Big& modulus, Limb n0inv, Big& out) {
    std::array<Limb, kLimbs + 2> t{};
    for (std::size_t i = 0; i < kLimbs; ++i) {
        std::uint64_t carry = 0;
        for (std::size_t j = 0; j < kLimbs; ++j) {
            const std::uint64_t sum =
                static_cast<std::uint64_t>(t[j]) + static_cast<std::uint64_t>(a[j]) * b[i] + carry;
            t[j] = static_cast<Limb>(sum);
            carry = sum >> 32;
        }
        std::uint64_t sum = static_cast<std::uint64_t>(t[kLimbs]) + carry;
        t[kLimbs] = static_cast<Limb>(sum);
        t[kLimbs + 1] = static_cast<Limb>(sum >> 32);

        const Limb factor = static_cast<Limb>(t[0] * n0inv);
        carry = 0;
        for (std::size_t j = 0; j < kLimbs; ++j) {
            const std::uint64_t sum2 = static_cast<std::uint64_t>(t[j]) +
                                       static_cast<std::uint64_t>(factor) * modulus[j] + carry;
            t[j] = static_cast<Limb>(sum2);
            carry = sum2 >> 32;
        }
        sum = static_cast<std::uint64_t>(t[kLimbs]) + carry;
        t[kLimbs] = static_cast<Limb>(sum);
        t[kLimbs + 1] = static_cast<Limb>(t[kLimbs + 1] + (sum >> 32));

        for (std::size_t j = 0; j < kLimbs + 1; ++j) t[j] = t[j + 1];
        t[kLimbs + 1] = 0;
    }
    for (std::size_t j = 0; j < kLimbs; ++j) out[j] = t[j];
    if (t[kLimbs] != 0 || compare(out, modulus) >= 0) subtract(out, modulus);
}

Limb inverse_low(Limb m0) {
    Limb x = 1;
    for (int i = 0; i < 5; ++i) x *= 2u - m0 * x;  // 牛顿迭代：每轮有效位数翻倍
    return 0u - x;
}

struct Modulus {
    Big value;
    Big one_mont;  // 1 的 Montgomery 形式（2^2048 mod p）
    Limb n0inv;
};

const Modulus& modulus() {
    static const Modulus instance = [] {
        Modulus out;
        out.value = from_hex(kPrimeHex);
        out.n0inv = inverse_low(out.value[0]);
        out.one_mont.fill(0);
        out.one_mont[0] = 1;
        for (int i = 0; i < 2048; ++i) double_mod(out.one_mont, out.value);
        return out;
    }();
    return instance;
}

// 大端字节串作为指数，做 Montgomery 平方乘
Big modexp(const Big& base, const std::string& exponent) {
    const Modulus& mod = modulus();
    Big base_mont = base;
    reduce(base_mont, mod.value);
    for (int i = 0; i < 2048; ++i) double_mod(base_mont, mod.value);

    Big acc = mod.one_mont;
    for (char byte : exponent) {
        const unsigned int bits = static_cast<unsigned char>(byte);
        for (int bit = 7; bit >= 0; --bit) {
            mont_mul(acc, acc, mod.value, mod.n0inv, acc);
            if ((bits >> bit) & 1u) mont_mul(acc, base_mont, mod.value, mod.n0inv, acc);
        }
    }
    Big out{};
    out[0] = 1;
    Big plain{};
    mont_mul(acc, out, mod.value, mod.n0inv, plain);
    return plain;
}

std::string exponent_bytes(const std::string& priv_hex) {
    std::string raw = hex_decode(priv_hex);
    while (!raw.empty() && raw.front() == '\0') raw.erase(raw.begin());
    if (raw.empty()) throw std::invalid_argument("私钥无效");
    return raw;
}

}  // namespace

std::string dh_public(const std::string& priv_hex) {
    const std::string exponent = exponent_bytes(priv_hex);
    Big generator{};
    generator[0] = 2;
    return to_hex(modexp(generator, exponent));
}

std::string dh_shared(const std::string& priv_hex, const std::string& peer_hex) {
    const std::string exponent = exponent_bytes(priv_hex);
    const Big peer = from_hex(peer_hex);
    return to_hex(modexp(peer, exponent));
}

std::string derive_key(const std::string& shared_hex) {
    // Python 用 shared.to_bytes(256, "big")，这里左侧补零对齐
    std::string raw = hex_decode(shared_hex);
    if (raw.size() > 256) raw = raw.substr(raw.size() - 256);
    std::string padded(256 - raw.size(), '\0');
    padded += raw;
    return sha256_raw(padded);
}

}  // namespace crypto
}  // namespace tt
