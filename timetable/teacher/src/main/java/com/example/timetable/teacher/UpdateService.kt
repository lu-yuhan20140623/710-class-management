package com.example.timetable.teacher

import android.app.Activity
import android.app.AlertDialog
import android.app.Dialog
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.nio.charset.StandardCharsets
import java.util.concurrent.atomic.AtomicBoolean

data class UpdateInfo(val version: String, val url: String, val notes: String)

/** APK 更新：读取官网 /site-config 的一体机版本号，支持进度条与超时提示。 */
object UpdateService {
    private const val CURRENT_VERSION = "1.2.1"
    private const val PREFS = "teacher_update"
    private const val KEY_SKIPPED = "update_skipped"
    private const val CONNECT_TIMEOUT = 15_000
    private const val READ_TIMEOUT = 15_000
    private const val TOTAL_TIMEOUT = 5 * 60 * 1000L
    private const val SKIP_WINDOW = 24 * 60 * 60 * 1000L

    fun currentVersion(): String = CURRENT_VERSION

    /** callback 为空时用于后台开机检查，发现新版本后拉起提示 Activity。 */
    fun check(
        context: Context,
        manualUrl: String? = null,
        callback: ((UpdateInfo?, String?) -> Unit)? = null,
    ) {
        val handler = Handler(Looper.getMainLooper())
        Thread({
            val result = runCatching {
                val base = DataStore.settings()["cloud_api"].asMap().str("base").trimEnd('/')
                    .ifBlank { CloudService.BASE_PRIMARY }
                val endpoint = manualUrl?.takeIf { it.startsWith("http") } ?: "$base/site-config"
                val connection = URL(endpoint).openConnection() as HttpURLConnection
                connection.connectTimeout = 6000
                connection.readTimeout = 8000
                val text = try {
                    connection.inputStream.bufferedReader(StandardCharsets.UTF_8).use { it.readText() }
                } finally {
                    connection.disconnect()
                }
                val root = Json.parse(text).asMap()
                val site = if (root.containsKey("site")) root["site"].asMap() else root
                val version = site.str("android_pc_version").ifBlank { site.str("version") }
                val apk = site.str("android_pc_apk").ifBlank { site.str("apk").ifBlank { site.str("url") } }
                if (version.isBlank() || apk.isBlank()) error("版本接口未返回版本或安装包地址")
                val apkUrl = if (apk.startsWith("http")) apk else "$base/${apk.trimStart('/')}"
                UpdateInfo(version, apkUrl, root.str("notes").ifBlank { site.str("notes") })
            }
            handler.post {
                result.fold(
                    onSuccess = { info ->
                        if (callback != null) {
                            callback(info, null)
                        } else if (isNewer(info.version, CURRENT_VERSION) &&
                            System.currentTimeMillis() - skippedAt(context) >= SKIP_WINDOW
                        ) {
                            runCatching {
                                context.startActivity(
                                    Intent(context, UpdatePromptActivity::class.java)
                                        .putExtra("version", info.version)
                                        .putExtra("url", info.url)
                                        .putExtra("notes", info.notes)
                                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                                )
                            }
                        }
                    },
                    onFailure = { error ->
                        if (callback != null) callback(null, error.message ?: "检查失败")
                    },
                )
            }
        }, "update-check").apply { isDaemon = true }.start()
    }

