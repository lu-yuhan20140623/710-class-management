package com.example.timetable.desktop

import java.io.File
import java.net.URI
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.Paths

/**
 * C++ 核心（Windows 版为 timetable_core.dll）的 Kotlin 门面。
 * 所有业务与数据能力都通过 [call] 以 "域.动作" 转发，请求/响应均为 UTF-8 JSON 信封：
 * `{"action":"store.schedule.config","args":{...}}` → `{"ok":true,"data":...}`
 */
object NativeCore {
    private const val LIB_NAME = "timetable_core"
    private const val LIB_FILE = "timetable_core.dll"

    /** 核心返回的业务错误，code 为 bad_args / not_found / conflict / internal 等稳定标识。 */
    class NativeException(val code: String, message: String) : RuntimeException(message)

    @Volatile
    private var ready = false

    /** JNI 桥实现：设置数据目录并注册全部动作，返回 0 表示成功。 */
    external fun nativeInit(dataRoot: String): Int

    /** JNI 桥实现：执行一次动作调用，返回 UTF-8 JSON 信封。 */
    external fun nativeCall(request: String): String

    /** JNI 桥实现：返回全部动作名（JSON 数组）。 */
    external fun nativeActions(): String

    /** 核心使用的数据目录，与 [DataStore] 定位到的程序数据目录一致。 */
    val dataRoot: String get() = DataStore.dataDir.toString()

    /** 调用核心动作并返回 data；失败抛 [NativeException]。 */
    fun call(action: String, args: Map<String, Any?> = emptyMap()): Any? {
        ensureReady()
        val request = Json.stringify(Json.obj("action" to action, "args" to args))
        val raw = nativeCall(request)
        val envelope = runCatching { Json.parse(raw).asMap() }.getOrElse {
            throw NativeException("bad_response", "核心返回的不是合法 JSON：${raw.take(200)}")
        }
        if (!envelope.flag("ok")) {
            val error = envelope["error"].asMap()
            val code = error.str("code").ifBlank { "internal" }
            val message = error.str("message").ifBlank { "核心调用失败：$action" }
            throw NativeException(code, message)
        }
        return envelope["data"]
    }

    /** 与 [call] 相同，但用 Pair 表达成败，便于界面层直接判断。 */
    fun tryCall(action: String, args: Map<String, Any?> = emptyMap()): Pair<Boolean, Any?> = try {
        true to call(action, args)
    } catch (e: Exception) {
        false to null
    }

    /** 核心支持的全部动作名，等价于 native.actions()。 */
    fun actions(): List<String> {
        ensureReady()
        return Json.parse(nativeActions()).asList().mapNotNull { it?.toString() }
    }

    private fun ensureReady() {
        if (ready) return
        synchronized(this) {
            if (ready) return
            loadLibrary()
            val code = nativeInit(dataRoot)
            if (code != 0) {
                throw NativeException("init_failed", "核心初始化失败（返回码 $code），数据目录：$dataRoot")
            }
            ready = true
        }
    }

    /** 依次尝试 java.library.path、工作目录、jar 所在目录与上两级目录。 */
    private fun loadLibrary() {
        val tried = mutableListOf<String>()
        runCatching { System.loadLibrary(LIB_NAME) }.onSuccess { return }.onFailure {
            tried.add("java.library.path（${it.message}）")
        }
        for (candidate in candidates()) {
            if (!Files.isRegularFile(candidate)) {
                tried.add(candidate.toString())
                continue
            }
            runCatching { System.load(candidate.toString()) }.onSuccess { return }
            tried.add(candidate.toString())
        }
        throw NativeException(
            "library_missing",
            "找不到核心动态库 $LIB_FILE，桌面端无法启动。\n" +
                "请确认 $LIB_FILE 与程序放在同一目录（或放入 java.library.path 指向的目录）后重试。\n" +
                "已尝试：${tried.joinToString("；")}",
        )
    }

    private fun candidates(): List<Path> {
        val result = LinkedHashSet<Path>()
        fun add(dir: Path?) {
            if (dir == null) return
            result.add(dir.toAbsolutePath().normalize().resolve(LIB_FILE))
        }
        fun addWithParents(dir: Path?, depth: Int) {
            var current = dir
            var level = 0
            while (current != null && level <= depth) {
                add(current)
                current = current.parent
                level++
            }
        }

        (System.getProperty("java.library.path") ?: "").split(File.pathSeparatorChar).forEach {
            if (it.isNotBlank()) add(pathOrNull(it))
        }
        addWithParents(pathOrNull(System.getProperty("user.dir") ?: "."), 3)
        addWithParents(codeSourceDir(), 2)
        return result.toList()
    }

    /** 部分环境会在 java.library.path 里给出 \\?\ 前缀，java.nio 不接受，先去掉。 */
    private fun pathOrNull(text: String): Path? {
        val value = when {
            text.startsWith("\\\\?\\UNC\\") -> "\\\\" + text.substring(8)
            text.startsWith("\\\\?\\") -> text.substring(4)
            else -> text
        }
        return runCatching { Paths.get(value) }.getOrNull()
    }

    private fun codeSourceDir(): Path? = runCatching {
        val location = NativeCore::class.java.protectionDomain?.codeSource?.location ?: return null
        val file = File(URI(location.toExternalForm()))
        if (file.isDirectory) file.toPath() else file.parentFile?.toPath()
    }.getOrNull()
}
