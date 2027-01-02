package com.example.timetable.desktop

/**
 * 个性化设置（settings.json → personalization）。
 * 字段、默认值与非法值钳制规则与 Python 端 core/prefs.py 保持一致：
 * - theme.follow_system（默认 true）/ theme.mode（light / dark）
 * - schedule.auto_fit（默认 true）/ cell_w（40~480，默认 120）/ cell_h（28~320，默认 64）/ nav（paging / slide）
 * - long_text.mode（width / wrap）
 */
object Prefs {
    data class Personalization(
        val followSystem: Boolean,
        val themeMode: String,
        val autoFit: Boolean,
        val cellW: Int,
        val cellH: Int,
        val nav: String,
        val longTextMode: String,
    )

    val DEFAULT = Personalization(
        followSystem = true,
        themeMode = "light",
        autoFit = true,
        cellW = 120,
        cellH = 64,
        nav = "paging",
        longTextMode = "width",
    )

    fun load(): Personalization {
        val root = runCatching { DataStore.settings()["personalization"].asMap() }.getOrNull() ?: return DEFAULT
        val theme = root["theme"].asMap()
        val schedule = root["schedule"].asMap()
        val longText = root["long_text"].asMap()

        val mode = when (theme.str("mode").lowercase()) {
            "light" -> "light"
            "dark" -> "dark"
            else -> DEFAULT.themeMode
        }
        val nav = when (schedule.str("nav").lowercase()) {
            "paging" -> "paging"
            "slide" -> "slide"
            else -> DEFAULT.nav
        }
        val longTextMode = when (longText.str("mode").lowercase()) {
            "width" -> "width"
            "wrap" -> "wrap"
            else -> DEFAULT.longTextMode
        }
        return Personalization(
            followSystem = theme.optFlag("follow_system", DEFAULT.followSystem),
            themeMode = mode,
            autoFit = schedule.optFlag("auto_fit", DEFAULT.autoFit),
            cellW = schedule.optInt("cell_w", DEFAULT.cellW, 40, 480),
            cellH = schedule.optInt("cell_h", DEFAULT.cellH, 28, 320),
            nav = nav,
            longTextMode = longTextMode,
        )
    }

    fun save(p: Personalization) {
        val settings = DataStore.settings()
        settings["personalization"] = Json.obj(
            "theme" to Json.obj("follow_system" to p.followSystem, "mode" to p.themeMode),
            "schedule" to Json.obj(
                "auto_fit" to p.autoFit,
                "cell_w" to p.cellW,
                "cell_h" to p.cellH,
                "nav" to p.nav,
            ),
            "long_text" to Json.obj("mode" to p.longTextMode),
        )
        DataStore.saveSettings(settings)
    }

    /** 实际生效的主题：跟随系统时读取 Windows 深浅色，否则取固定值。 */
    fun effectiveTheme(p: Personalization = load()): String =
        if (p.followSystem) systemTheme() else p.themeMode

    /** Windows 注册表 AppsUseLightTheme：0 表示应用使用深色；非 Windows 或读取失败按浅色。 */
    fun systemTheme(): String {
        if (System.getProperty("os.name", "").lowercase().contains("windows")) {
            val output = runCatching {
                val process = ProcessBuilder(
                    "reg", "query",
                    """HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize""",
                    "/v", "AppsUseLightTheme",
                ).start()
                process.inputStream.bufferedReader().readText()
            }.getOrNull()
            if (output != null && Regex("0x0\\b").containsMatchIn(output)) return "dark"
        }
        return "light"
    }
}

fun Map<*, *>.optFlag(key: String, default: Boolean): Boolean = when (val v = this[key]) {
    is Boolean -> v
    is Number -> v.toInt() != 0
    is String -> when (v.lowercase()) {
        "true", "1" -> true
        "false", "0" -> false
        else -> default
    }
    null -> default
    else -> default
}

fun Map<*, *>.optInt(key: String, default: Int, min: Int, max: Int): Int {
    val value = when (val v = this[key]) {
        is Number -> v.toInt()
        is String -> v.toIntOrNull() ?: return default
        null -> return default
        else -> return default
    }
    return value.coerceIn(min, max)
}
