package com.example.timetable.desktop

import java.io.File
import java.net.URI

/**
 * Windows 开机自启动（注册表 HKCU Run，行为对齐 Python core/autostart.py）。
 * 桌面 Kotlin 端注册自身（javaw -jar），注册表项名与 Python 端区分开。
 */
object Autostart {
    private const val RUN_KEY = """HKCU\Software\Microsoft\Windows\CurrentVersion\Run"""
    private const val APP_NAME = "ClassScheduleKotlin"

    fun isRegistered(): Boolean {
        if (!isWindows()) return false
        val output = runReg(listOf("reg", "query", RUN_KEY, "/v", APP_NAME))
        return output?.contains(APP_NAME, ignoreCase = true) == true
    }

    fun register(): Boolean {
        if (!isWindows()) return false
        val command = command() ?: return false
        return runReg(listOf("reg", "add", RUN_KEY, "/v", APP_NAME, "/t", "REG_SZ", "/d", command, "/f")) != null
    }

    fun unregister(): Boolean {
        if (!isWindows()) return false
        return runReg(listOf("reg", "delete", RUN_KEY, "/v", APP_NAME, "/f")) != null
    }

    /** 启动命令：javaw.exe -jar 当前 jar；从 classes 目录运行（开发态）时返回 null。 */
    fun command(): String? {
        val location = DesktopApp::class.java.protectionDomain?.codeSource?.location ?: return null
        val file = runCatching { File(URI(location.toExternalForm())) }.getOrNull() ?: return null
        if (!file.isFile) return null
        val javaw = File(System.getProperty("java.home"), "bin/javaw.exe")
        val exe = if (javaw.isFile) javaw.absolutePath else File(System.getProperty("java.home"), "bin/java.exe").absolutePath
        return "\"$exe\" -jar \"${file.absolutePath}\""
    }

    private fun isWindows(): Boolean = System.getProperty("os.name", "").lowercase().contains("windows")

    private fun runReg(args: List<String>): String? = runCatching {
        val process = ProcessBuilder(args).start()
        val output = process.inputStream.bufferedReader().readText()
        process.errorStream.bufferedReader().readText()
        process.waitFor()
        output
    }.getOrNull()
}
