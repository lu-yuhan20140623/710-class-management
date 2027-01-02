package com.example.timetable.desktop

import java.awt.BorderLayout
import java.awt.Dimension
import java.awt.GridBagConstraints
import java.awt.GridBagLayout
import java.awt.Insets
import javax.swing.BorderFactory
import javax.swing.JButton
import javax.swing.JComboBox
import javax.swing.JDialog
import javax.swing.JLabel
import javax.swing.JOptionPane
import javax.swing.JPanel
import javax.swing.JPasswordField
import javax.swing.JScrollPane
import javax.swing.JTabbedPane
import javax.swing.JTable
import javax.swing.JTextArea
import javax.swing.JTextField
import javax.swing.ListSelectionModel
import javax.swing.SwingUtilities
import javax.swing.table.AbstractTableModel

/** 值日生任命管理（对齐 Python win/entry.DutyAdminWindow）：新增任命 / 撤销 / 刷新。 */
class DutyAdminDialog(owner: java.awt.Frame) : JDialog(owner, "值日生任命", true) {
    private val model = DutyTableModel()
    private val table = Theme.table(model)
    private val roleField = JTextField(10)
    private val kindCombo = JComboBox(arrayOf("积分管理", "卫生管理"))
    private val keyField = JPasswordField(10)

    init {
        contentPane.layout = BorderLayout(10, 10)
        val listPanel = Theme.titled("当前任命").apply {
            layout = BorderLayout()
            add(JScrollPane(table), BorderLayout.CENTER)
            add(JPanel().apply {
                background = Theme.BG_PANEL
                add(Theme.button("撤销选中") { removeSelected() })
                add(Theme.button("刷新") { refresh() })
            }, BorderLayout.SOUTH)
        }
        val form = Theme.titled("新增任命").apply {
            layout = GridBagLayout()
            val sidField = JTextField(8)
            val nameField = JTextField(8)
            var row = 0
            fun addRow(label: String, comp: java.awt.Component) {
                add(JLabel(label), gbc(0, row))
                add(comp, gbc(1, row))
                row++
            }
            addRow("学号", sidField)
            addRow("姓名", nameField)
            addRow("职务", roleField)
            addRow("分管", kindCombo)
            addRow("专用密钥", keyField)
            add(JButton("任命").apply {
                font = Theme.FONT
                addActionListener {
                    addDuty(
                        sidField.text.trim(), nameField.text.trim(), roleField.text.trim(),
                        if (kindCombo.selectedIndex == 1) "hygiene" else "score",
                        String(keyField.password),
                    )
                }
            }, gbc(0, row, 2))
        }
        contentPane.add(listPanel, BorderLayout.CENTER)
        contentPane.add(form, BorderLayout.EAST)
        size = Dimension(760, 480)
        setLocationRelativeTo(owner)
        refresh()
    }

    private fun gbc(x: Int, y: Int, width: Int = 1) = GridBagConstraints().apply {
        gridx = x
        gridy = y
        gridwidth = width
        anchor = GridBagConstraints.WEST
        insets = Insets(5, 5, 5, 5)
    }

    private fun refresh() {
        model.reload(duties())
    }

    private fun duties(): List<Map<String, Any?>> = runCatching {
        NativeCore.call("core.roles.duties").asList().map { it.asMap() }
    }.getOrDefault(emptyList())

    private fun addDuty(sid: String, name: String, role: String, kind: String, key: String) {
        if (sid.isBlank() || name.isBlank() || role.isBlank()) {
            JOptionPane.showMessageDialog(this, "学号、姓名与职务不能为空", "提示", JOptionPane.WARNING_MESSAGE)
            return
        }
        val (ok, message) = pair(
            "core.roles.add_duty",
            linkedMapOf("sid" to sid, "name" to name, "role" to role, "kind" to kind, "key" to key),
        )
        JOptionPane.showMessageDialog(this, message, "任命", if (ok) JOptionPane.INFORMATION_MESSAGE else JOptionPane.WARNING_MESSAGE)
        refresh()
    }

