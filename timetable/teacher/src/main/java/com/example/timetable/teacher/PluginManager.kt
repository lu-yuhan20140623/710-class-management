package com.example.timetable.teacher

import android.content.Context
import android.net.Uri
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
        val states = DataStore.loadMap("plugin_states.json")
        pluginDir().listFiles { f -> f.extension in listOf("apk", "dex") }?.sortedBy { it.name }?.forEach { file ->
            runCatching {
                val optimized = File(context.cacheDir, "dexopt/${file.nameWithoutExtension}").apply { mkdirs() }
                val loader = DexClassLoader(file.absolutePath, optimized.absolutePath, null, context.classLoader)
                val instance = loader.loadClass(ENTRY_CLASS).getConstructor().newInstance() as TeacherPlugin
                val info = instance.info
                if (info.apiVersion > PLUGIN_API_VERSION) return@runCatching
                val enabled = states[info.id]?.toString()?.toBooleanStrictOrNull() ?: true
                plugins.add(LoadedPlugin(info, file, instance, enabled))
                if (enabled) instance.register(ContextImpl(info.id))
            }.onFailure { PluginLog.error("加载插件 ${file.name} 失败：${it.message}") }
        }
        plugins.sortBy { it.info.priority }
        emit("app_ready", linkedMapOf("time" to System.currentTimeMillis()))
    }

    fun setEnabled(id: String, enabled: Boolean) {
        val states = DataStore.loadMap("plugin_states.json")
        states[id] = enabled
        DataStore.save("plugin_states.json", states)
        reload()
    }

    fun install(file: File): Pair<Boolean, String> {
        if (!file.exists()) return false to "插件文件不存在"
        val target = File(pluginDir(), "${System.currentTimeMillis()}.apk")
        return runCatching {
            file.copyTo(target, overwrite = true)
            reload()
            true to "插件已安装：${file.name}"
        }.getOrElse { false to "安装失败：${it.message}" }
    }

    fun install(context: Context, uri: Uri): Pair<Boolean, String> {
        val tmp = File(context.cacheDir, "incoming_plugin.apk")
        return try {
            context.contentResolver.openInputStream(uri)?.use { input ->
                tmp.outputStream().use { output -> input.copyTo(output) }
            } ?: return false to "无法读取插件文件"
            install(tmp)
        } catch (e: Exception) {
            false to "安装失败：${e.message}"
        }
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
            override fun saveStudents(data: Map<String, Any?>) = DataStore.save("student_data.txt", data)
            override fun loadGroups() = ScoreService.groups()
            override fun saveGroups(data: Map<String, Any?>) = DataStore.save("group_data.txt", data)
            override fun loadHygiene() = HygieneService.data()
            override fun saveHygiene(data: Map<String, Any?>) = DataStore.save("hygiene_data.txt", data)
            override fun classNames() = allClasses()
            override fun studentRows(className: String) = ScoreService.studentRows(className).map {
                mapOf<String, Any?>("sid" to it.sid, "name" to it.name, "group" to it.group, "total" to it.total)
            }
            override fun addPoint(className: String, sids: List<String>, reason: String, delta: Int) =
                ScoreService.addPoint(className, sids, reason, delta).also { emit("score_changed") }
        }
        override val settings: PluginSettings = object : PluginSettings {
            private fun data() = DataStore.loadMap("plugins_data/$pluginId.json")
            override fun get(key: String, default: String) = data()[key]?.toString() ?: default
            override fun set(key: String, value: String) {
                val map = data(); map[key] = value; DataStore.save("plugins_data/$pluginId.json", map)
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
