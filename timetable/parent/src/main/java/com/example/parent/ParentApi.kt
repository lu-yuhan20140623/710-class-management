package com.example.parent

import android.content.Context
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import java.math.BigInteger
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** 家长端本地会话：登录一次后记住班级、学生与设备凭据。 */
object ParentStore {
    private const val PREFS = "parent_config"
    const val DEFAULT_BASE = "https://20261120-class-management.top"
    /** 主域不可达或 5xx 时自动切到兜底域。 */
    const val BASE_FALLBACK = "https://710-class-management.pages.dev"

    /** 当前实际生效的域名；空表示用主域。 */
    @Volatile
    private var activeBase = ""
    private var primaryRetryAt = 0L

    fun effectiveBase(): String = activeBase.ifBlank { DEFAULT_BASE }

    fun markBase(value: String) {
        activeBase = value.trimEnd('/')
        primaryRetryAt = if (activeBase == DEFAULT_BASE) 0L
        else System.currentTimeMillis() + 300_000L
    }

    /** 请求顺序：已降级时先只试兜底域，5 分钟后再回头试主域。 */
    fun bases(): List<String> {
        if (activeBase.isNotBlank() && activeBase != DEFAULT_BASE &&
            System.currentTimeMillis() >= primaryRetryAt
        ) {
            activeBase = ""
        }
        val first = activeBase.ifBlank { DEFAULT_BASE }
        if (first != DEFAULT_BASE) return listOf(first)
        return listOf(DEFAULT_BASE, BASE_FALLBACK)
    }

    private fun prefs(ctx: Context) =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun s(ctx: Context, key: String): String =
        prefs(ctx).getString(key, "") ?: ""

    fun put(ctx: Context, key: String, value: String) {
        prefs(ctx).edit().putString(key, value).apply()
    }

    fun mode(ctx: Context) = s(ctx, "mode").ifBlank { "cloud" }
    fun lanBase(ctx: Context) = s(ctx, "lan_base")
    fun classId(ctx: Context) = s(ctx, "class_id")
    fun sid(ctx: Context) = s(ctx, "sid")
    fun studentName(ctx: Context) = s(ctx, "student_name")
    fun className(ctx: Context) = s(ctx, "class_name")
    fun pcId(ctx: Context) = s(ctx, "pc_id")
    fun pcPub(ctx: Context) = s(ctx, "pc_pub")
    fun deviceId(ctx: Context) = s(ctx, "device_id")
    fun secret(ctx: Context) = s(ctx, "secret")
    fun token(ctx: Context) = s(ctx, "token")

    fun priv(ctx: Context): BigInteger {
        val raw = s(ctx, "priv")
        if (raw.length >= 32) {
            runCatching { return BigInteger(raw, 16) }
        }
        val fresh = RelayCrypto.randomPrivate()
        put(ctx, "priv", fresh.toString(16))
        return fresh
    }

    fun loggedIn(ctx: Context): Boolean =
        classId(ctx).isNotBlank() && (
                (mode(ctx) == "lan" && token(ctx).isNotBlank()) ||
                        (mode(ctx) == "cloud" && deviceId(ctx).isNotBlank() && pcId(ctx).isNotBlank())
                )

    fun clearSession(ctx: Context) {
        val edit = prefs(ctx).edit()
        listOf(
            "mode", "lan_base", "class_id", "sid", "student_name",
            "class_name", "pc_id", "pc_pub", "device_id", "secret", "token",
        ).forEach { edit.remove(it) }
        edit.apply()
    }
}

class ParentHttpError(val code: Int, message: String) : Exception(message)

/** 云端快照拉取结果：unchanged=true 表示服务端判定内容没变，没有下载密文。 */
class SnapshotResult(
    val payload: JSONObject? = null,
    val unchanged: Boolean = false,
    val updatedAt: Long = 0L,
    val etag: String = "",
)

/** 家长端网络：云端（加密快照）与教室局域网（token）两种通道。 */
object ParentApi {
    // 与电脑端完全一致的 RFC 3526 group 14
    val P: BigInteger = BigInteger(
        "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74" +
                "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14" +
                "374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406" +
                "B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A1" +
                "63BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356" +
                "208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E" +
                "462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2B" +
                "CBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FF" +
                "FFFFFFFFFFFFFF", 16)

    private fun enc(value: String) = URLEncoder.encode(value, "UTF-8")

    fun cloudBase(ctx: Context) = ParentStore.DEFAULT_BASE

