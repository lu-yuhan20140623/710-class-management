package com.example.timetable.teacher

import android.content.Context
import java.io.File

/**
 * 应用私有目录与设置读写的薄封装。
 *
 * 业务数据（课表、积分、卫生、作业、密钥）已全部交给 C++ 核心，这里只剩两类活：
 * 1. 核心同样读写的那些文件需要定位到 Context 的 filesDir；
 * 2. 核心没有对应动作的外设文件（设置、家长账号、设备授权、插件状态）的落盘。
 * 设置与班级名优先走核心动作，核心未就绪时退回直接读文件，避免提前调用丢配置。
 */
object DataStore {
    @Volatile
    var context: Context? = null
        set(value) {
            field = value
            if (value != null) {
                // 核心缺失时只降级（各服务返回空数据），不阻断界面启动
                runCatching { NativeCore.init(value) }
            }
        }

    private val directory: File
        get() = context?.filesDir ?: File(System.getProperty("java.io.tmpdir"), "timetable-teacher")

    fun path(name: String): File = File(directory, name)

    @Synchronized
    fun loadMap(name: String): MutableMap<String, Any?> {
        val file = path(name)
        if (!file.exists()) return linkedMapOf()
        val parsed = runCatching { Json.parse(file.readText(Charsets.UTF_8)) }.getOrNull()
        return parsed.asMutableMap()
    }

    @Synchronized
    fun loadList(name: String): MutableList<Any?> {
        val file = path(name)
        if (!file.exists()) return mutableListOf()
        val parsed = runCatching { Json.parse(file.readText(Charsets.UTF_8)) }.getOrNull()
        return parsed.asMutableList()
    }

    @Synchronized
    fun save(name: String, value: Any?) {
        directory.mkdirs()
        val target = path(name)
        val tmp = File(directory, "$name.tmp")
        tmp.writeText(Json.pretty(value), Charsets.UTF_8)
        if (target.exists()) target.delete()
        tmp.renameTo(target)
    }

    fun settings(): MutableMap<String, Any?> {
        val native = NativeCore.tryCall("store.roster.load_settings")
        if (native is Map<*, *>) return native.asMutableMap()
        return loadMap("settings.json")
    }

    fun saveSettings(settings: Map<String, Any?>) = save("settings.json", settings)

    fun className(): String {
        val native = NativeCore.tryCall("net.lan.class_name") as? String
        if (!native.isNullOrBlank()) return native
        val classes = loadList("class_data.txt")
        return classes.firstOrNull { it is String && it.isNotBlank() }?.toString() ?: "七年级10班"
    }
}