    private fun removeSelected() {
        val row = table.selectedRow
        val duty = model.rows.getOrNull(row)
        val dutyId = duty?.str("id").orEmpty()
        if (dutyId.isBlank()) {
            JOptionPane.showMessageDialog(this, "请先选中一条任命", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val (ok, message) = pair("core.roles.remove_duty", linkedMapOf("duty_id" to dutyId))
        JOptionPane.showMessageDialog(this, message, "撤销任命", if (ok) JOptionPane.INFORMATION_MESSAGE else JOptionPane.WARNING_MESSAGE)
        refresh()
    }

    private fun pair(action: String, args: Map<String, Any?>): Pair<Boolean, String> {
        val value = runCatching { NativeCore.call(action, args) }
            .getOrElse { return false to (it.message ?: "核心调用失败") }
        return if (value is List<*> && value.size >= 2) (value[0] == true) to value[1].toString()
        else false to value.toString()
    }

    private class DutyTableModel : AbstractTableModel() {
        val rows: MutableList<Map<String, Any?>> = mutableListOf()

        fun reload(list: List<Map<String, Any?>>) {
            rows.clear()
            rows.addAll(list)
            fireTableDataChanged()
        }

        override fun getRowCount(): Int = rows.size
        override fun getColumnCount(): Int = 5
        override fun getColumnName(column: Int): String = when (column) {
            0 -> "学号"; 1 -> "姓名"; 2 -> "职务"; 3 -> "分管"; 4 -> "密钥"
            else -> ""
        }

        override fun getValueAt(rowIndex: Int, columnIndex: Int): Any {
            val d = rows.getOrNull(rowIndex) ?: return ""
            return when (columnIndex) {
                0 -> d.str("sid")
                1 -> d.str("name")
                2 -> d.str("role")
                3 -> d.str("kind_label").ifBlank {
                    when (d.str("kind")) {
                        "score" -> "积分管理"
                        "hygiene" -> "卫生管理"
                        else -> d.str("kind")
                    }
                }
                4 -> if (d.str("hash").isNotBlank()) "已设置" else "未设置"
                else -> ""
            }
        }
    }
}

/** 学生端密钥验证（对齐 Python win/entry.StudentLoginDialog）。 */
object StudentLogin {
    fun show(owner: java.awt.Frame, onOk: () -> Unit) {
        val sidField = JTextField(10)
        val keyField = JPasswordField(10)
        val panel = JPanel(GridBagLayout()).apply {
            background = Theme.BG_PANEL
            var row = 0
            fun addRow(label: String, comp: java.awt.Component) {
                add(JLabel(label), GridBagConstraints().apply {
                    gridx = 0; gridy = row; anchor = GridBagConstraints.WEST; insets = Insets(6, 6, 6, 6)
                })
                add(comp, GridBagConstraints().apply {
                    gridx = 1; gridy = row; anchor = GridBagConstraints.WEST; insets = Insets(6, 6, 6, 6)
                })
                row++
            }
            addRow("学号", sidField)
            addRow("密钥", keyField)
        }
        val dialog = JDialog(owner, "学生端登录", true).apply {
            contentPane.add(panel)
            pack()
            setLocationRelativeTo(owner)
        }
        val login = JButton("登录").apply {
            font = Theme.FONT
            addActionListener {
                val sid = sidField.text.trim()
                val key = String(keyField.password)
                val ok = runCatching {
                    NativeCore.call(
                        "core.roles.student_verify",
                        linkedMapOf("sid" to sid, "key" to key),
                    ) == true
                }.getOrDefault(false)
                if (ok) {
                    dialog.dispose()
                    onOk()
                } else {
                    JOptionPane.showMessageDialog(dialog, "学号或密钥不正确", "学生端登录", JOptionPane.WARNING_MESSAGE)
                }
            }
        }
        panel.add(login, GridBagConstraints().apply {
            gridx = 0; gridy = 2; gridwidth = 2; insets = Insets(10, 6, 6, 6)
        })
        dialog.isVisible = true
    }
}

/** 只读查看端（对齐 Python win/entry.ViewerWindow：免密只读课表 / 积分 / 卫生 / 作业）。 */
class ViewerDialog(owner: java.awt.Frame) : JDialog(owner, "查看信息（只读）", false) {
    private val classCombo = JComboBox<String>()

    init {
        contentPane.layout = BorderLayout()
        val tabs = JTabbedPane()
        tabs.font = Theme.FONT
        tabs.addTab("课程表", buildScheduleTab())
        tabs.addTab("积分", buildScoreTab())
        tabs.addTab("卫生", buildHygieneTab())
        tabs.addTab("作业", buildHomeworkTab())
        val top = JPanel().apply {
            background = Theme.BG_PANEL
            add(JLabel("班级"))
            add(classCombo.apply { font = Theme.FONT; preferredSize = Dimension(180, 32) })
            add(Theme.button("刷新") { refresh() })
        }
        classCombo.addActionListener { refresh() }
        contentPane.add(top, BorderLayout.NORTH)
        contentPane.add(tabs, BorderLayout.CENTER)
        size = Dimension(900, 560)
        setLocationRelativeTo(owner)
        refresh()
    }

    private val scheduleModel = object : AbstractTableModel() {
        override fun getRowCount(): Int = ScheduleService.periods.size + 2
        override fun getColumnCount(): Int = 7
        override fun getColumnName(column: Int): String =
            if (column == 0) "节次" else if (column == 1) "时间" else ScheduleService.weekdayNames[column - 2]

        override fun getValueAt(rowIndex: Int, columnIndex: Int): Any {
            val practice = ScheduleService.practice
            val evening = ScheduleService.evening
            val extraIndex = rowIndex - ScheduleService.periods.size
            if (extraIndex >= 0) {
                return when (columnIndex) {
                    0 -> if (extraIndex == 0) practice.name else evening.name
                    1 -> if (extraIndex == 0) practice.clock else evening.clock
                    else -> if (extraIndex == 0) ScheduleService.practiceSubjects[columnIndex - 2] ?: "午间小练"
                    else evening.name
                }
            }
            val period = ScheduleService.periods[rowIndex]
            return when (columnIndex) {
                0 -> period.name
                1 -> period.clock
                else -> ScheduleService.subject(columnIndex - 2, period.id)
            }
        }
    }

    private val groupModel = javax.swing.table.DefaultTableModel(arrayOf("小组", "人数", "积分"), 0)
    private val studentModel = javax.swing.table.DefaultTableModel(arrayOf("学号", "姓名", "积分", "组长"), 0)
    private val hygieneModel = javax.swing.table.DefaultTableModel(arrayOf("小组", "合计扣分", "记录数"), 0)
    private val homeworkArea = JTextArea().apply {
        isEditable = false
        font = Theme.FONT
        lineWrap = true
        wrapStyleWord = true
        background = Theme.BG_PANEL
        foreground = Theme.FG_TEXT
    }

    private fun buildScheduleTab(): JPanel = Theme.titled("本周课程表（只读）").apply {
        layout = BorderLayout()
        add(JScrollPane(Theme.table(scheduleModel).apply { rowHeight = 34 }), BorderLayout.CENTER)
    }

    private fun buildScoreTab(): JPanel {
        val groupTable = Theme.table(groupModel)
        val studentTable = Theme.table(studentModel)
        return JPanel(java.awt.GridLayout(1, 2, 10, 10)).apply {
            background = Theme.BG_MAIN
            add(Theme.titled("小组积分榜").apply { layout = BorderLayout(); add(JScrollPane(groupTable), BorderLayout.CENTER) })
            add(Theme.titled("学生名单").apply { layout = BorderLayout(); add(JScrollPane(studentTable), BorderLayout.CENTER) })
        }
    }

    private fun buildHygieneTab(): JPanel = Theme.titled("卫生扣分（按小组）").apply {
        layout = BorderLayout()
        add(JScrollPane(Theme.table(hygieneModel)), BorderLayout.CENTER)
    }

    private fun buildHomeworkTab(): JPanel = Theme.titled("今天的作业").apply {
        layout = BorderLayout()
        add(JScrollPane(homeworkArea), BorderLayout.CENTER)
    }

    private fun currentClass(): String {
        val classes = allClasses()
        val selected = classCombo.selectedItem?.toString()
        return selected?.takeIf { it in classes } ?: classes.firstOrNull() ?: ""
    }

    fun refresh() {
        val classes = allClasses()
        classCombo.model = javax.swing.DefaultComboBoxModel(classes.toTypedArray())
        val cls = currentClass()
        if (cls.isBlank()) return

        scheduleModel.fireTableDataChanged()
        groupModel.setRowCount(0)
        ScoreService.groupRows(cls).forEach { row ->
            groupModel.addRow(arrayOf<Any>(row.name, row.count, row.total))
        }
        studentModel.setRowCount(0)
        ScoreService.studentRows(cls).forEach { row ->
            studentModel.addRow(arrayOf<Any>(row.sid, row.name, row.total, if (row.isLeader) "组长" else ""))
        }
        hygieneModel.setRowCount(0)
        HygieneService.groupRows(cls).forEach { row ->
            val cells = row.asList()
            if (cells.size >= 3) {
                hygieneModel.addRow(arrayOf<Any>(cells[0] ?: "", cells[1] ?: "", cells[2] ?: ""))
            }
        }
        homeworkArea.text = runCatching {
            NativeCore.call("store.homework.today_items").asList().map { it.asMap() }
        }.getOrDefault(emptyList()).joinToString("\n\n") { item ->
            "【${item.str("subject")}】${item.str("content")}"
        }.ifBlank { "今天还没有作业" }
        SwingUtilities.updateComponentTreeUI(this)
    }
}
