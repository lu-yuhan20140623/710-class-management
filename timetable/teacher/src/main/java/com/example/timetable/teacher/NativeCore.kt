package com.example.timetable.teacher

import android.content.Context
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

/** 核心返回 ok=false 时抛出，code / message 原样来自 C++ 核心的错误体。 */
class NativeException(val code: String, message: String) : Exception(message)

/**
 * C++ 核心（libtimetable_core.so）的唯一入口：业务数据与网络协议都在核心里，
 * Kotlin 只负责界面、Android 平台能力与 HTTPS 传输。
 *
 * 协议：请求 {"action":"域.动作","args":{...}}，响应 {"ok":true,"data":...} 或
 * {"ok":false,"error":{"code":...,"message":...}}，全部为 UTF-8 JSON。
 */
object NativeCore {
    private const val TAG = "NativeCore"
    private const val LIBRARY = "timetable_core"

    /** 加载 C++ 核心；缺少对应 ABI 的 .so 时不让调用方崩在类初始化上，改为运行时降级。 */
    private val loaded: Boolean = runCatching { System.loadLibrary(LIBRARY) }.isSuccess

    // 这三个是核心的固定入口，导出符号前缀为 Java_<包名>_NativeCore_
    private external fun nativeInit(dataRoot: String): Int
    private external fun nativeCall(request: String): String
    private external fun nativeActions(): String

    // 静态方法：核心需要用该类的 jclass 反射回调 httpRequest
    @JvmStatic
    private external fun nativeInstallTransport()

    @Volatile
    private var ready = false

    /** 初始化核心：数据目录用应用私有 files 目录，随后安装 HTTPS 传输实现。 */
    fun init(context: Context) {
        if (ready) return
        if (!loaded) throw NativeException("library_missing", "未找到 lib$LIBRARY.so")
        synchronized(this) {
            if (ready) return
            val code = nativeInit(context.filesDir.absolutePath)
            if (code != 0) throw NativeException("init_failed", "核心初始化失败（$code）")
            nativeInstallTransport()
            ready = true
        }
    }

    fun isReady(): Boolean = ready && loaded

    /** 核心注册的全部动作名，便于自检。 */
    fun actions(): List<String> {
        val raw = nativeActions()
        val parsed = runCatching { JSONArray(raw) }.getOrNull() ?: return emptyList()
        val out = ArrayList<String>(parsed.length())
        for (i in 0 until parsed.length()) out.add(parsed.optString(i))
        return out
    }

    /** 调用核心动作；失败抛 NativeException。 */
    fun call(action: String, args: Map<String, Any?> = emptyMap()): Any? {
        if (!loaded) throw NativeException("library_missing", "未找到 lib$LIBRARY.so")
        if (!ready) throw NativeException("not_initialized", "核心尚未初始化")
        val request = JSONObject()
        request.put("action", action)
        request.put("args", toJsonValue(args))
        val raw = nativeCall(request.toString())
        return unwrap(action, raw)
    }

    /** 调用核心动作；失败返回 null（打印日志），用于非关键路径与后台轮询。 */
    fun tryCall(action: String, args: Map<String, Any?> = emptyMap()): Any? = try {
        call(action, args)
    } catch (e: Exception) {
        Log.w(TAG, "调用 $action 失败：${e.message}")
        null
    }

    private fun unwrap(action: String, raw: String): Any? {
        val root = runCatching { JSONObject(raw) }
            .getOrElse { throw NativeException("bad_response", "$action 返回的不是 JSON") }
        if (root.optBoolean("ok", false)) return fromJson(root.opt("data"))
        val error = root.optJSONObject("error")
        throw NativeException(
            error?.optString("code").orEmpty().ifBlank { "error" },
            error?.optString("message").orEmpty().ifBlank { "$action 调用失败" },
        )
    }

    // ---------------- JSON 互转（org.json ↔ Kotlin 集合，供业务层直接使用） ----------------

    private fun toJsonValue(value: Any?): Any = when (value) {
        null -> JSONObject.NULL
        is JSONObject -> value
        is JSONArray -> value
        is Map<*, *> -> JSONObject().also { obj ->
            value.forEach { (key, item) -> obj.put(key?.toString().orEmpty(), toJsonValue(item)) }
        }
        is Iterable<*> -> JSONArray().also { arr -> value.forEach { arr.put(toJsonValue(it)) } }
        is Array<*> -> JSONArray().also { arr -> value.forEach { arr.put(toJsonValue(it)) } }
        is Boolean -> value
        is Number -> value
        is String -> value
        else -> value.toString()
    }

    private fun fromJson(value: Any?): Any? = when (value) {
        null -> null
        JSONObject.NULL -> null
        is JSONObject -> linkedMapOf<String, Any?>().also { map ->
            value.keys().forEach { key -> map[key] = fromJson(value.opt(key)) }
        }
        is JSONArray -> mutableListOf<Any?>().also { list ->
            for (i in 0 until value.length()) list.add(fromJson(value.opt(i)))
        }
        else -> value
    }

    // ---------------- C++ 回调用的 HTTPS 传输 ----------------

    /**
     * 核心通过该静态方法发 HTTP(S) 请求（不要用 OkHttp 等新依赖）。
     * 成功返回 {"status":200,"body":"..."}；超时 / 非 2xx / 异常都返回 {"status":0,"error":"..."}。
     */
    @JvmStatic
    fun httpRequest(
        method: String,
        url: String,
        body: String,
        headers: Array<String>,
        timeoutMs: Int,
    ): String {
        var connection: HttpURLConnection? = null
        return try {
            val timeout = if (timeoutMs > 0) timeoutMs else 15_000
            val conn = URL(url).openConnection() as HttpURLConnection
            connection = conn
            conn.requestMethod = method.ifBlank { "GET" }
            conn.connectTimeout = timeout
            conn.readTimeout = timeout
            conn.instanceFollowRedirects = true
            var index = 0
            while (index + 1 < headers.size) {
                conn.setRequestProperty(headers[index], headers[index + 1])
                index += 2
            }
            if (body.isNotEmpty() && conn.requestMethod != "GET" && conn.requestMethod != "HEAD") {
                conn.doOutput = true
                conn.outputStream.use { it.write(body.toByteArray(StandardCharsets.UTF_8)) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code in 200..299) {
                JSONObject().put("status", code).put("body", text).toString()
            } else {
                JSONObject().put("status", 0).put("error", "HTTP $code $text".trim()).toString()
            }
        } catch (e: Exception) {
            JSONObject().put("status", 0).put("error", e.message ?: e.javaClass.simpleName).toString()
        } finally {
            runCatching { connection?.disconnect() }
        }
    }
}
