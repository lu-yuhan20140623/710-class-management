package com.example.timetable

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 手机端自动更新：读取官网 /site-config 里的安卓版本号，
 * 发现新版本后在 App 内下载 APK 并显示进度条；
 * 超时或失败提示「自动更新失败」，可重试或前往官网。
 */
object UpdateChecker {
    private const val PREFS = "lan_config"
    private const val KEY_SKIPPED = "update_skipped_android"
    private const val KEY_SKIPPED_AT = "update_skipped_android_at"
    private const val CONNECT_TIMEOUT = 15_000
    private const val READ_TIMEOUT = 15_000
    private const val TOTAL_TIMEOUT = 5 * 60 * 1000L
    private const val SKIP_WINDOW = 24 * 60 * 60 * 1000L   // 点「稍后」24 小时后重新提醒

    fun check(ctx: Context, currentVersion: String, manual: Boolean = false) {
        Thread({
            try {
                val base = ApiStore.effective(ctx)
                val conn = (URL("$base/site-config").openConnection() as HttpURLConnection)
                conn.connectTimeout = 6000
                conn.readTimeout = 8000
                val text = try {
                    conn.inputStream.bufferedReader().use { it.readText() }
                } finally {
                    conn.disconnect()
                }
                val site = JSONObject(text).optJSONObject("site") ?: JSONObject()
                val latest = site.optString("android_version").trim()
                val apk = site.optString("apk").trim()
                if (latest.isBlank() || apk.isBlank()) {
                    if (manual) toast(ctx, "官网还没有提供安卓版本信息")
                    return@Thread
                }
                if (!isNewer(latest, currentVersion)) {
                    if (manual) toast(ctx, "已是最新版本 v$currentVersion")
                    return@Thread
                }

                val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                val skipped = prefs.getString(KEY_SKIPPED, "") ?: ""
                val skippedAt = prefs.getLong(KEY_SKIPPED_AT, 0L)
                val skipExpired = System.currentTimeMillis() - skippedAt > SKIP_WINDOW
                if (!manual && skipped == latest && !skipExpired) return@Thread

                val activity = ctx as? Activity
                if (activity == null) {
                    if (manual) toast(ctx, "发现新版本 v$latest，请打开 App 更新")
                    return@Thread
                }
                activity.runOnUiThread { show(ctx, currentVersion, latest, apk) }
            } catch (e: Exception) {
                // 自动检查失败时静默跳过；手动检查时把原因告诉用户
                if (manual) toast(ctx, "检查更新失败：${e.message ?: e.javaClass.simpleName}")
            }
        }, "update-check").apply { isDaemon = true; start() }
    }

    private fun toast(ctx: Context, text: String) {
        Handler(Looper.getMainLooper()).post {
            try {
                Toast.makeText(ctx, text, Toast.LENGTH_LONG).show()
            } catch (_: Throwable) {
            }
        }
    }

