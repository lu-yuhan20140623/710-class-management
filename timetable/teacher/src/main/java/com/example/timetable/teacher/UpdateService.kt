package com.example.timetable.teacher

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Environment
import androidx.core.content.FileProvider
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

data class UpdateInfo(val version: String, val url: String, val notes: String)

/** APK 更新检查与安装，沿用官网后端的 /api/version 约定。 */
object UpdateService {
    private const val CURRENT_VERSION = "1.0.0"

    fun currentVersion(): String = CURRENT_VERSION

    fun check(activity: Activity, manualUrl: String? = null, callback: (UpdateInfo?, String?) -> Unit) {
        Thread({
            val result = runCatching {
                val base = DataStore.settings()["cloud_api"].asMap().str("base").trimEnd('/')
                    .ifBlank { "https://710-class-management.pages.dev" }
                val endpoint = manualUrl?.takeIf { it.startsWith("http") } ?: "$base/api/version"
                val connection = URL(endpoint).openConnection() as HttpURLConnection
                connection.connectTimeout = 6000
                connection.readTimeout = 6000
                val text = connection.getInputStream().bufferedReader(StandardCharsets.UTF_8).use { it.readText() }
                val data = Json.parse(text).asMap()
                val version = data.str("version").ifBlank { data.str("latest") }
                val apkUrl = data.str("apk").ifBlank { data.str("apk_url") }.ifBlank { data.str("url") }
                if (version.isBlank() || apkUrl.isBlank()) error("版本接口未返回 version/apk")
                UpdateInfo(version, apkUrl, data.str("notes").ifBlank { data.str("changelog") })
            }
            activity.runOnUiThread {
                result.fold(
                    onSuccess = { callback(it, null) },
                    onFailure = { callback(null, it.message ?: "检查失败") },
                )
            }
        }, "update-check").apply { isDaemon = true }.start()
    }

    fun downloadAndInstall(activity: Activity, info: UpdateInfo) {
        Thread({
            val result = runCatching {
                val dir = activity.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: activity.filesDir
                val file = File(dir, "Class_Schedule_Setup_v${info.version}_Android_PC_x64.apk")
                val connection = URL(info.url).openConnection() as HttpURLConnection
                connection.connectTimeout = 8000
                connection.readTimeout = 20000
                connection.inputStream.use { input ->
                    file.outputStream().use { output -> input.copyTo(output) }
                }
                file
            }
            activity.runOnUiThread {
                result.fold(
                    onSuccess = { file -> install(activity, file) },
                    onFailure = { android.widget.Toast.makeText(activity, "下载失败：${it.message}", android.widget.Toast.LENGTH_LONG).show() },
                )
            }
        }, "update-download").apply { isDaemon = true }.start()
    }

    private fun install(context: Context, file: File) {
        runCatching {
            val uri: Uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
        }.onFailure {
            android.widget.Toast.makeText(context, "无法打开安装器：${it.message}", android.widget.Toast.LENGTH_LONG).show()
        }
    }
}
