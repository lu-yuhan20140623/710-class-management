package com.example.timetable.desktop

import java.awt.Color
import java.awt.Dimension
import java.awt.Font
import java.awt.Graphics
import java.awt.Graphics2D
import java.awt.RenderingHints
import javax.swing.JPanel
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/** 横向条形图（自绘），原为 HygienePanel 内部类，抽取后供积分/卫生统计复用。 */
open class BarChartPanel(private val emptyText: String = "暂无记录") : JPanel() {
    var data: List<Pair<String, Int>> = emptyList()

    init {
        background = Theme.BG_PANEL
        preferredSize = Dimension(320, 220)
    }

    override fun paintComponent(g: Graphics) {
        super.paintComponent(g)
        val g2 = g as Graphics2D
        g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON)
        if (data.isEmpty()) {
            g2.color = Theme.FG_DIM
            g2.font = Theme.FONT
            g2.drawString(emptyText, 20, 40)
            return
        }
        val max = data.maxOf { it.second }.coerceAtLeast(1)
        val left = 110
        val right = width - 30
        val top = 24
        val rowHeight = (height - 40) / data.size.coerceAtLeast(1)
        val colors = listOf(Color(0xE06C75), Color(0xE5C07B), Color(0x98C379), Color(0x61AFEF), Color(0xC678DD))
        data.forEachIndexed { index, (name, value) ->
            val y = top + index * rowHeight
            g2.color = Theme.FG_TEXT
            g2.font = Theme.FONT_SMALL
            g2.drawString(name, 8, y + rowHeight / 2 + 5)
            val barWidth = ((right - left) * value / max).toInt().coerceAtLeast(2)
            g2.color = colors[index % colors.size]
            g2.fillRoundRect(left, y + 4, barWidth, (rowHeight - 10).coerceAtLeast(6), 8, 8)
            g2.color = Theme.FG_WARN
            g2.drawString(value.toString(), left + barWidth + 8, y + rowHeight / 2 + 5)
        }
    }
}

/** 环形饼图（自绘），原为 HygienePanel 内部类，抽取后供积分/卫生统计复用。 */
open class PieChartPanel(private val emptyText: String = "暂无记录") : JPanel() {
    var data: List<Pair<String, Int>> = emptyList()
    private val palette = listOf(
        Color(0xE06C75), Color(0xE5C07B), Color(0x98C379), Color(0x61AFEF),
        Color(0xC678DD), Color(0x56B6C2), Color(0xD19A66), Color(0xABB2BF),
    )

    init {
        background = Theme.BG_PANEL
        preferredSize = Dimension(320, 220)
    }

    override fun paintComponent(g: Graphics) {
        super.paintComponent(g)
        val g2 = g as Graphics2D
        g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON)
        if (data.isEmpty()) {
            g2.color = Theme.FG_DIM
            g2.font = Theme.FONT
            g2.drawString(emptyText, 20, 40)
            return
        }
        val total = data.sumOf { it.second }.coerceAtLeast(1)
        val cx = 92
        val cy = height / 2
        val radius = minOf(78, height / 2 - 16)
        var start = 0.0
        data.take(8).forEachIndexed { index, (name, value) ->
            val sweep = 360.0 * value / total
            g2.color = palette[index % palette.size]
            g2.fillArc(cx - radius, cy - radius, radius * 2, radius * 2, start.toInt(), sweep.toInt().coerceAtLeast(1))
            start += sweep
        }
        g2.color = Theme.BG_PANEL
        g2.fillOval(cx - radius / 2, cy - radius / 2, radius, radius)
        g2.color = Theme.FG_TEXT
        g2.font = Theme.FONT.deriveFont(Font.BOLD, 15f)
        val label = total.toString()
        g2.drawString(label, cx - g2.fontMetrics.stringWidth(label) / 2, cy + 5)

        g2.font = Theme.FONT_SMALL
        data.take(6).forEachIndexed { index, (name, value) ->
            val y = 28 + index * 22
            g2.color = palette[index % palette.size]
            g2.fillRoundRect(190, y - 10, 12, 12, 4, 4)
            g2.color = Theme.FG_TEXT
            val text = if (name.length > 10) name.take(9) + "…" else name
            g2.drawString("$text ($value)", 210, y)
        }
    }
}