    fun request(
        ctx: Context, method: String, base: String, path: String,
        body: JSONObject? = null, auth: Boolean = false,
    ): JSONObject {
        // 局域网地址只有一条；云端地址走主域→兜底域
        if (base.trimEnd('/') != cloudBase(ctx)) {
            return requestOnce(ctx, base, method, path, body, auth)
        }
        var lastError: Exception? = null
        for (target in ParentStore.bases()) {
            try {
                val json = requestOnce(ctx, target, method, path, body, auth)
                ParentStore.markBase(target)
                return json
            } catch (e: ParentHttpError) {
                if (e.code < 500) throw e
                lastError = e
            } catch (e: java.io.IOException) {
                lastError = e
            }
        }
        throw lastError ?: ParentHttpError(0, "官网后端不可达")
    }

    private fun requestOnce(
        ctx: Context, base: String, method: String, path: String,
        body: JSONObject? = null, auth: Boolean = false,
    ): JSONObject {
        val conn = URL(base.trimEnd('/') + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 6000
            conn.readTimeout = 8000
            conn.setRequestProperty("User-Agent", "ClassScheduleParent/1.0")
            if (auth) {
                conn.setRequestProperty("X-Device-Id", ParentStore.deviceId(ctx))
                conn.setRequestProperty("Authorization", "Bearer " + ParentStore.secret(ctx))
            }
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            val json = if (text.isBlank()) JSONObject() else JSONObject(text)
            if (code !in 200..299) {
                throw ParentHttpError(code, json.optString("error", "HTTP $code"))
            }
            return json
        } finally {
            conn.disconnect()
        }
    }

    /** 班级公开信息：班级名 + 学生名单（登录时选择孩子）。 */
    fun lookup(ctx: Context, classId: String): JSONObject =
        request(ctx, "GET", cloudBase(ctx), "/api/class/" + enc(classId), null, false)

    fun lanStudents(ctx: Context, classId: String, lanBase: String): JSONArray =
        request(
            ctx, "GET", lanBase,
            "/api/parent/students?class_id=" + enc(classId), null, false,
        ).optJSONArray("students") ?: JSONArray()

    /** 快照推送地址：只有云端模式才有；事件里只有版本号，内容仍靠条件拉取。 */
    fun streamUrl(ctx: Context): String? {
        if (ParentStore.mode(ctx) == "lan") return null
        val pcId = ParentStore.pcId(ctx)
        if (pcId.isBlank()) return null
        return ParentStore.effectiveBase() + "/api/pc/" + enc(pcId) + "/stream"
    }

    /** 云端登录：班级 ID + 学生 + 密钥；每个密钥只能绑一台设备。 */
    fun loginCloud(ctx: Context, classId: String, sid: String, key: String): JSONObject {
        val body = JSONObject()
            .put("classId", classId)
            .put("sid", sid)
            .put("key", key)
            .put("name", "家长 · " + Build.MODEL)
            .put("pub", RelayCrypto.publicValue(ParentStore.priv(ctx), P).toString(16))
        return request(ctx, "POST", cloudBase(ctx), "/api/parent/login", body, false)
    }

    fun loginLan(ctx: Context, classId: String, sid: String, key: String, lanBase: String): JSONObject {
        val body = JSONObject()
            .put("class_id", classId)
            .put("sid", sid)
            .put("key", key)
        return request(ctx, "POST", lanBase, "/api/parent/login", body, false)
    }

    /** 拉一次快照：云端解密，局域网直接拿过滤后的 JSON。 */
    fun snapshot(ctx: Context, since: Long = 0L, etag: String = ""): SnapshotResult {
        if (ParentStore.mode(ctx) == "lan") {
            val token = ParentStore.token(ctx)
            val base = ParentStore.lanBase(ctx)
            if (token.isBlank() || base.isBlank()) return SnapshotResult()
            return SnapshotResult(payload = request(
                ctx, "GET", base, "/api/parent/snapshot?token=" + enc(token), null, false
            ))
        }
        val pcId = ParentStore.pcId(ctx)
        if (pcId.isBlank()) return SnapshotResult()
        val query = if (since > 0L) {
            "?since=$since&etag=" + enc(etag)
        } else {
            ""
        }
        val res = request(
            ctx, "GET", cloudBase(ctx),
            "/api/pc/" + enc(pcId) + "/snapshot" + query, null, true
        )
        if (!res.optBoolean("exists")) return SnapshotResult()
        if (!res.optBoolean("changed", true)) {
            // 未变化：只更新版本号，不解密
            return SnapshotResult(
                unchanged = true,
                updatedAt = res.optLong("updatedAt", since),
                etag = res.optString("etag", etag),
            )
        }
        val pub = ParentStore.pcPub(ctx)
        if (pub.isBlank()) return SnapshotResult()
        val key = RelayCrypto.deriveKey(BigInteger(pub, 16), ParentStore.priv(ctx), P)
        return SnapshotResult(
            payload = JSONObject(RelayCrypto.decrypt(key, res.getString("cipher"))),
            updatedAt = res.optLong("updatedAt", System.currentTimeMillis()),
            etag = res.optString("etag"),
        )
    }
}
