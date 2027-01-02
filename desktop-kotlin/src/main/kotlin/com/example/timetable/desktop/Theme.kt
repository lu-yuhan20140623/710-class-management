package com.example.timetable.desktop

import java.awt.Color
import java.awt.Component
import java.awt.Container
import java.awt.Font
import java.awt.Insets
import java.awt.Window
import javax.swing.BorderFactory
import javax.swing.JButton
import javax.swing.JLabel
import javax.swing.JPanel
import javax.swing.JTable
import javax.swing.UIManager
import javax.swing.table.DefaultTableCellRenderer
import javax.swing.table.TableCellRenderer
import javax.swing.table.TableModel

/**
 * 沿用 Python 端 ui_tokens / ui_theme 的双主题结构：
 * 深色保留原桌面配色，浅色对应 Python 4.0.5 起的明亮教学风。
 * 切换主题时同步 UIManager、遍历已打开窗口做颜色映射，之后新建的窗口直接用新配色。
 */
object Theme {
    class Palette(
        val bgMain: Color,
        val bgPanel: Color,
        val bgCell: Color,
        val bgCellAlt: Color,
        val bgInClass: Color,
        val bgCounting: Color,
        val bgPrebell: Color,
        val fgText: Color,
        val fgDim: Color,
        val fgAccent: Color,
        val fgWarn: Color,
        val fgOk: Color,
        val fgDanger: Color,
        val grid: Color,
        val selection: Color,
    )

    private val DARK = Palette(
        bgMain = Color(0x1E1E2E),
        bgPanel = Color(0x2A2A3A),
        bgCell = Color(0x3A3A4A),
        bgCellAlt = Color(0x444458),
        bgInClass = Color(0x3B6B3B),
        bgCounting = Color(0x8B5A2B),
        bgPrebell = Color(0xB5651D),
        fgText = Color(0xE8E8F0),
        fgDim = Color(0x9090A0),
        fgAccent = Color(0x7AB8FF),
        fgWarn = Color(0xFFCC66),
        fgOk = Color(0x66CC88),
        fgDanger = Color(0xFF6B6B),
        grid = Color(0x555568),
        selection = Color(0x4A6FA5),
    )

    private val LIGHT = Palette(
        bgMain = Color(0xF3F5FA),
        bgPanel = Color(0xFFFFFF),
        bgCell = Color(0xE9EDF4),
        bgCellAlt = Color(0xD7DDE8),
        bgInClass = Color(0x3E8E52),
        bgCounting = Color(0xC77E2E),
        bgPrebell = Color(0xD98E2B),
        fgText = Color(0x2B2F3A),
        fgDim = Color(0x8A90A2),
        fgAccent = Color(0x2E6FD8),
        fgWarn = Color(0xB07A00),
        fgOk = Color(0x2E9E5B),
        fgDanger = Color(0xD04545),
        grid = Color(0xC9D0DC),
        selection = Color(0x3E6FB0),
    )

    @Volatile
    private var palette: Palette = DARK

    val BG_MAIN get() = palette.bgMain
    val BG_PANEL get() = palette.bgPanel
    val BG_CELL get() = palette.bgCell
    val BG_CELL_ALT get() = palette.bgCellAlt
    val BG_IN_CLASS get() = palette.bgInClass
    val BG_COUNTING get() = palette.bgCounting
    val BG_PREBELL get() = palette.bgPrebell
    val FG_TEXT get() = palette.fgText
    val FG_DIM get() = palette.fgDim
    val FG_ACCENT get() = palette.fgAccent
    val FG_WARN get() = palette.fgWarn
    val FG_OK get() = palette.fgOk
    val FG_DANGER get() = palette.fgDanger
    val GRID get() = palette.grid
    val SELECTION get() = palette.selection

    val FONT: Font = Font("Microsoft YaHei UI", Font.PLAIN, 14)
    val FONT_SMALL: Font = FONT.deriveFont(12f)
    val FONT_TITLE: Font = FONT.deriveFont(Font.BOLD, 18f)
    val FONT_BIG: Font = FONT.deriveFont(Font.BOLD, 32f)

    /** 启动时按个性化设置应用主题；个性化读取失败时保持深色。 */
    fun init() {
        val mode = runCatching { Prefs.effectiveTheme() }.getOrDefault("dark")
        apply(mode)
    }

    fun apply(mode: String) {
        apply(if (mode.lowercase() == "dark") DARK else LIGHT)
    }

    fun apply(target: Palette) {
        palette = target
        applyUIManager()
        recolorOpenWindows()
    }

    fun isDark(): Boolean = palette === DARK

    private fun applyUIManager() {
        UIManager.put("Panel.background", BG_PANEL)
        UIManager.put("OptionPane.background", BG_PANEL)
        UIManager.put("OptionPane.messageForeground", FG_TEXT)
        UIManager.put("Label.foreground", FG_TEXT)
        UIManager.put("Button.background", BG_CELL)
        UIManager.put("Button.foreground", FG_TEXT)
        UIManager.put("TextField.background", BG_CELL)
        UIManager.put("TextField.foreground", FG_TEXT)
        UIManager.put("TextField.caretForeground", FG_TEXT)
        UIManager.put("PasswordField.background", BG_CELL)
        UIManager.put("PasswordField.foreground", FG_TEXT)
        UIManager.put("ComboBox.background", BG_CELL)
        UIManager.put("ComboBox.foreground", FG_TEXT)
        UIManager.put("ComboBox.selectionBackground", FG_ACCENT)
        UIManager.put("ComboBox.selectionForeground", BG_MAIN)
        UIManager.put("Spinner.background", BG_CELL)
        UIManager.put("Spinner.foreground", FG_TEXT)
        UIManager.put("Table.background", BG_PANEL)
        UIManager.put("Table.foreground", FG_TEXT)
        UIManager.put("Table.selectionBackground", SELECTION)
        UIManager.put("Table.selectionForeground", Color.WHITE)
        UIManager.put("Table.gridColor", GRID)
        UIManager.put("TableHeader.background", BG_CELL)
        UIManager.put("TableHeader.foreground", FG_TEXT)
        UIManager.put("List.background", BG_PANEL)
        UIManager.put("List.foreground", FG_TEXT)
        UIManager.put("List.selectionBackground", SELECTION)
        UIManager.put("CheckBox.background", BG_PANEL)
        UIManager.put("CheckBox.foreground", FG_TEXT)
        UIManager.put("TabbedPane.background", BG_MAIN)
        UIManager.put("TabbedPane.foreground", FG_TEXT)
        UIManager.put("MenuBar.background", BG_PANEL)
        UIManager.put("Menu.background", BG_PANEL)
        UIManager.put("Menu.foreground", FG_TEXT)
        UIManager.put("MenuItem.background", BG_PANEL)
        UIManager.put("MenuItem.foreground", FG_TEXT)
    }

