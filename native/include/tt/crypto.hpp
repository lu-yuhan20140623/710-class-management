// 密码学原语：云同步与中继使用（SHA-256、AES-256-GCM、RFC3526 群上的 DH）。
// 不依赖第三方库，Windows 与 Android 共用同一实现。
#pragma once

#include <cstddef>
#include <string>

namespace tt {
namespace crypto {

// 十六进制 / 原始字节互转
std::string hex_encode(const std::string& raw);
std::string hex_decode(const std::string& text);

// 密码学安全随机字节
std::string random_bytes(std::size_t count);
std::string random_hex(std::size_t count);

// SHA-256：返回 32 字节原始摘要
std::string sha256(const std::string& data);
std::string sha256_hex(const std::string& data);

// AES-256-GCM：key 为 32 字节原始密钥，返回 base64(iv + ciphertext + tag)。
// 与 Python cryptography 的 AESGCM.encrypt（12 字节 nonce、16 字节 tag）兼容。
std::string aes256_gcm_encrypt(const std::string& key, const std::string& plaintext,
                               const std::string& aad);
std::string aes256_gcm_decrypt(const std::string& key, const std::string& token,
                               const std::string& aad);

// RFC 3526 group 14（2048 位）上的 Diffie-Hellman：参数均为大端十六进制
std::string dh_public(const std::string& priv_hex);                       // g^priv mod p
std::string dh_shared(const std::string& priv_hex, const std::string& peer_hex);  // peer^priv mod p
// 共享密钥 → AES-256 密钥（32 字节原始）：SHA-256(shared 大端字节)
std::string derive_key(const std::string& shared_hex);

}  // namespace crypto
}  // namespace tt
