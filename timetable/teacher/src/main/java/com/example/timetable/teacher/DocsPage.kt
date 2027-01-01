package com.example.timetable.teacher

import android.content.Context

/** 内置文档：替代官网 HTML 文档，说明两端协议边界与一体机端能力。 */
class DocsPage(context: Context) : ParityPage(context) {
    init {
        body.addView(context.wSection("一体机端定位").apply {
            addView(context.wText(
                "安卓一体机端 = 教师端完整业务功能。Windows 的插件框架、后台服务、悬浮球/浮窗、更新体系、多入口已移植。\n" +
                    "cloud_relay.py / relay / server / 官网 HTML 属于部署侧，继续留在 Python 仓库，Android 只通过协议对接。",
                13, W_TEXT,
            ))
        })
        body.addView(context.wSection("局域网协议（端口 8765）").apply {
            addView(context.wText(
                "GET /api/ping        健康检查\n" +
                    "GET /api/snapshot   完整数据快照\n" +
                    "GET /api/state      当前课节状态\n" +
                    "GET /api/schedule   本周课表\n" +
                    "GET /api/scores     小组与学生积分\n" +
                    "GET /api/hygiene    卫生扣分\n" +
                    "GET /api/events     SSE 实时推送\n\n" +
                    "手机 App 与一体机端只在这些接口上保持一致，实现各自独立。",
                13, W_TEXT,
            ))
        })
        body.addView(context.wSection("云端协议").apply {
            addView(context.wText(
                "POST /api/register\n" +
                    "GET  /api/pc/{id}/phones\n" +
                    "PUT  /api/pc/{id}/snapshot/{phoneId}\n" +
                    "GET  /api/pc/{id}/actions\n" +
                    "DELETE /api/pc/{id}/actions/{actionId}\n" +
                    "POST /api/bind\n\n" +
                    "加密沿用 DH group 14 + AES-256-GCM，AAD = class-schedule-relay-v1。",
                13, W_TEXT,
            ))
        })
        body.addView(context.wSection("插件 API v1").apply {
            addView(context.wText(
                "插件 APK / DEX 放在应用私有目录 plugins/，入口类固定为 com.example.timetable.plugin.Entry，实现 TeacherPlugin。\n" +
                    "插件页支持从文件、网址或官网插件市场安装；.zip 内需含 .apk / .dex，Windows Python 插件不能在 Android 运行。\n" +
                    "ctx.ui.addMainMenu / addScoreMenu、ctx.ball.addMenu、ctx.events.on/emit、ctx.data、ctx.settings。\n" +
                    "示例插件源码：timetable/sample-plugin，已作为内置插件安装，也可从官网插件市场下载。",
                13, W_TEXT,
            ))
        })
        body.addView(context.wSection("身份与密钥").apply {
            addView(context.wText(
                "教师默认 710；学生默认学号；值日生专用密钥写在 roles.json。\n" +
                    "密钥算法 SHA256(密钥 + salt)。忘记密钥需教师绑定手机号，经手机端确认后生效。",
                13, W_TEXT,
            ))
        })
    }
}
