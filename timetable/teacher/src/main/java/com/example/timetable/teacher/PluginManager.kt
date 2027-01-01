package com.example.timetable.teacher

import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.OpenableColumns
import com.example.timetable.plugin.PLUGIN_API_VERSION
import com.example.timetable.plugin.PluginBall
import com.example.timetable.plugin.PluginContext
import com.example.timetable.plugin.PluginData
import com.example.timetable.plugin.PluginEvents
import com.example.timetable.plugin.PluginInfo
import com.example.timetable.plugin.PluginSettings
import com.example.timetable.plugin.PluginUi
import com.example.timetable.plugin.TeacherPlugin
import dalvik.system.DexClassLoader
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.zip.ZipFile

data class PluginMenuItem(val pluginId: String, val label: String, val order: Int, val action: () -> Unit)

data class LoadedPlugin(
    val info: PluginInfo,
    val file: File,
    val instance: TeacherPlugin,
    var enabled: Boolean,
)

/** 与 Windows plugin_api.py 对应的 Android DEX 插件框架。 */
object PluginManager {
    private const val ENTRY_CLASS = "com.example.timetable.plugin.Entry"
    private const val DEFAULT_MARKET_URL = "https://20261120-class-management.top/plugins/market.json"
    private val plugins = mutableListOf<LoadedPlugin>()
    private val mainMenus = mutableListOf<PluginMenuItem>()
    private val scoreMenus = mutableListOf<PluginMenuItem>()
    private val ballMenus = mutableListOf<PluginMenuItem>()
    private val eventSubs = mutableMapOf<String, MutableList<(Map<String, Any?>) -> Unit>>()
    private var loaded = false

    fun pluginDir(): File = File(DataStore.path("settings.json").parentFile, "plugins").apply { mkdirs() }

    fun plugins(): List<LoadedPlugin> = plugins.toList()

    fun mainMenus(): List<PluginMenuItem> = mainMenus.sortedBy { it.order }

    fun scoreMenus(): List<PluginMenuItem> = scoreMenus.sortedBy { it.order }

    fun ballMenus(): List<PluginMenuItem> = ballMenus.sortedBy { it.order }

    fun ensureLoaded() {
        if (loaded) return
        val context = DataStore.context
        val dir = pluginDir()
        if (context != null && (dir.listFiles()?.isEmpty() != false)) {
            runCatching {
                context.assets.open("sample_plugin.apk").use { input ->
                    File(dir, "sample_plugin.apk").outputStream().use { output -> input.copyTo(output) }
                }
            }.onFailure { PluginLog.error("安装内置示例插件失败：${it.message}") }
        }
        reload()
    }

    @Synchronized
    fun reload() {
        loaded = true
        plugins.clear(); mainMenus.clear(); scoreMenus.clear(); ballMenus.clear(); eventSubs.clear()
        val context = DataStore.context ?: return
        pluginDir().listFiles { f -> f.extension in listOf("apk", "dex") }?.sortedBy { it.name }?.forEach { file ->
            runCatching {
                val optimized = File(context.cacheDir, "dexopt/${file.nameWithoutExtension}").apply { mkdirs() }
                val loader = DexClassLoader(file.absolutePath, optimized.absolutePath, null, context.classLoader)
                val instance = loader.loadClass(ENTRY_CLASS).getConstructor().newInstance() as TeacherPlugin
                val info = instance.info
                if (info.apiVersion > PLUGIN_API_VERSION) return@runCatching
                val enabled = isEnabled(info.id)
                plugins.add(LoadedPlugin(info, file, instance, enabled))
                if (enabled) instance.register(ContextImpl(info.id))
            }.onFailure { PluginLog.error("加载插件 ${file.name} 失败：${it.message}") }
        }
        plugins.sortBy { it.info.priority }
        emit("app_ready", linkedMapOf("time" to System.currentTimeMillis()))
    }