    private fun isNewer(latest: String, current: String): Boolean {
        val a = latest.split(".").map { it.toIntOrNull() ?: 0 }
        val b = current.split(".").map { it.toIntOrNull() ?: 0 }
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0 }
            val y = b.getOrElse(i) { 0 }
            if (x != y) return x > y
        }
        return false
    }

    private fun show(ctx: Context, current: String, latest: String, apk: String) {
        try {
            AlertDialog.Builder(ctx)
                .setTitle("发现新版本 v$latest")
                .setMessage("当前版本 v$current，最新版本 v$latest。\n" +
                        "下载完成后可直接安装，数据不会丢失。")
                .setPositiveButton("立即下载") { _, _ -> download(ctx, latest, apk) }
                .setNeutralButton("前往官网") { _, _ -> openUrl(ctx, ApiStore.base(ctx)) }
                .setNegativeButton("稍后") { _, _ ->
                    ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                        .putString(KEY_SKIPPED, latest)
                        .putLong(KEY_SKIPPED_AT, System.currentTimeMillis())
                        .apply()
                }
                .show()
        } catch (_: Throwable) {
        }
    }

    /** App 内下载 APK：显示进度条，超时/失败提示“自动更新失败”。 */
    private fun download(ctx: Context, latest: String, apkUrl: String) {
        val density = ctx.resources.displayMetrics.density
        val pad = (20 * density).toInt()
        val label = TextView(ctx).apply {
            text = "正在连接下载服务器…"
            textSize = 14f
            setPadding(0, 0, 0, (10 * density).toInt())
        }
        val bar = ProgressBar(ctx, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
            max = 100
        }
        val layout = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
            addView(label)
            addView(bar, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        val cancelled = AtomicBoolean(false)
        val dialog = AlertDialog.Builder(ctx)
            .setTitle("正在下载 v$latest")
            .setView(layout)
            .setNegativeButton("取消") { _, _ -> cancelled.set(true) }
            .setCancelable(false)
            .create()
        dialog.show()

        val handler = Handler(Looper.getMainLooper())
        Thread({
            var conn: HttpURLConnection? = null
            val dir = File(ctx.getExternalFilesDir(null) ?: ctx.cacheDir, "update")
            val dest = File(dir, "ClassSchedule_Android_$latest.apk")
            val tmp = File(dir, dest.name + ".part")
            try {
                dir.mkdirs()
                // 上次已下载完整文件时直接安装，避免重复下载
                if (dest.exists() && dest.length() > 0) {
                    handler.post {
                        dialog.dismiss()
                        install(ctx, dest, latest, apkUrl)
                    }
                    return@Thread
                }
                tmp.delete()
                conn = (URL(apkUrl).openConnection() as HttpURLConnection).apply {
                    connectTimeout = CONNECT_TIMEOUT
                    readTimeout = READ_TIMEOUT
                    instanceFollowRedirects = true
                }
                val total = conn.contentLengthLong
                var done = 0L
                val deadline = System.currentTimeMillis() + TOTAL_TIMEOUT
                conn.inputStream.use { input ->
                    FileOutputStream(tmp).use { out ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            if (cancelled.get()) throw InterruptedException("已取消下载")
                            if (System.currentTimeMillis() > deadline) {
                                throw SocketTimeoutException("超过 5 分钟仍未下载完成")
                            }
                            val n = input.read(buf)
                            if (n < 0) break
                            out.write(buf, 0, n)
                            done += n
                            val at = done
                            handler.post { updateProgress(bar, label, at, total) }
                        }
                    }
                }
                if (total > 0 && done != total) throw IOException("下载不完整")
                dest.delete()
                if (!tmp.renameTo(dest)) throw IOException("保存安装包失败")
                handler.post {
                    dialog.dismiss()
                    install(ctx, dest, latest, apkUrl)
                }
            } catch (e: Exception) {
                tmp.delete()
                handler.post {
                    dialog.dismiss()
                    if (!cancelled.get()) showFailure(ctx, latest, apkUrl, e)
                }
            } finally {
                conn?.disconnect()
            }
        }, "apk-download").apply { isDaemon = true; start() }
    }

    private fun updateProgress(bar: ProgressBar, label: TextView, done: Long, total: Long) {
        try {
            if (total > 0) {
                if (bar.isIndeterminate) bar.isIndeterminate = false
                val pct = (done * 100 / total).toInt().coerceIn(0, 100)
                bar.progress = pct
                label.text = String.format(
                    "%.1f / %.1f MB（%d%%）",
                    done / 1048576.0, total / 1048576.0, pct)
            } else {
                label.text = String.format("已下载 %.1f MB", done / 1048576.0)
            }
        } catch (_: Throwable) {
        }
    }

    private fun install(ctx: Context, file: File, latest: String, apkUrl: String) {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
                !ctx.packageManager.canRequestPackageInstalls()) {
                AlertDialog.Builder(ctx)
                    .setTitle("需要安装权限")
                    .setMessage("请允许本应用安装未知来源应用，返回后重新点「立即下载」即可。")
                    .setPositiveButton("去设置") { _, _ ->
                        try {
                            ctx.startActivity(
                                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:${ctx.packageName}"))
                                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        } catch (_: Exception) {
                        }
                    }
                    .setNegativeButton("取消", null)
                    .show()
                return
            }
            val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.fileprovider", file)
            ctx.startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            })
        } catch (e: Exception) {
            showFailure(ctx, latest, apkUrl, e)
        }
    }

    private fun showFailure(ctx: Context, latest: String, apkUrl: String, e: Exception) {
        val msg = if (e is SocketTimeoutException) {
            "下载超时，请检查网络后重试。"
        } else {
            "下载失败：${e.message ?: "网络异常"}"
        }
        try {
            AlertDialog.Builder(ctx)
                .setTitle("自动更新失败")
                .setMessage(msg)
                .setPositiveButton("重试") { _, _ -> download(ctx, latest, apkUrl) }
                .setNeutralButton("前往官网") { _, _ -> openUrl(ctx, ApiStore.base(ctx)) }
                .setNegativeButton("稍后", null)
                .show()
        } catch (_: Throwable) {
        }
    }

    private fun openUrl(ctx: Context, url: String) {
        try {
            ctx.startActivity(
                Intent(Intent.ACTION_VIEW, Uri.parse(url))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        } catch (_: Exception) {
        }
    }
}
