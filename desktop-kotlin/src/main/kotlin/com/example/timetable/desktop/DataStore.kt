package com.example.timetable.desktop

import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.Paths
import java.nio.file.StandardCopyOption
import kotlin.io.path.exists

/**
 * 数据目录定位与数据文件读写。
 * 业务数据统一由核心读写（store.score.* / store.roster.* / store.schedule.*）；
 * 只有 settings.json 仍需本地落盘——核心未提供整份设置的写入动作。
 */
object DataStore {
    val dataDir: Path = locateDataDir()

    private fun locateDataDir(): Path {
        System.getProperty("timetable.data.dir")?.let { return Paths.get(it).toAbsolutePath().normalize() }
        var dir = Paths.get("").toAbsolutePath().normalize()
        if (dir.resolve("student_data.txt").exists()) return dir
        dir.parent?.let { parent ->
            if (parent.resolve("student_data.txt").exists()) return parent
        }
        return dir
    }

    fun path(name: String): Path = dataDir.resolve(name)

    fun loadMap(name: String): MutableMap<String, Any?> = when (name) {
        "student_data.txt" -> NativeCore.call("store.score.load_students").asMutableMap()
        "group_data.txt" -> NativeCore.call("store.score.load_groups").asMutableMap()
        "hygiene_data.txt" -> NativeCore.call("store.score.load_hygiene").asMutableMap()
        "settings.json" -> NativeCore.call("store.roster.load_settings").asMutableMap()
        "overrides.json" -> NativeCore.call("store.schedule.get_all_overrides").asMutableMap()
        else -> linkedMapOf()
    }

    fun loadList(name: String): MutableList<Any?> = when (name) {
        "class_data.txt" -> NativeCore.call("store.score.load_classes").asMutableList()
        "disabled_ranges.json" -> NativeCore.call("store.schedule.get_all_disabled_ranges").asMutableList()
        else -> mutableListOf()
    }

    fun save(name: String, value: Any?) {
        val target = path(name)
        val tmp = target.resolveSibling(target.fileName.toString() + ".ktmp")
        Files.createDirectories(target.parent)
        Files.writeString(tmp, Json.pretty(value), StandardCharsets.UTF_8)
        runCatching {
            Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
        }.onFailure {
            Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING)
        }
    }

    fun settings(): MutableMap<String, Any?> = loadMap("settings.json")

    fun saveSettings(settings: Map<String, Any?>) = save("settings.json", settings)

    fun className(): String =
        NativeCore.call("store.score.default_class")?.toString().orEmpty().ifBlank { "七年级10班" }
}