    /** 启用状态由核心（plugin.*_plugin_enabled）统一维护，未登记过的插件默认启用。 */
    private fun isEnabled(pluginId: String): Boolean {
        val value = NativeCore.tryCall("plugin.is_plugin_enabled", linkedMapOf("plugin_id" to pluginId))
        return value == true || value == null
    }

    fun setEnabled(id: String, enabled: Boolean) {
        NativeCore.tryCall(
            "plugin.set_plugin_enabled",
            linkedMapOf("plugin_id" to id, "enabled" to enabled),
        )
        reload()
    }

    private fun probe(file: File): PluginInfo {
        val context = DataStore.context ?: error("插件框架尚未初始化")
        val optimized = File(context.cacheDir, "dexopt/probe-${file.nameWithoutExtension}").apply { mkdirs() }
        val loader = DexClassLoader(file.absolutePath, optimized.absolutePath, null, context.classLoader)
        val info = (loader.loadClass(ENTRY_CLASS).getConstructor().newInstance() as TeacherPlugin).info
        if (info.id.isBlank()) error("插件 ID 为空")
        if (info.apiVersion > PLUGIN_API_VERSION) {
            error("插件需要 API v${info.apiVersion}，当前一体机端支持 v$PLUGIN_API_VERSION")
        }
        return info
    }

    private fun extractCandidate(source: File): File? {
        if (source.extension.equals("apk", true) || source.extension.equals("dex", true)) return source
        if (!source.extension.equals("zip", true)) return null
        return ZipFile(source).use { zip ->
            val entry = zip.entries().toList().firstOrNull { item ->
                !item.isDirectory && (item.name.endsWith(".apk", true) || item.name.endsWith(".dex", true))
            } ?: return null
            val name = File(entry.name).name.ifBlank { "plugin.apk" }
            val target = File(source.parentFile, "extracted-$name")
            zip.getInputStream(entry).use { input -> target.outputStream().use { output -> input.copyTo(output) } }
            target
        }
    }

    fun install(file: File): Pair<Boolean, String> {
        if (!file.exists()) return false to "插件文件不存在"
        val candidate = runCatching { extractCandidate(file) }
            .getOrElse { return false to "读取插件包失败：${it.message}" }
            ?: return false to "不是 Android 插件包：需要 .apk / .dex，或包含它们的 .zip"
        val info = runCatching { probe(candidate) }
            .getOrElse { return false to "插件校验失败：${it.message}" }
        val safeId = info.id.replace(Regex("[^A-Za-z0-9_.-]"), "_")
        val target = File(pluginDir(), "$safeId-${System.currentTimeMillis()}.apk")
        return runCatching {
            candidate.copyTo(target, overwrite = true)
            plugins.filter { it.info.id == info.id }.forEach { runCatching { it.file.delete() } }
            reload()
            true to "插件已安装：${info.name} v${info.version}"
        }.getOrElse {
            runCatching { target.delete() }
            false to "安装失败：${it.message}"
        }
    }

