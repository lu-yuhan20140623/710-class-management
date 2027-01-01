package com.example.timetable

import java.math.BigInteger
import java.security.SecureRandom
import javax.crypto.spec.SecretKeySpec

/**
 * 与电脑端 cloud_relay.py 对应的加解密：
 * - 模幂（Diffie-Hellman）协商共享值，再 SHA-256 派生 AES-256 密钥
 * - 数据用 AES/GCM 加密，格式为 base64(nonce[12] + 密文 + tag)
 *
 * 模幂、共享值派生、AES-GCM 全在 C++ 核心（net.relay.*）里，这里只做十六进制 ↔ BigInteger
 * 与 SecretKeySpec 的类型转换，保证调用方签名不变。
 */
object RelayCrypto {
    fun randomPrivate(): BigInteger {
        val buf = ByteArray(32)
        SecureRandom().nextBytes(buf)
        return BigInteger(1, buf).or(BigInteger.ONE)
    }

    fun publicValue(priv: BigInteger, p: BigInteger): BigInteger =
        hexToBigInt(NativeCore.call("net.relay._public_value", linkedMapOf("priv" to priv.toString(16))))

    fun deriveKey(peerPublic: BigInteger, priv: BigInteger, p: BigInteger): SecretKeySpec {
        val shared = NativeCore.call(
            "net.relay._shared_secret",
            linkedMapOf("priv" to priv.toString(16), "peer" to peerPublic.toString(16)),
        )?.toString().orEmpty()
        val keyHex = NativeCore.call("net.relay._aes_key", linkedMapOf("shared" to shared))
            ?.toString().orEmpty()
        return SecretKeySpec(hexToBytes(keyHex), "AES")
    }

    fun encrypt(key: SecretKeySpec, text: String): String =
        NativeCore.call(
            "net.relay.encrypt_text",
            linkedMapOf("key" to bytesToHex(key.encoded), "text" to text),
        )?.toString().orEmpty()

    fun decrypt(key: SecretKeySpec, token: String): String =
        NativeCore.call(
            "net.relay.decrypt_text",
            linkedMapOf("key" to bytesToHex(key.encoded), "token" to token),
        )?.toString().orEmpty()

    private fun hexToBigInt(value: Any?): BigInteger {
        val text = value?.toString().orEmpty()
        return if (text.isBlank()) BigInteger.ZERO else BigInteger(text, 16)
    }

    private fun bytesToHex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    private fun hexToBytes(text: String): ByteArray {
        if (text.isEmpty() || text.length % 2 != 0) return ByteArray(0)
        return ByteArray(text.length / 2) { index ->
            text.substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }
    }
}
