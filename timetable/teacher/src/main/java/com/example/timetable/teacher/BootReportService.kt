package com.example.timetable.teacher

import android.content.Context
import android.content.Intent
import java.time.LocalDate

/** 开机统计：每天首次开机展示前一工作日卫生扣分，跨周再展示上周小组积分。 */
object BootReportService {
    private const val PREFS = "teacher_boot_report"
    private const val KEY_LAST_DATE = "last_date"
    private const val KEY_LAST_BOOT = "last_boot_date"

    fun maybeShow(context: Context) {
        val today = LocalDate.now().toString()
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (prefs.getString(KEY_LAST_DATE, "") == today) return
        val lastBoot = prefs.getString(KEY_LAST_BOOT, "").orEmpty()
        prefs.edit()
            .putString(KEY_LAST_DATE, today)
            .putString(KEY_LAST_BOOT, today)
            .apply()
        val previous = runCatching { LocalDate.parse(lastBoot) }.getOrNull() ?: return
        if (previous.toString() == today) return
        val now = LocalDate.now()
        val thisMonday = now.minusDays((now.dayOfWeek.value - 1).toLong())
        runCatching {
            context.startActivity(
                Intent(context, BootReportActivity::class.java)
                    .putExtra("day", previous.toString())
                    .putExtra("points", previous < thisMonday)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }
    }
}