    private fun incomingName(context: Context, uri: Uri): String {
        var name = ""
        runCatching {
            context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) name = cursor.getString(0).orEmpty()
            }
        }
        if (name.isBlank()) name = uri.lastPathSegment.orEmpty()
        if (!name.contains('.')) {
            val mime = context.contentResolver.getType(uri).orEmpty()
            name += when {
                mime.contains("zip") -> ".zip"
                mime.contains("dex") -> ".dex"
                else -> ".apk"
            }
        }
        return name.replace(Regex("[^A-Za-z0-9_.-]"), "_").ifBlank { "plugin.apk" }
    }

    fun install(context: Context, uri: Uri): Pair<Boolean, String> {
        val tmp = File(context.cacheDir, incomingName(context, uri))
        return try {
            context.contentResolver.openInputStream(uri)?.use { input ->
                tmp.outputStream().use { output -> input.copyTo(output) }
            } ?: return false to "无法读取插件文件"
            install(tmp)
        } catch (e: Exception) {
            false to "安装失败：${e.message}"
        } finally {
            runCatching { tmp.delete() }
        }
    }

    fun marketUrl(context: Context): String =
        DataStore.settings().str("plugin_market_url").ifBlank { DEFAULT_MARKET_URL }

    fun setMarketUrl(context: Context, url: String) {
        val settings = DataStore.settings()
        settings["plugin_market_url"] = url.trim().ifBlank { DEFAULT_MARKET_URL }
        DataStore.saveSettings(settings)
    }

    private fun download(url: String, target: File) {
        val connection = URL(url).openConnection() as HttpURLConnection
        connection.connectTimeout = 15_000
        connection.readTimeout = 30_000
        connection.instanceFollowRedirects = true
        connection.setRequestProperty("User-Agent", "ClassScheduleAndroidPC/1.2.1")
        val code = connection.responseCode
        if (code !in 200..299) error("下载失败：HTTP $code")
        connection.inputStream.use { input -> target.outputStream().use { output -> input.copyTo(output) } }
        connection.disconnect()
    }

    private fun fileSha256(file: File): String = MessageDigest.getInstance("SHA-256")
        .digest(file.readBytes()).joinToString("") { "%02x".format(it) }

    fun installFromUrl(context: Context, url: String, sha256: String = "", onDone: (Boolean, String) -> Unit) {
        Thread {
            val result = runCatching {
                val address = url.trim()
                if (!address.startsWith("http://") && !address.startsWith("https://")) error("请填写 http(s) 地址")
                val rawName = address.substringBefore('?').substringAfterLast('/').ifBlank { "plugin.apk" }
                val name = if (rawName.contains('.')) rawName else "$rawName.apk"
                val target = File(context.cacheDir, "download-$name")
                download(address, target)
                val result = if (sha256.isNotBlank() && fileSha256(target) != sha256.trim().lowercase()) {
                    false to "安装包校验失败：SHA-256 不匹配"
                } else install(target)
                runCatching { target.delete() }
                result
            }.getOrElse { false to "下载失败：${it.message}" }
            Handler(Looper.getMainLooper()).post { onDone(result.first, result.second) }
        }.apply { isDaemon = true }.start()
    }

    fun loadMarket(context: Context, onDone: (List<Map<String, Any?>>, String?) -> Unit) {
        Thread {
            val result = runCatching {
                val address = marketUrl(context)
                val file = File(context.cacheDir, "plugin_market.json")
                download(address, file)
                val root = Json.parse(file.readText(Charsets.UTF_8)).asMap()
                runCatching { file.delete() }
                root["plugins"].asList().map { it.asMap() }
            }
            Handler(Looper.getMainLooper()).post {
                result.fold(
                    onSuccess = { onDone(it, null) },
                    onFailure = { onDone(emptyList(), it.message ?: "插件市场读取失败") },
                )
            }
        }.apply { isDaemon = true }.start()
    }

    fun packageUrl(marketAddress: String, item: Map<String, Any?>): String {
        val path = item.str("package").ifBlank { item.str("package_url") }
        if (path.startsWith("http://") || path.startsWith("https://")) return path
        val base = marketAddress.substringBeforeLast('/', "")
        return "$base/${path.trimStart('/')}"
    }

    fun incompatibility(item: Map<String, Any?>): String {
        val platforms = item["platforms"].asList().map { it.toString().lowercase() }
        if (platforms.isNotEmpty() && !platforms.contains("android") && !platforms.contains("all")) {
            return "仅支持 ${platforms.joinToString("/")}"
        }
        val min = item.str("min_app_version")
        if (min.isNotBlank() && UpdateService.isNewer(min, UpdateService.currentVersion())) {
            return "需要一体机 v$min 以上"
        }
        val api = item.num("api_version").toInt()
        if (api > PLUGIN_API_VERSION) return "需要插件 API v$api"
        val path = item.str("package").ifBlank { item.str("package_url") }
        val artifact = item.str("artifact")
        if (path.endsWith(".py", true) || artifact.endsWith(".py", true)) return "Windows Python 插件，Android 无法运行"
        if (!path.endsWith(".apk", true) && !path.endsWith(".dex", true) && !path.endsWith(".zip", true)) {
            return "缺少 Android 插件包"
        }
        return ""
    }

    fun remove(id: String): Pair<Boolean, String> {
        val plugin = plugins.firstOrNull { it.info.id == id } ?: return false to "未找到插件"
        return runCatching {
            plugin.file.delete()
            reload()
            true to "已移除插件：${plugin.info.name}"
        }.getOrElse { false to "移除失败：${it.message}" }
    }

    fun emit(event: String, payload: Map<String, Any?> = emptyMap()) {
        eventSubs[event]?.toList()?.forEach { callback ->
            runCatching { callback(payload) }.onFailure { PluginLog.error("事件 $event 回调异常：${it.message}") }
        }
    }

    private class ContextImpl(private val pluginId: String) : PluginContext {
        override val androidContext: Context get() = DataStore.context!!
        override val data: PluginData = object : PluginData {
            override fun loadStudents() = ScoreService.students()
            override fun saveStudents(data: Map<String, Any?>) {
                NativeCore.tryCall("store.score.save_students", linkedMapOf("data" to data))
            }
            override fun loadGroups() = ScoreService.groups()
            override fun saveGroups(data: Map<String, Any?>) {
                NativeCore.tryCall("store.score.save_groups", linkedMapOf("data" to data))
            }
            override fun loadHygiene() = HygieneService.data()
            override fun saveHygiene(data: Map<String, Any?>) {
                NativeCore.tryCall("store.score.save_hygiene", linkedMapOf("data" to data))
            }
            override fun classNames() = allClasses()
            override fun studentRows(className: String) = ScoreService.studentRows(className).map {
                mapOf<String, Any?>("sid" to it.sid, "name" to it.name, "group" to it.group, "total" to it.total)
            }
            override fun addPoint(className: String, sids: List<String>, reason: String, delta: Int) =
                ScoreService.addPoint(className, sids, reason, delta).also { emit("score_changed") }
        }
        override val settings: PluginSettings = object : PluginSettings {
            override fun get(key: String, default: String): String {
                val value = NativeCore.tryCall(
                    "plugin.settings_get",
                    linkedMapOf("plugin_id" to pluginId, "key" to key, "default" to default),
                )
                val text = value?.toString().orEmpty()
                return if (text.isBlank() || text == "null") default else text
            }

            override fun set(key: String, value: String) {
                NativeCore.tryCall(
                    "plugin.settings_set",
                    linkedMapOf("plugin_id" to pluginId, "key" to key, "value" to value),
                )
            }
        }
        override val ui: PluginUi = object : PluginUi {
            override fun addMainMenu(label: String, order: Int, action: () -> Unit) {
                mainMenus.add(PluginMenuItem(pluginId, label, order, action))
            }
            override fun addScoreMenu(label: String, order: Int, action: () -> Unit) {
                scoreMenus.add(PluginMenuItem(pluginId, label, order, action))
            }
        }
        override val ball: PluginBall = object : PluginBall {
            override fun addMenu(label: String, order: Int, action: () -> Unit) {
                ballMenus.add(PluginMenuItem(pluginId, label, order, action))
            }
        }
        override val events: PluginEvents = object : PluginEvents {
            override fun on(event: String, callback: (Map<String, Any?>) -> Unit) {
                eventSubs.getOrPut(event) { mutableListOf() }.add(callback)
            }
            override fun emit(event: String, payload: Map<String, Any?>) = PluginManager.emit(event, payload)
        }
    }
}

object PluginLog {
    fun error(message: String) {
        val file = DataStore.path("plugins.log")
        runCatching { file.appendText("[${java.time.LocalDateTime.now().format(DATE_TIME)}] $message\n") }
    }
}
