package com.example.timetable.desktop

import java.awt.BorderLayout
import javax.swing.JOptionPane
import javax.swing.JPanel
import javax.swing.JScrollPane
import javax.swing.JTable
import javax.swing.JTextArea
import javax.swing.ListSelectionModel
import javax.swing.table.AbstractTableModel

/**
 * 插件中心（对齐 Python view/plugin_center.py 的管理页）。
 * 插件清单与启停开关来自 C++ 核心（plugin.*）；插件本体的 Python 代码仍由
 * Python 端（Windows 端）加载运行，桌面 Kotlin 端提供查看与启停管理。
 */
class PluginPanel : JPanel(BorderLayout()) {
    private val model = PluginTableModel()
    private val table = Theme.table(model)
    private val summaryArea = JTextArea().apply {
        isEditable = false
        font = Theme.FONT_SMALL
        lineWrap = true
        wrapStyleWord = true
        background = Theme.BG_PANEL
        foreground = Theme.FG_TEXT
    }

    init {
        background = Theme.BG_MAIN
        border = javax.swing.BorderFactory.createEmptyBorder(12, 12, 12, 12)
        table.setSelectionMode(ListSelectionModel.SINGLE_SELECTION)

        val top = Theme.titled("插件（清单与开关与 Python 端共用）").apply {
            layout = BorderLayout()
            add(JScrollPane(table), BorderLayout.CENTER)
            add(JPanel().apply {
                background = Theme.BG_PANEL
                add(Theme.button("启用") { setPluginEnabled(true) })
                add(Theme.button("禁用") { setPluginEnabled(false) })
                add(Theme.button("刷新") { refresh() })
            }, BorderLayout.SOUTH)
        }
        val bottom = Theme.titled("插件汇总").apply {
            layout = BorderLayout()
            add(JScrollPane(summaryArea), BorderLayout.CENTER)
        }
        val split = javax.swing.JSplitPane(javax.swing.JSplitPane.VERTICAL_SPLIT, top, bottom).apply {
            resizeWeight = 0.62
            dividerSize = 8
            background = Theme.BG_MAIN
        }
        add(split, BorderLayout.CENTER)
        refresh()
    }

    fun refresh() {
        model.reload(
            runCatching {
                NativeCore.call("plugin.plugin_infos", linkedMapOf("app_version" to "")).asList().map { it.asMap() }
            }.getOrDefault(emptyList()),
        )
        summaryArea.text = runCatching {
            NativeCore.call("plugin.plugin_summary", linkedMapOf("app_version" to "")).toString()
        }.getOrDefault("读取插件清单失败：核心调用异常")
        summaryArea.caretPosition = 0
    }

    private fun setPluginEnabled(enabled: Boolean) {
        val row = table.selectedRow
        val info = model.rows.getOrNull(row)
        val pluginId = info?.str("id").orEmpty()
        if (pluginId.isBlank()) {
            JOptionPane.showMessageDialog(this, "请先选中一个插件", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val ok = runCatching {
            NativeCore.call(
                "plugin.set_plugin_enabled",
                linkedMapOf("plugin_id" to pluginId, "enabled" to enabled),
            ) == true
        }.getOrDefault(false)
        if (!ok) {
            JOptionPane.showMessageDialog(this, "写入插件开关失败", "错误", JOptionPane.ERROR_MESSAGE)
        }
        refresh()
    }

    private class PluginTableModel : AbstractTableModel() {
        val rows: MutableList<Map<String, Any?>> = mutableListOf()

        fun reload(list: List<Map<String, Any?>>) {
            rows.clear()
            rows.addAll(list)
            fireTableDataChanged()
        }

        override fun getRowCount(): Int = rows.size
        override fun getColumnCount(): Int = 5
        override fun getColumnName(column: Int): String = when (column) {
            0 -> "插件"
            1 -> "版本"
            2 -> "说明"
            3 -> "状态"
            4 -> "入口"
            else -> ""
        }

        override fun getValueAt(rowIndex: Int, columnIndex: Int): Any {
            val info = rows.getOrNull(rowIndex) ?: return ""
            return when (columnIndex) {
                0 -> "${info.str("name")}（${info.str("id")}）"
                1 -> info.str("version").ifBlank { "—" }
                2 -> info.str("description").replace("\n", " ")
                3 -> when {
                    info.flag("ok") -> "运行中"
                    info.flag("enabled") -> "启用但异常"
                    else -> "已禁用"
                }
                4 -> if (info.flag("has_entry")) "有" else "无"
                else -> ""
            }
        }
    }
}
