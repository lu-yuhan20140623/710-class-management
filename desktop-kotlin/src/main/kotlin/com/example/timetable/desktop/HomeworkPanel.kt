package com.example.timetable.desktop

import java.awt.BorderLayout
import java.awt.Desktop
import java.nio.file.Paths
import javax.swing.JComboBox
import javax.swing.JLabel
import javax.swing.JOptionPane
import javax.swing.JPanel
import javax.swing.JScrollPane
import javax.swing.JTable
import javax.swing.table.AbstractTableModel

/**
 * 作业展示（对齐 Python win/homework_overlay.py 的只读语义：作业由手机 / 网页端布置，电脑端只展示）。
 * 数据来自核心 store.homework.*，一条作业：id/date/class_name/subject/content/images/source/author/created_at。
 */
class HomeworkPanel : JPanel(BorderLayout()) {
    private val rangeCombo = JComboBox(arrayOf("今天的作业", "近 7 天", "全部"))
    private val summaryLabel = Theme.label("正在读取作业…", Theme.FG_DIM, Theme.FONT_SMALL)
    private val model = HomeworkTableModel()
    private val table = Theme.table(model)

    init {
        background = Theme.BG_MAIN
        border = javax.swing.BorderFactory.createEmptyBorder(12, 12, 12, 12)

        val top = JPanel().apply { background = Theme.BG_PANEL }
        top.add(rangeCombo)
        top.add(Theme.button("刷新") { refresh() })
        rangeCombo.addActionListener { refresh() }

        val titled = Theme.titled("作业（手机 / 网页端布置，电脑端只读展示）").apply {
            layout = BorderLayout()
            add(JScrollPane(table), BorderLayout.CENTER)
            add(JPanel().apply {
                background = Theme.BG_PANEL
                add(summaryLabel)
                add(Theme.button("打开选中图片") { openSelectedImages() })
            }, BorderLayout.SOUTH)
        }

        table.setDefaultRenderer(Object::class.java, Theme.centerRenderer())
        add(top, BorderLayout.NORTH)
        add(titled, BorderLayout.CENTER)
        refresh()
    }

    private fun items(): List<Map<String, Any?>> = when (rangeCombo.selectedIndex) {
        0 -> callItems("store.homework.today_items")
        1 -> callItems("store.homework.recent_items", linkedMapOf("days" to 7))
        else -> callItems("store.homework.items_for", linkedMapOf("day" to ""))
    }

    private fun callItems(action: String, args: Map<String, Any?> = emptyMap()): List<Map<String, Any?>> =
        runCatching { NativeCore.call(action, args).asList().map { it.asMap() } }.getOrDefault(emptyList())

    fun refresh() {
        model.reload(items())
        summaryLabel.text = "共 ${model.rowCount} 条作业 · 选中一行可查看图片"
    }

    private fun openSelectedImages() {
        val index = table.selectedRow
        if (index < 0) {
            JOptionPane.showMessageDialog(this, "请先选择一条作业", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val images = model.rows.getOrNull(index)?.asMap()?.get("images").asList()
        if (images.isEmpty()) {
            JOptionPane.showMessageDialog(this, "该条作业没有图片", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val desktop = if (Desktop.isDesktopSupported()) Desktop.getDesktop() else null
        var opened = 0
        images.mapNotNull { it?.toString() }.forEach { rel ->
            runCatching {
                val path = NativeCore.call("store.homework.image_path", linkedMapOf("rel" to rel))?.toString()
                if (!path.isNullOrBlank() && desktop != null && Desktop.getDesktop().isSupported(Desktop.Action.OPEN)) {
                    desktop.open(Paths.get(path).toFile())
                    opened++
                }
            }
        }
        if (opened == 0) {
            JOptionPane.showMessageDialog(this, "图片文件不存在或无法打开", "提示", JOptionPane.WARNING_MESSAGE)
        }
    }

    private class HomeworkTableModel : AbstractTableModel {
        val rows: MutableList<Map<String, Any?>> = mutableListOf()

        constructor() : super()

        fun reload(list: List<Map<String, Any?>>) {
            rows.clear()
            rows.addAll(list)
            fireTableDataChanged()
        }

        override fun getRowCount(): Int = rows.size
        override fun getColumnCount(): Int = 6
        override fun getColumnName(column: Int): String = when (column) {
            0 -> "日期"
            1 -> "科目"
            2 -> "内容"
            3 -> "图片"
            4 -> "来源"
            5 -> "布置人"
            else -> ""
        }

        override fun getValueAt(rowIndex: Int, columnIndex: Int): Any {
            val item = rows.getOrNull(rowIndex) ?: return ""
            return when (columnIndex) {
                0 -> item.str("date")
                1 -> item.str("subject")
                2 -> item.str("content").replace("\n", " ")
                3 -> item["images"].asList().size.toString() + " 张"
                4 -> when (item.str("source")) {
                    "phone" -> "手机"
                    "web" -> "网页"
                    else -> item.str("source").ifBlank { "—" }
                }
                5 -> item.str("author").ifBlank { "—" }
                else -> ""
            }
        }
    }
}
