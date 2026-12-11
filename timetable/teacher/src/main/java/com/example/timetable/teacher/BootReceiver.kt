package com.example.timetable.teacher

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** 开机自启：直接拉起常驻服务，更新检查 / 作业弹窗 / 开机统计都在服务里做。 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val action = intent.action ?: return
        if (action == Intent.ACTION_BOOT_COMPLETED ||
            action == "android.intent.action.QUICKBOOT_POWERON" ||
            action == "com.htc.intent.action.QUICKBOOT_POWERON"
        ) {
            TeacherService.start(context.applicationContext)
        }
    }
}