    /** 遍历已打开窗口，把旧主题颜色映射为新主题颜色，实现实时切换。 */
    private fun recolorOpenWindows() {
        val map = HashMap<Color, Color>()
        for (from in listOf(DARK, LIGHT)) {
            if (from === palette) continue
            map[from.bgMain] = palette.bgMain
            map[from.bgPanel] = palette.bgPanel
            map[from.bgCell] = palette.bgCell
            map[from.bgCellAlt] = palette.bgCellAlt
            map[from.bgInClass] = palette.bgInClass
            map[from.bgCounting] = palette.bgCounting
            map[from.bgPrebell] = palette.bgPrebell
            map[from.fgText] = palette.fgText
            map[from.fgDim] = palette.fgDim
            map[from.fgAccent] = palette.fgAccent
            map[from.fgWarn] = palette.fgWarn
            map[from.fgOk] = palette.fgOk
            map[from.fgDanger] = palette.fgDanger
            map[from.grid] = palette.grid
            map[from.selection] = palette.selection
        }
        map.entries.removeIf { it.key == it.value }
        if (map.isEmpty()) return
        Window.getWindows().forEach { window ->
            recolor(window, map)
            window.repaint()
        }
    }

    private fun recolor(component: Component, map: Map<Color, Color>) {
        map[component.background]?.let { component.background = it }
        map[component.foreground]?.let { component.foreground = it }
        if (component is Container) component.components.forEach { recolor(it, map) }
    }

    fun panel(background: Color = BG_PANEL): JPanel = JPanel().apply {
        this.background = background
        font = FONT
    }

    fun label(text: String, foreground: Color = FG_TEXT, font: Font = FONT): JLabel =
        JLabel(text).apply { this.foreground = foreground; this.font = font }

    fun button(text: String, onClick: () -> Unit): JButton = JButton(text).apply {
        font = FONT
        margin = Insets(6, 12, 6, 12)
        isFocusPainted = false
        addActionListener { onClick() }
    }

    fun titled(title: String): JPanel = panel().apply {
        border = BorderFactory.createTitledBorder(
            BorderFactory.createLineBorder(BG_CELL_ALT), title,
            0, 0, FONT.deriveFont(Font.BOLD, 13f), FG_ACCENT,
        )
    }

    /** 设置页小节标题（对齐 Python 设置页的分节样式）。 */
    fun section(title: String): JLabel = JLabel(title).apply {
        font = FONT.deriveFont(Font.BOLD, 14f)
        foreground = FG_ACCENT
    }

    /** 长文本换行渲染器（JTextArea 实现，配合行高使用）。 */
    private class WrapRenderer : javax.swing.JTextArea(), TableCellRenderer {
        init {
            lineWrap = true
            wrapStyleWord = true
            font = FONT_SMALL
            setOpaque(true)
        }

        override fun getTableCellRendererComponent(
            table: JTable?, value: Any?, isSelected: Boolean, hasFocus: Boolean, row: Int, column: Int
        ): Component {
            text = value?.toString().orEmpty()
            background = if (isSelected) table?.selectionBackground ?: BG_CELL else table?.background ?: BG_PANEL
            foreground = if (isSelected) table?.selectionForeground ?: FG_TEXT else FG_TEXT
            return this
        }
    }

    /** 个性化长文本：wrap 模式下对指定列启用换行并加大行高（对齐 Python personalization.long_text.mode）。 */
    fun applyLongText(table: JTable, columns: List<Int>, wrapRowHeight: Int = 48) {
        val mode = runCatching { Prefs.load().longTextMode }.getOrDefault("width")
        if (mode != "wrap") return
        table.rowHeight = wrapRowHeight
        columns.forEach { table.columnModel.getColumn(it).cellRenderer = WrapRenderer() }
    }

    fun table(model: TableModel): JTable = object : JTable(model) {
        override fun prepareRenderer(renderer: TableCellRenderer, row: Int, column: Int): Component {
            val c = super.prepareRenderer(renderer, row, column)
            c.font = FONT_SMALL
            return c
        }
    }.apply {
        rowHeight = 28
        gridColor = GRID
        selectionBackground = SELECTION
        fillsViewportHeight = true
    }

    fun centerRenderer(): DefaultTableCellRenderer = object : DefaultTableCellRenderer() {
        override fun getTableCellRendererComponent(
            table: JTable?, value: Any?, isSelected: Boolean, hasFocus: Boolean, row: Int, column: Int
        ): Component {
            val c = super.getTableCellRendererComponent(table, value, isSelected, hasFocus, row, column)
            horizontalAlignment = JLabel.CENTER
            return c
        }
    }
}