    /** 版本号拆分规则与比较交给 C++ 核心（update.version_tuple），避免两端口径不一致。 */
    fun isNewer(latest: String, current: String): Boolean {
        val a = versionTuple(latest)
        val b = versionTuple(current)
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0L }
            val y = b.getOrElse(i) { 0L }
            if (x != y) return x > y
        }
        return false
    }

    private fun versionTuple(text: String): List<Long> =
        NativeCore.tryCall("update.version_tuple", linkedMapOf("text" to text))
            .asList().mapNotNull { it.toString().toLongOrNull() }

    private fun skippedAt(context: Context): Long {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return runCatching { prefs.getLong(KEY_SKIPPED, 0L) }.getOrElse {
            prefs.getString(KEY_SKIPPED, "")?.toLongOrNull() ?: 0L
        }
    }

    fun markSkipped(context: Context, version: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putLong(KEY_SKIPPED, System.currentTimeMillis()).apply()
    }

    fun downloadAndInstall(activity: Activity, info: UpdateInfo) = download(activity, info)

    private fun download(activity: Activity, info: UpdateInfo) {
        val density = activity.resources.displayMetrics.density
        val pad = (20 * density).toInt()
        val label = TextView(activity).apply {
            text = "正在连接下载服务器…"
            textSize = 14f
            setPadding(0, 0, 0, pad / 2)
        }
        val bar = ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
            max = 100
        }
        val view = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
            addView(label)
            addView(bar, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        val cancelled = AtomicBoolean(false)
        val dialog: Dialog = AlertDialog.Builder(activity)
            .setTitle("正在下载 v${info.version}")
            .setView(view)
            .setNegativeButton("取消") { _, _ -> cancelled.set(true) }
            .setCancelable(false)
            .create()
        dialog.show()

        var connection: HttpURLConnection? = null
        Thread({
            val dir = File(activity.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: activity.filesDir, "update")
            val dest = File(dir, "ClassSchedule_AndroidPC_${info.version}.apk")
            val tmp = File(dir, dest.name + ".part")
            try {
                dir.mkdirs()
                if (dest.exists() && dest.length() > 0) {
                    activity.runOnUiThread { dialog.dismiss(); install(activity, dest, info) }
                    return@Thread
                }
                tmp.delete()
                connection = (URL(info.url).openConnection() as HttpURLConnection).apply {
                    connectTimeout = CONNECT_TIMEOUT
                    readTimeout = READ_TIMEOUT
                    instanceFollowRedirects = true
                }
                val total = connection!!.contentLengthLong
                var done = 0L
                val deadline = System.currentTimeMillis() + TOTAL_TIMEOUT
                connection!!.inputStream.use { input ->
                    FileOutputStream(tmp).use { out ->
                        val buffer = ByteArray(64 * 1024)
                        while (true) {
                            if (cancelled.get()) throw InterruptedException("已取消下载")
                            if (System.currentTimeMillis() > deadline) throw SocketTimeoutException("超过 5 分钟仍未下载完成")
                            val n = input.read(buffer)
                            if (n < 0) break
                            out.write(buffer, 0, n)
                            done += n
                            val at = done
                            activity.runOnUiThread { progress(bar, label, at, total) }
                        }
                    }
                }
                if (total > 0 && done != total) throw IOException("下载不完整")
                dest.delete()
                if (!tmp.renameTo(dest)) throw IOException("保存安装包失败")
                activity.runOnUiThread { dialog.dismiss(); install(activity, dest, info) }
            } catch (e: Exception) {
                tmp.delete()
                activity.runOnUiThread {
                    dialog.dismiss()
                    if (!cancelled.get()) {
                        val message = if (e is SocketTimeoutException) "下载超时，请检查网络后重试。"
                        else "下载失败：${e.message ?: "网络异常"}"
                        AlertDialog.Builder(activity)
                            .setTitle("自动更新失败")
                            .setMessage(message)
                            .setPositiveButton("重试") { _, _ -> download(activity, info) }
                            .setNegativeButton("稍后", null)
                            .show()
                    }
                }
            } finally {
                connection?.disconnect()
            }
        }, "apk-download").apply { isDaemon = true }.start()
    }

    private fun progress(bar: ProgressBar, label: TextView, done: Long, total: Long) {
        if (total > 0) {
            if (bar.isIndeterminate) bar.isIndeterminate = false
            val pct = (done * 100 / total).toInt().coerceIn(0, 100)
            bar.progress = pct
            label.text = "%.1f / %.1f MB（%d%%）".format(done / 1048576.0, total / 1048576.0, pct)
        } else {
            label.text = "已下载 %.1f MB".format(done / 1048576.0)
        }
    }

    private fun install(activity: Activity, file: File, info: UpdateInfo) {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !activity.packageManager.canRequestPackageInstalls()) {
                AlertDialog.Builder(activity)
                    .setTitle("需要安装权限")
                    .setMessage("请允许本应用安装未知来源应用，返回后重新点「立即下载」即可。")
                    .setPositiveButton("去设置") { _, _ ->
                        runCatching {
                            activity.startActivity(
                                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${activity.packageName}"))
                                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            )
                        }
                    }
                    .setNegativeButton("取消", null)
                    .show()
                return
            }
            val uri = FileProvider.getUriForFile(activity, "${activity.packageName}.fileprovider", file)
            activity.startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            })
        } catch (e: Exception) {
            Toast.makeText(activity, "无法打开安装器：${e.message}", Toast.LENGTH_LONG).show()
        }
    }
}
