package com.example.timetable.teacher

import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView

/** 可拖动课表浮窗：显示当前/下一节课与倒计时。 */
object ScheduleOverlay {
    private var windowManager: WindowManager? = null
    private var rootView: View? = null
    private var title: TextView? = null
    private var count: TextView? = null
    private var params: WindowManager.LayoutParams? = null

    fun isShowing(): Boolean = rootView != null

    fun show(context: Context) {
        if (!SystemBall.canDraw(context) || rootView != null) return
        val density = context.resources.displayMetrics.density
        val width = (300 * density).toInt()
        val titleView = context.wText("课程表", 16, W_ACCENT, true)
        val countView = context.wText("--:--", 24, W_WARN, true)
        val close = context.wButton("×") { hide() }.apply { layoutParams = LinearLayout.LayoutParams(80, 80) }
        val bar = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(titleView, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(close)
        }
        val view = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.argb(235, 0x2A, 0x2A, 0x3A))
            setPadding(context.wdp(12), context.wdp(8), context.wdp(8), context.wdp(12))
            addView(bar)
            addView(countView)
        }
        val lp = WindowManager.LayoutParams(
            width, WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = (140 * density).toInt()
            y = (120 * density).toInt()
        }
        var downX = 0f; var downY = 0f; var startX = 0; var startY = 0
        view.setOnTouchListener { _, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    downX = event.rawX; downY = event.rawY
                    startX = lp.x; startY = lp.y
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    lp.x = startX + (event.rawX - downX).toInt()
                    lp.y = startY + (event.rawY - downY).toInt()
                    runCatching { windowManager?.updateViewLayout(view, lp) }
                    true
                }
                else -> true
            }
        }
        val manager = context.getSystemService(Context.WINDOW_SERVICE) as? WindowManager ?: return
        runCatching {
            manager.addView(view, lp)
            windowManager = manager
            rootView = view
            title = titleView
            count = countView
            params = lp
        }
    }

    fun hide() {
        rootView?.let { runCatching { windowManager?.removeViewImmediate(it) } }
        rootView = null; title = null; count = null; params = null; windowManager = null
    }

    fun toggle(context: Context) = if (isShowing()) hide() else show(context)

    fun update(info: Map<*, *>) {
        val t = title ?: return
        val c = count ?: return
        t.text = when (info.str("state")) {
            "in_class" -> "正在：${info.str("current_subject")}"
            "disabled" -> "暂停提醒 · ${info.str("disabled_note")}"
            "weekend" -> "周末"
            else -> "下一节：${info.str("next_subject")}"
        }
        c.text = when (info.str("state")) {
            "in_class" -> {
                val sec = info.num("seconds_to_current_end")
                "距下课 %02d:%02d".format(sec / 60, sec % 60)
            }
            "disabled", "weekend" -> "--:--"
            else -> {
                val sec = info.num("seconds_to_next")
                "距上课 %02d:%02d".format(sec / 60, sec % 60)
            }
        }
    }
}
