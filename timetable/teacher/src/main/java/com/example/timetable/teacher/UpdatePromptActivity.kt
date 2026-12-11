package com.example.timetable.teacher

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle

/** 后台服务发现新版本时拉起的提示页，不依赖用户先打开 GUI。 */
class UpdatePromptActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val version = intent.getStringExtra("version").orEmpty()
        val url = intent.getStringExtra("url").orEmpty()
        val notes = intent.getStringExtra("notes").orEmpty()
        val info = UpdateInfo(version, url, notes)
        AlertDialog.Builder(this)
            .setTitle("发现新版本 v$version")
            .setMessage("当前版本 v${UpdateService.currentVersion()}\n$notes\n下载完成后可直接安装，数据不会丢失。")
            .setPositiveButton("立即下载") { _, _ ->
                UpdateService.downloadAndInstall(this, info)
                finish()
            }
            .setNeutralButton("前往官网") { _, _ ->
                runCatching {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://710-class-management.pages.dev")))
                }
                finish()
            }
            .setNegativeButton("稍后") { _, _ ->
                UpdateService.markSkipped(this, version)
                finish()
            }
            .setOnCancelListener { finish() }
            .show()
    }
}
