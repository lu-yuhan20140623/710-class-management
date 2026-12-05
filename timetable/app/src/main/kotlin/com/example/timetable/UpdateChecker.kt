package com.example.timetable

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.net.Uri
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * 手机端自动更新检查：读取官网 /site-config 里的安卓版本号，
 * 发现新版本就提示用户前往官网下载，并直接给出 APK 下载超链接。
 * 只提示，不自动安装（避免未知来源安装权限问题）。
 */
object UpdateChecker {
    private const val PREFS = "lan_config"
    private const val KEY_SKIPPED = "update_skipped_android"

    fun check(ctx: Context, currentVersion: String) {
        Thread({
            try {
                val base = ApiStore.base(ctx)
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
                if (latest.isBlank() || apk.isBlank()) return@Thread

                val skipped = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                    .getString(KEY_SKIPPED, "") ?: ""
                if (!isNewer(latest, currentVersion) || skipped == latest) return@Thread

                val activity = ctx as? Activity ?: return@Thread
                activity.runOnUiThread { show(ctx, currentVersion, latest, apk) }
            } catch (_: Exception) {
                // 官网不可达时静默跳过，不影响正常使用
            }
        }, "update-check").apply { isDaemon = true; start() }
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
                        "前往官网下载安装包即可更新，数据不会丢失。")
                .setPositiveButton("立即下载") { _, _ -> openUrl(ctx, apk) }
                .setNeutralButton("前往官网") { _, _ -> openUrl(ctx, ApiStore.base(ctx)) }
                .setNegativeButton("稍后") { _, _ ->
                    ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                        .putString(KEY_SKIPPED, latest).apply()
                }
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
