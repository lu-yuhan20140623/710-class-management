package com.example.timetable.desktop

import java.awt.BorderLayout
import java.awt.Color
import java.awt.Dimension
import java.awt.Font
import java.awt.Graphics
import java.awt.Graphics2D
import java.awt.GridLayout
import java.awt.RenderingHints
import javax.swing.BorderFactory
import javax.swing.DefaultComboBoxModel
import javax.swing.DefaultListModel
import javax.swing.JComboBox
import javax.swing.JLabel
import javax.swing.JList
import javax.swing.JOptionPane
import javax.swing.JPanel
import javax.swing.JScrollPane
import javax.swing.JSpinner
import javax.swing.JTable
import javax.swing.JTextField
import javax.swing.ListSelectionModel
import javax.swing.SpinnerNumberModel
import javax.swing.SwingUtilities
import javax.swing.table.DefaultTableModel
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

class HygienePanel : JPanel(BorderLayout()) {
    private val classCombo = JComboBox<String>()
    private val studentModel = DefaultListModel<String>()
    private val studentList = JList(studentModel)
    private val reasonCombo = JComboBox<String>()
    private val scoreSpinner = JSpinner(SpinnerNumberModel(1, 1, 100, 1))
    private val noteField = JTextField(14)
    private val byField = JTextField("值日生", 10)
    private val recordModel = DefaultTableModel(arrayOf("时间", "小组", "姓名", "原因", "扣分", "操作人"), 0)
    private val recordTable = Theme.table(recordModel)
    private val barChart = BarChartPanel("暂无扣分记录")
    private val pieChart = PieChartPanel("暂无扣分记录")
    private var currentClass = DataStore.className()
    private var rows: List<HygieneRow> = emptyList()

    init {
        background = Theme.BG_MAIN
        border = BorderFactory.createEmptyBorder(12, 12, 12, 12)

        val top = JPanel().apply {
            background = Theme.BG_MAIN
            add(JLabel("班级"))
            add(classCombo.apply { font = Theme.FONT; preferredSize = Dimension(180, 32) })
            add(JLabel("  扣分原因"))
            add(reasonCombo.apply { font = Theme.FONT; preferredSize = Dimension(190, 32); isEditable = true })
            add(JLabel("  分值"))
            add(scoreSpinner.apply { font = Theme.FONT; preferredSize = Dimension(70, 32) })
            add(JLabel("  备注"))
            add(noteField.apply { font = Theme.FONT })
            add(JLabel("  操作人"))
            add(byField.apply { font = Theme.FONT })
            add(Theme.button("记扣分") { addRecord() })
        }
        add(top, BorderLayout.NORTH)

        val left = Theme.titled("选择学生（可多选）").apply {
            layout = BorderLayout()
            add(JScrollPane(studentList.apply {
                font = Theme.FONT
                selectionMode = ListSelectionModel.MULTIPLE_INTERVAL_SELECTION
                visibleRowCount = 18
            }), BorderLayout.CENTER)
        }

        val charts = JPanel(GridLayout(1, 2, 10, 10)).apply {
            background = Theme.BG_MAIN
            add(Theme.titled("小组扣分").apply { layout = BorderLayout(); add(barChart, BorderLayout.CENTER) })
            add(Theme.titled("原因分布").apply { layout = BorderLayout(); add(pieChart, BorderLayout.CENTER) })
        }

        val middle = javax.swing.JSplitPane(javax.swing.JSplitPane.HORIZONTAL_SPLIT, left, charts).apply {
            resizeWeight = 0.28
            dividerSize = 8
            background = Theme.BG_MAIN
        }

        val bottom = Theme.titled("扣分明细").apply {
            layout = BorderLayout()
            add(JScrollPane(recordTable), BorderLayout.CENTER)
            val bar = JPanel().apply {
                background = Theme.BG_PANEL
                add(Theme.button("撤销选中") { revoke() })
                add(Theme.button("刷新") { refresh() })
            }
            add(bar, BorderLayout.SOUTH)
        }
        val split = javax.swing.JSplitPane(javax.swing.JSplitPane.VERTICAL_SPLIT, middle, bottom).apply {
            resizeWeight = 0.55
            dividerSize = 8
            background = Theme.BG_MAIN
        }
        add(split, BorderLayout.CENTER)

        recordTable.setSelectionMode(ListSelectionModel.SINGLE_SELECTION)
        classCombo.addActionListener {
            currentClass = classCombo.selectedItem?.toString() ?: currentClass
            refresh()
        }
        refresh()
    }

    fun refresh() {
        val classes = allClasses()
        classCombo.model = DefaultComboBoxModel<String>(classes.toTypedArray())
        if (currentClass !in classes && classes.isNotEmpty()) currentClass = classes.first()
        classCombo.selectedItem = currentClass

        val students = ScoreService.studentRows(currentClass)
        studentModel.clear()
        students.forEach { studentModel.addElement("${studentModel.size() + 1}. ${studentModelLabel(it)}") }
        studentList.selectedIndices = intArrayOf()
        studentList.putClientProperty("students", students)

        reasonCombo.model = DefaultComboBoxModel<String>(HygieneService.reasons(currentClass).toTypedArray())
        if (reasonCombo.itemCount > 0) reasonCombo.selectedIndex = 0

        rows = HygieneService.records(currentClass)
        recordModel.setRowCount(0)
        rows.take(300).forEach { row ->
            recordModel.addRow(arrayOf<Any>(row.time, row.group, row.name, row.reason, row.score, row.by))
        }
        Theme.applyLongText(recordTable, listOf(3))
        barChart.data = HygieneService.groupRows(currentClass)
        pieChart.data = HygieneService.reasonRows(currentClass)
        barChart.repaint()
        pieChart.repaint()
    }

    private fun studentModelLabel(row: StudentRow) =
        "${row.sid}  ${row.name}  ${row.group}  ${row.total}分"

    private fun selectedStudentRows(): List<StudentRow> {
        @Suppress("UNCHECKED_CAST")
        val students = studentList.getClientProperty("students") as? List<StudentRow> ?: return emptyList()
        return studentList.selectedIndices.toList().mapNotNull { students.getOrNull(it) }
    }

    private fun addRecord() {
        val sids = selectedStudentRows().map { it.sid }
        if (sids.isEmpty()) {
            JOptionPane.showMessageDialog(this, "请先选择学生", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val reason = reasonCombo.selectedItem?.toString()?.trim().takeUnless { it.isNullOrBlank() } ?: "未填写原因"
        val score = (scoreSpinner.value as? Number)?.toInt() ?: 1
        val count = HygieneService.addRecord(
            currentClass, sids, reason, score, noteField.text.trim(), byField.text.trim().ifBlank { "未记录" },
        )
        if (count > 0) refresh()
    }

    private fun revoke() {
        val index = recordTable.selectedRow
        if (index < 0 || index >= rows.size) {
            JOptionPane.showMessageDialog(this, "请先选中一条扣分记录", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        if (HygieneService.revoke(currentClass, rows[index].recordIndex)) refresh()
    }

}
