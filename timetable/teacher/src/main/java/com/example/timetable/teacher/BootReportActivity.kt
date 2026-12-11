package com.example.timetable.teacher

import android.app.Activity
import android.os.Bundle
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView

/** 开机统计页：前一工作日卫生扣分（跨周时附带小组积分），每天首次开机展示一次。 */
class BootReportActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        DataStore.context = applicationContext
        window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN)
        val day = intent.getStringExtra("day").orEmpty()
        val withPoints = intent.getBooleanExtra("points", false)
        val density = resources.displayMetrics.density
        val pad = (20 * density).toInt()

        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(android.graphics.Color.rgb(0x1E, 0x1E, 0x2E))
            setPadding(pad, pad, pad, pad)
        }
        body.addView(wText("开机统计 · 前一工作日 $day", 22, W_ACCENT, true).apply {
            setPadding(0, 0, 0, pad)
        })

        allClasses().forEach { cls ->
            val rows = HygieneService.records(cls).filter { it.date == day }
            val section = wSection("$cls · 卫生扣分")
            if (rows.isEmpty()) {
                section.addView(wText("当天没有卫生扣分记录", 14, W_DIM))
            } else {
                section.addView(wText("共 ${rows.size} 条 · 合计扣分 ${rows.sumOf { it.score }} 分", 15, W_WARN))
                rows.groupBy { it.group.ifBlank { "未分组" } }.forEach { (group, items) ->
                    section.addView(wText("$group：${items.sumOf { it.score }} 分（${items.size} 条）", 14, W_TEXT))
                }
                rows.groupBy { it.reason.ifBlank { "未填写" } }.forEach { (reason, items) ->
                    section.addView(wText("$reason × ${items.size}", 13, W_DIM))
                }
            }
            body.addView(section, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        }

        if (withPoints) {
            val section = wSection("上周小组积分")
            allClasses().forEach { cls ->
                val groups = ScoreService.groupRows(cls)
                if (groups.isEmpty()) {
                    section.addView(wText("$cls：暂无积分数据", 14, W_DIM))
                } else {
                    section.addView(wText(cls, 14, W_ACCENT, true))
                    groups.forEach { row ->
                        section.addView(wText("${row.name}：${row.total} 分", 14, W_TEXT))
                    }
                }
            }
            body.addView(section, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        }

        body.addView(Button(this).apply {
            text = "关闭"
            setBackgroundColor(W_CELL)
            setTextColor(W_TEXT)
            setOnClickListener { finish() }
        }, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = pad })

        setContentView(ScrollView(this).apply { addView(body) })
    }

    override fun onBackPressed() {
        finish()
    }
}
