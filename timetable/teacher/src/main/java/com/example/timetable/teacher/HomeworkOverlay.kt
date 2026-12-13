package com.example.timetable.teacher

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime

/** 今日作业展示：后台服务在晚辅时段拉起全屏 Activity，也可从「作业」页手动打开。 */
object HomeworkOverlay {
    private const val PREFS = "homework_overlay"
    private const val KEY_SHOWN = "shown_key"
    private val EVENING_START: LocalTime = LocalTime.of(17, 10)
    private val EVENING_END: LocalTime = LocalTime.of(18, 10)

    /** 由 TeacherService 每 30 秒调用，不依赖 GUI 是否已经打开。 */
    fun maybeAutoShow(context: Context) {
        val now = LocalDateTime.now()
        if (now.dayOfWeek.value > 5) return
        val time = now.toLocalTime()
        val phase = when {
            time >= EVENING_START && time < EVENING_END -> "start"
            time >= EVENING_END -> "end"
            else -> return
        }
        val items = HomeworkService.todayItems()
        if (items.isEmpty()) return
        val day = now.toLocalDate().toString()
        val digest = items.joinToString("|") { "${it.id}|${it.content}|${it.images.size}" }
        val key = "$day-$phase-$digest"
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val last = prefs.getString(KEY_SHOWN, "").orEmpty()
        // 晚辅开始时弹过、且作业没有新增，结束时不再重复弹
        if (last == key || (phase == "end" && last == "$day-start-$digest")) return
        prefs.edit().putString(KEY_SHOWN, key).apply()
        show(context)
    }

    fun show(context: Context) {
        runCatching {
            context.startActivity(
                Intent(context, HomeworkActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }
    }

    fun buildView(context: Context): View {
        val density = context.resources.displayMetrics.density
        val pad = (20 * density).toInt()
        val items = HomeworkService.todayItems()
        val body = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.rgb(0x1E, 0x1E, 0x2E))
            setPadding(pad, pad, pad, pad)
        }
        body.addView(context.wText(
            if (items.isEmpty()) "今日作业 · 暂无作业"
            else "今日作业 · ${LocalDate.now()} · 共 ${items.size} 项",
            22, W_ACCENT, true,
        ).apply { setPadding(0, 0, 0, pad) })
        items.forEach { item ->
            val card = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(W_PANEL)
                setPadding(pad / 2, pad / 2, pad / 2, pad / 2)
                (layoutParams as? LinearLayout.LayoutParams)?.setMargins(0, 0, 0, pad / 2)
            }
            card.addView(context.wText(item.subject, 18, W_ACCENT, true))
            if (item.content.isNotBlank()) {
                card.addView(context.wText(item.content, 16, W_TEXT).apply {
                    setPadding(0, pad / 3, 0, pad / 4)
                })
            }
            item.images.forEach { rel ->
                val path = HomeworkService.imagePath(rel) ?: return@forEach
                val bitmap = runCatching { BitmapFactory.decodeFile(path.absolutePath) }.getOrNull() ?: return@forEach
                val maxSide = (500 * density).toInt()
                val scale = minOf(1f, maxSide.toFloat() / maxOf(bitmap.width, bitmap.height))
                val scaled = if (scale < 1f) {
                    Bitmap.createScaledBitmap(bitmap, (bitmap.width * scale).toInt(), (bitmap.height * scale).toInt(), true)
                } else bitmap
                card.addView(ImageView(context).apply {
                    setImageBitmap(scaled)
                    adjustViewBounds = true
                    maxHeight = maxSide
                    scaleType = ImageView.ScaleType.FIT_START
                }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    gravity = Gravity.START
                    topMargin = pad / 4
                })
            }
            body.addView(card, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        body.addView(Button(context).apply {
            text = "关闭"
            setBackgroundColor(W_CELL)
            setTextColor(W_TEXT)
            setOnClickListener { (context as? HomeworkActivity)?.finish() }
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            topMargin = pad
        })
        return ScrollView(context).apply { addView(body) }
    }
}
