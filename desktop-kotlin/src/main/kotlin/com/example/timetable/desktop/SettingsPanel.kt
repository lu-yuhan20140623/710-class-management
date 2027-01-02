package com.example.timetable.desktop

import java.awt.BorderLayout
import java.awt.Desktop
import java.awt.GridBagConstraints
import java.awt.GridBagLayout
import java.awt.Insets
import javax.swing.BorderFactory
import javax.swing.JButton
import javax.swing.JCheckBox
import javax.swing.JComboBox
import javax.swing.JLabel
import javax.swing.JOptionPane
import javax.swing.JPanel
import javax.swing.JScrollPane
import javax.swing.JTabbedPane
import javax.swing.JTextArea
import javax.swing.JTextField
import javax.swing.SwingUtilities

class SettingsPanel(private val app: DesktopApp) : JPanel(BorderLayout()) {
    private val tabs = JTabbedPane()

    // —— 常规页 ——
    private val portField = JTextField(LanServer.configuredPort().toString(), 8)
    private val lanAutoBox = JCheckBox("启动时自动开启局域网服务", DataStore.settings().flag("lan_autostart"))
    private val ballAutoBox = JCheckBox("启动时显示悬浮球", !DataStore.settings().flag("floating_ball_hidden"))
    private val skinCombo = JComboBox(arrayOf("蓝色", "绿色", "橙色"))
    private val cloudBox = JCheckBox("启用官网云端同步", DataStore.settings()["cloud_api"].asMap().flag("enabled"))
    private val phoneField = JTextField(18)
    private val statusArea = JTextArea().apply {
        isEditable = false
        font = Theme.FONT_SMALL
        background = Theme.BG_PANEL
        foreground = Theme.FG_TEXT
    }
    private var lastStatusUpdate = 0L

    // —— 个性化页（对齐 Python core/prefs.py）——
    private var prefs: Prefs.Personalization = runCatching { Prefs.load() }.getOrElse { Prefs.DEFAULT }
    private val followSystemBox = JCheckBox("主题跟随系统深浅色", prefs.followSystem)
    private val themeCombo = JComboBox(arrayOf("浅色", "深色"))
    private val autoFitBox = JCheckBox("主页面课程自动适应窗口", prefs.autoFit)
    private val cellWField = JTextField(prefs.cellW.toString(), 6)
    private val cellHField = JTextField(prefs.cellH.toString(), 6)
    private val navCombo = JComboBox(arrayOf("翻页", "滑动"))
    private val longTextCombo = JComboBox(arrayOf("自适应 UI 宽度", "文字换行 + 自适应 UI 高度"))

    // —— 密钥管理页 ——
    private val authStatusLabel = Theme.label("", Theme.FG_OK)
    private val oldKeyField = javax.swing.JPasswordField(14)
    private val newKeyField = javax.swing.JPasswordField(14)
    private val confirmKeyField = javax.swing.JPasswordField(14)
    private val resetPhoneField = JTextField(14)
    private val resetNewField = javax.swing.JPasswordField(14)
    private val resetConfirmField = javax.swing.JPasswordField(14)

    // —— 局域网设备页 ——
    private val pairListModel = javax.swing.DefaultListModel<String>()
    private val pairList = javax.swing.JList(pairListModel)
    private var pendingPairs: List<Map<String, Any?>> = emptyList()
    private val deviceModel = javax.swing.table.DefaultTableModel(arrayOf("设备 ID", "名称", "IP"), 0)
    private val deviceTable = Theme.table(deviceModel)

    // —— 云同步页 ——
    private val relayEnabledBox = JCheckBox("启用 Gitee 云端中继")
    private val relayRepoField = JTextField(22)
    private val relayBranchField = JTextField(10)
    private val relayTokenField = javax.swing.JPasswordField(22)
    private val cloudBaseField = JTextField(26)
    private val cloudStatusPageLabel = Theme.label("", Theme.FG_DIM, Theme.FONT_SMALL)

    // —— 手机绑定页 ——
    private val deviceLabel = Theme.label("尚未注册", Theme.FG_TEXT)
    private val phoneListModel = javax.swing.DefaultListModel<String>()

    init {
        background = Theme.BG_MAIN
        border = BorderFactory.createEmptyBorder(12, 12, 12, 12)
        themeCombo.selectedIndex = if (prefs.themeMode == "dark") 1 else 0
        navCombo.selectedIndex = if (prefs.nav == "slide") 1 else 0
        longTextCombo.selectedIndex = if (prefs.longTextMode == "wrap") 1 else 0
        syncPersonalizationEnabled()

        tabs.font = Theme.FONT
        tabs.addTab("常规", buildGeneralTab())
        tabs.addTab("个性化", buildPersonalizationTab())
        tabs.addTab("密钥管理", buildAuthTab())
        tabs.addTab("局域网设备", buildDevicesTab())
        tabs.addTab("云同步", buildCloudTab())
        tabs.addTab("手机绑定", buildBindingTab())
        tabs.addTab("系统工具", buildSystemTab())
        add(tabs, BorderLayout.CENTER)
        refreshStatus(true)
    }

    private fun buildGeneralTab(): JPanel {
        val settings = DataStore.settings()
        skinCombo.selectedIndex = (settings["floating_ball"]?.asMap()?.num("skin") ?: 1).coerceIn(0, 2)
        portField.font = Theme.FONT

        val form = JPanel(GridBagLayout()).apply { background = Theme.BG_PANEL }
        form.border = BorderFactory.createCompoundBorder(
            BorderFactory.createLineBorder(Theme.BG_CELL_ALT),
            BorderFactory.createEmptyBorder(18, 18, 18, 18),
        )
        var row = 0
        form.add(Theme.label("局域网端口"), gbc(0, row)); form.add(portField, gbc(1, row++))
        form.add(lanAutoBox, gbc(0, row, 2)); row++
        form.add(ballAutoBox, gbc(0, row, 2)); row++
        form.add(JLabel("悬浮球皮肤"), gbc(0, row)); form.add(skinCombo, gbc(1, row++))
        form.add(cloudBox, gbc(0, row, 2)); row++
        form.add(JLabel("手机设备 ID"), gbc(0, row)); form.add(phoneField, gbc(1, row++))
        form.add(Theme.button("发起云端绑定") { bindPhone() }, gbc(0, row, 2)); row++
        form.add(Theme.button("保存设置") { save() }, gbc(0, row))
        form.add(Theme.button(if (LanServer.running) "停止局域网服务" else "启动局域网服务") {
            if (LanServer.running) LanServer.stop() else startLan()
            refreshStatus(true)
        }, gbc(1, row++))
        form.add(Theme.button("打开数据目录") { openDataDir() }, gbc(0, row, 2))

        val info = Theme.titled("运行状态").apply {
            layout = BorderLayout()
            add(JScrollPane(statusArea), BorderLayout.CENTER)
        }
        return JPanel(BorderLayout()).apply {
            background = Theme.BG_MAIN
            add(form, BorderLayout.NORTH)
            add(info, BorderLayout.CENTER)
        }
    }

    private fun buildPersonalizationTab(): javax.swing.JComponent {
        val form = JPanel(GridBagLayout()).apply { background = Theme.BG_PANEL }
        form.border = BorderFactory.createCompoundBorder(
            BorderFactory.createLineBorder(Theme.BG_CELL_ALT),
            BorderFactory.createEmptyBorder(18, 18, 18, 18),
        )
        var row = 0
        form.add(Theme.section("主题"), gbc(0, row, 2)); row++
        form.add(followSystemBox, gbc(0, row, 2))
        followSystemBox.addActionListener { syncPersonalizationEnabled() }
        row++
        form.add(JLabel("主题模式"), gbc(0, row)); form.add(themeCombo, gbc(1, row++))
        form.add(Theme.section("主页面课程显示"), gbc(0, row, 2)); row++
        form.add(autoFitBox, gbc(0, row, 2))
        autoFitBox.addActionListener { syncPersonalizationEnabled() }
        row++
        form.add(JLabel("固定科目大小：宽 × 高（px）"), gbc(0, row))
        val cellPanel = JPanel().apply {
            background = Theme.BG_PANEL
            add(cellWField); add(JLabel("×")); add(cellHField)
        }
        form.add(cellPanel, gbc(1, row++))
        form.add(JLabel("超出区域时"), gbc(0, row)); form.add(navCombo, gbc(1, row++))
        form.add(Theme.section("积分及卫生界面长文本"), gbc(0, row, 2)); row++
        form.add(JLabel("显示方式"), gbc(0, row)); form.add(longTextCombo, gbc(1, row++))
        form.add(Theme.button("保存并应用") { savePersonalization() }, gbc(0, row, 2))
        return JScrollPane(form).apply {
            border = null
            verticalScrollBar.unitIncrement = 16
        }
    }

    private fun buildAuthTab(): JPanel {
        refreshAuthStatus()
        val form = JPanel(GridBagLayout()).apply { background = Theme.BG_PANEL }
        form.border = BorderFactory.createCompoundBorder(
            BorderFactory.createLineBorder(Theme.BG_CELL_ALT),
            BorderFactory.createEmptyBorder(18, 18, 18, 18),
        )
        var row = 0
        form.add(Theme.section("当前密钥状态"), gbc(0, row, 2)); row++
        form.add(authStatusLabel, gbc(0, row, 2)); row++
        form.add(Theme.section("修改密钥"), gbc(0, row, 2)); row++
        form.add(JLabel("旧密钥"), gbc(0, row)); form.add(oldKeyField, gbc(1, row++))
        form.add(JLabel("新密钥"), gbc(0, row)); form.add(newKeyField, gbc(1, row++))
        form.add(JLabel("确认新密钥"), gbc(0, row)); form.add(confirmKeyField, gbc(1, row++))
        form.add(Theme.button("修改密钥") { changeKey() }, gbc(0, row, 2)); row++
        form.add(Theme.section("忘记密钥（手机验证后重置）"), gbc(0, row, 2)); row++
        form.add(JLabel("绑定手机号"), gbc(0, row)); form.add(resetPhoneField, gbc(1, row++))
        form.add(JLabel("新密钥"), gbc(0, row)); form.add(resetNewField, gbc(1, row++))
        form.add(JLabel("确认新密钥"), gbc(0, row)); form.add(resetConfirmField, gbc(1, row++))
        form.add(Theme.button("提交手机验证重置") { forgotKey() }, gbc(0, row, 2)); row++
        return JPanel(BorderLayout()).apply {
            background = Theme.BG_MAIN
            add(form, BorderLayout.NORTH)
        }
    }

    private fun refreshAuthStatus() {
        val isDefault = runCatching { NativeCore.call("core.auth.is_default") == true }.getOrDefault(false)
        authStatusLabel.text = if (isDefault) "当前为默认密钥（710），建议尽快修改" else "已设置自定义密钥"
        authStatusLabel.foreground = if (isDefault) Theme.FG_WARN else Theme.FG_OK
    }

    /** 与 Python core/auth.py 的 _pair 相同：核心返回 [ok, msg]。 */
    private fun authPair(action: String, args: Map<String, Any?>): Pair<Boolean, String> {
        val value = runCatching { NativeCore.call(action, args) }
            .getOrElse { return false to (it.message ?: "核心调用失败") }
        return if (value is List<*> && value.size >= 2) {
            (value[0] == true) to value[1].toString()
        } else {
            false to value.toString()
        }
    }

    private fun changeKey() {
        val old = String(oldKeyField.password)
        val newKey = String(newKeyField.password)
        val confirm = String(confirmKeyField.password)
        if (old.isBlank() || newKey.isBlank()) {
            JOptionPane.showMessageDialog(this, "请填写旧密钥与新密钥", "提示", JOptionPane.WARNING_MESSAGE)
            return
        }
        if (newKey != confirm) {
            JOptionPane.showMessageDialog(this, "两次输入的新密钥不一致", "提示", JOptionPane.WARNING_MESSAGE)
            return
        }
        val (ok, message) = authPair(
            "core.auth.change_password",
            linkedMapOf("old_password" to old, "new_password" to newKey),
        )
        JOptionPane.showMessageDialog(this, message, "修改密钥", if (ok) JOptionPane.INFORMATION_MESSAGE else JOptionPane.WARNING_MESSAGE)
        if (ok) {
            oldKeyField.text = ""; newKeyField.text = ""; confirmKeyField.text = ""
            refreshAuthStatus()
        }
    }

    private fun forgotKey() {
        val phone = resetPhoneField.text.trim()
        val newKey = String(resetNewField.password)
        val confirm = String(resetConfirmField.password)
        if (phone.isBlank() || newKey.isBlank()) {
            JOptionPane.showMessageDialog(this, "请填写绑定手机号与新密钥", "提示", JOptionPane.WARNING_MESSAGE)
            return
        }
        if (newKey != confirm) {
            JOptionPane.showMessageDialog(this, "两次输入的新密钥不一致", "提示", JOptionPane.WARNING_MESSAGE)
            return
        }
        val hasPhone = runCatching {
            NativeCore.call("core.roles.get_phone")?.toString().orEmpty()
        }.getOrDefault("").isNotBlank()
        if (!hasPhone) {
            JOptionPane.showMessageDialog(
                this, "尚未绑定手机号，请联系管理员或重装后使用初始密钥 710。",
                "忘记密钥", JOptionPane.INFORMATION_MESSAGE,
            )
            return
        }
        val phoneMatched = runCatching {
            NativeCore.call("core.roles.verify_phone", linkedMapOf("phone" to phone)) == true
        }.getOrDefault(false)
        if (!phoneMatched) {
            JOptionPane.showMessageDialog(this, "手机号与教师绑定的号码不一致", "重置密钥", JOptionPane.WARNING_MESSAGE)
            return
        }
        val rid = runCatching {
            Approvals.submit(
                "reset",
                "重置教师密钥",
                "电脑端发起了教师密钥重置，同意后新密钥立即生效。",
            ).str("id")
        }.getOrDefault("")
        if (rid.isBlank()) {
            JOptionPane.showMessageDialog(this, "提交手机确认失败，请检查局域网/云端连接", "重置密钥", JOptionPane.WARNING_MESSAGE)
            return
        }
        Thread({
            val deadline = System.currentTimeMillis() + 120_000
            var status = "pending"
            while (System.currentTimeMillis() < deadline) {
                status = Approvals.status(rid)
                if (status != "pending") break
                Thread.sleep(1000)
            }
            SwingUtilities.invokeLater {
                when (status) {
                    "approved" -> {
                        val (ok, message) = authPair(
                            "core.auth.reset_password_by_phone",
                            linkedMapOf("phone" to phone, "new_password" to newKey),
                        )
                        JOptionPane.showMessageDialog(
                            this, message, "重置密钥",
                            if (ok) JOptionPane.INFORMATION_MESSAGE else JOptionPane.WARNING_MESSAGE,
                        )
                        if (ok) {
                            resetPhoneField.text = ""; resetNewField.text = ""; resetConfirmField.text = ""
                            refreshAuthStatus()
                        }
                    }
                    "rejected" -> JOptionPane.showMessageDialog(this, "手机端拒绝了该重置请求", "重置密钥", JOptionPane.WARNING_MESSAGE)
                    else -> JOptionPane.showMessageDialog(this, "等待手机确认超时，请重试", "重置密钥", JOptionPane.WARNING_MESSAGE)
                }
            }
        }, "approval-wait").apply { isDaemon = true }.start()
    }

    /** 局域网设备与配对审批（对齐 Python view/ui_dialogs.LanDialog）。 */
    private fun buildDevicesTab(): JPanel {
        val pairs = Theme.titled("待配对设备（手机端首次连接时申请）").apply {
            layout = BorderLayout()
            add(JScrollPane(pairList.apply {
                font = Theme.FONT_SMALL
                visibleRowCount = 6
            }), BorderLayout.CENTER)
            val bar = JPanel().apply {
                background = Theme.BG_PANEL
                add(Theme.button("同意选中") { decidePair(true) })
                add(Theme.button("拒绝选中") { decidePair(false) })
                add(Theme.button("刷新") { refreshDevices() })
            }
            add(bar, BorderLayout.SOUTH)
        }
        val devices = Theme.titled("已授权设备白名单").apply {
            layout = BorderLayout()
            add(JScrollPane(deviceTable), BorderLayout.CENTER)
            val bar = JPanel().apply {
                background = Theme.BG_PANEL
                add(Theme.button("移除选中") { removeDevice() })
            }
            add(bar, BorderLayout.SOUTH)
        }
        refreshDevices()
        return JPanel(BorderLayout(10, 10)).apply {
            background = Theme.BG_MAIN
            add(pairs, BorderLayout.NORTH)
            add(devices, BorderLayout.CENTER)
        }
    }

    private fun refreshDevices() {
        pendingPairs = runCatching {
            NativeCore.call("net.lan.pending_pairs").asList().map { it.asMap() }
        }.getOrDefault(emptyList())
        pairListModel.clear()
        if (pendingPairs.isEmpty()) {
            pairListModel.addElement("（暂无待配对设备）")
        } else {
            pendingPairs.forEach { p ->
                pairListModel.addElement("${p.str("device_id")} · ${p.str("name")} · ${p.str("ip")}")
            }
        }
        deviceModel.setRowCount(0)
        runCatching {
            NativeCore.call("net.lan.authorized_devices").asList().map { it.asMap() }
        }.getOrDefault(emptyList()).forEach { d ->
            deviceModel.addRow(
                arrayOf<Any>(
                    d.str("device_id"),
                    d.str("name").ifBlank { "—" },
                    d.str("ip").ifBlank { "—" },
                ),
            )
        }
    }

    private fun decidePair(approve: Boolean) {
        if (pendingPairs.isEmpty()) {
            JOptionPane.showMessageDialog(this, "当前没有待配对设备", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val index = pairList.selectedIndex
        if (index < 0 || index >= pendingPairs.size) {
            JOptionPane.showMessageDialog(this, "请在列表中选中一台设备", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val chosen = pendingPairs[index]
        val ok = runCatching {
            NativeCore.call(
                "net.lan.decide_pair",
                linkedMapOf("rid" to chosen.str("id"), "approve" to approve),
            )
        }.isSuccess
        if (!ok) {
            JOptionPane.showMessageDialog(this, "操作失败，请检查局域网服务", "错误", JOptionPane.ERROR_MESSAGE)
        }
        refreshDevices()
    }

    private fun removeDevice() {
        val row = deviceTable.selectedRow
        if (row < 0) {
            JOptionPane.showMessageDialog(this, "请先选中一台设备", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val deviceId = deviceModel.getValueAt(row, 0)?.toString() ?: return
        if (JOptionPane.showConfirmDialog(
                this, "确定移除设备 $deviceId？移除后它需要重新配对。", "移除设备", JOptionPane.YES_NO_OPTION,
            ) != JOptionPane.YES_OPTION
        ) return
        runCatching { NativeCore.call("net.lan.remove_device", linkedMapOf("device_id" to deviceId)) }
        refreshDevices()
    }

    /** 云同步配置：Gitee 中继 + 官网后端（对齐 Python view/ui_dialogs._tab_cloud）。 */
    private fun buildCloudTab(): javax.swing.JComponent {
        val relay = runCatching { NativeCore.call("net.relay.config").asMap() }.getOrDefault(emptyMap())
        val cloud = runCatching { NativeCore.call("net.cloud.config").asMap() }.getOrDefault(emptyMap())
        relayEnabledBox.isSelected = relay.flag("enabled")
        relayRepoField.text = if (relay.str("owner").isBlank()) "" else "${relay.str("owner")}/${relay.str("repo")}"
        relayBranchField.text = relay.str("branch").ifBlank { "master" }
        relayTokenField.text = relay.str("token")
        cloudBaseField.text = cloud.str("base")
        cloudStatusPageLabel.text = relayStatusText()
        val form = JPanel(GridBagLayout()).apply { background = Theme.BG_PANEL }
        form.border = BorderFactory.createCompoundBorder(
            BorderFactory.createLineBorder(Theme.BG_CELL_ALT),
            BorderFactory.createEmptyBorder(18, 18, 18, 18),
        )
        var row = 0
        form.add(Theme.section("Gitee 云端中继（手机与电脑不在同一 Wi-Fi 时经 Gitee 交换数据）"), gbc(0, row, 2)); row++
        form.add(relayEnabledBox, gbc(0, row, 2)); row++
        form.add(JLabel("仓库（用户名/仓库名）"), gbc(0, row)); form.add(relayRepoField, gbc(1, row++))
        form.add(JLabel("分支"), gbc(0, row)); form.add(relayBranchField, gbc(1, row++))
        form.add(JLabel("访问令牌"), gbc(0, row)); form.add(relayTokenField, gbc(1, row++))
        form.add(Theme.section("官网后端"), gbc(0, row, 2)); row++
        form.add(JLabel("服务器地址"), gbc(0, row)); form.add(cloudBaseField, gbc(1, row++))
        form.add(Theme.button("保存云同步设置") { saveCloudConfig() }, gbc(0, row, 2)); row++
        form.add(cloudStatusPageLabel, gbc(0, row, 2))
        return JScrollPane(form).apply {
            border = null
            verticalScrollBar.unitIncrement = 16
        }
    }

    private fun relayStatusText(): String = buildString {
        val st = runCatching { NativeCore.call("net.relay.status").asMap() }.getOrDefault(emptyMap())
        val cst = runCatching { NativeCore.call("net.cloud.status").asMap() }.getOrDefault(emptyMap())
        append("中继：")
        when {
            !st.flag("enabled") -> appendLine("未启用（或未填写令牌）")
            st.str("last_error").isNotBlank() -> appendLine("异常 · ${st.str("last_error")}")
            st.flag("paired") -> appendLine("已配对 · ${st.str("repo")}")
            else -> appendLine("等待手机端配对…")
        }
        append("官网后端：")
        appendLine(
            when {
                !cst.flag("enabled") -> "未启用"
                cst.str("last_error").isNotBlank() -> "异常 · ${cst.str("last_error")}"
                cst.num("phones") > 0 || cst.str("phones").isNotBlank() -> "已连接"
                else -> cst.str("state").ifBlank { "待绑定手机" }
            },
        )
    }

    private fun saveCloudConfig() {
        val rawRepo = relayRepoField.text.trim().trim('/')
        if (relayEnabledBox.isSelected && "/" !in rawRepo) {
            JOptionPane.showMessageDialog(this, "仓库请填成 用户名/仓库名，例如 lu-yuhan20140623/710", "格式不对", JOptionPane.WARNING_MESSAGE)
            return
        }
        runCatching {
            if (rawRepo.contains("/")) {
                val (owner, repo) = rawRepo.split("/", limit = 2).map { it.trim() }
                NativeCore.call(
                    "net.relay.save_config",
                    linkedMapOf(
                        "enabled" to relayEnabledBox.isSelected,
                        "owner" to owner, "repo" to repo,
                        "branch" to relayBranchField.text.trim().ifBlank { "master" },
                        "token" to String(relayTokenField.password).trim(),
                    ),
                )
            }
            NativeCore.call("net.cloud.save_config", linkedMapOf("base" to cloudBaseField.text.trim()))
        }.onSuccess {
            cloudStatusPageLabel.text = "✓ 已保存，后台会自动重新连接"
        }.onFailure {
            JOptionPane.showMessageDialog(this, "保存失败：${it.message}", "错误", JOptionPane.ERROR_MESSAGE)
        }
    }

    /** 手机绑定管理（对齐 Python view/ui_dialogs._tab_binding）。 */
    private fun buildBindingTab(): javax.swing.JComponent {
        refreshBinding()
        val form = JPanel(GridBagLayout()).apply { background = Theme.BG_PANEL }
        form.border = BorderFactory.createCompoundBorder(
            BorderFactory.createLineBorder(Theme.BG_CELL_ALT),
            BorderFactory.createEmptyBorder(18, 18, 18, 18),
        )
        var row = 0
        form.add(Theme.section("本机信息"), gbc(0, row, 2)); row++
        form.add(JLabel("设备 ID"), gbc(0, row)); form.add(deviceLabel, gbc(1, row++))
        form.add(Theme.button("复制设备 ID") { copyDeviceId() }, gbc(0, row, 2)); row++
        form.add(Theme.section("已绑定手机（绑定设备可用于确认密钥重置）"), gbc(0, row, 2)); row++
        val phoneList = javax.swing.JList(phoneListModel).apply {
            font = Theme.FONT_SMALL
            visibleRowCount = 8
        }
        form.add(JScrollPane(phoneList), gbc(0, row, 2, fill = true)); row++
        form.add(Theme.button("刷新") { refreshBinding() }, gbc(0, row))
        form.add(Theme.button("吊销选中手机") { revokeSelectedPhone(phoneList) }, gbc(1, row)); row++
        form.add(Theme.button("忘记本机云端绑定") { forgetBinding() }, gbc(0, row, 2))
        return JScrollPane(form).apply {
            border = null
            verticalScrollBar.unitIncrement = 16
        }
    }

    private fun refreshBinding() {
        val cfg = runCatching { NativeCore.call("net.cloud.config").asMap() }.getOrDefault(emptyMap())
        deviceLabel.text = cfg.str("device_id").ifBlank { "尚未注册" }
        phoneListModel.clear()
        val phones = runCatching {
            NativeCore.call("net.cloud.list_phones").asList().map { it.asMap() }
        }.getOrDefault(emptyList())
        if (phones.isEmpty()) {
            phoneListModel.addElement("（暂无已绑定手机）")
            return
        }
        phones.forEach { phone ->
            val id = phone.str("phoneId").ifBlank { phone.str("phone_id") }
            val name = phone.str("name")
            val role = phone.str("memberRole")
            phoneListModel.addElement(listOfNotNull(id, name.ifBlank { null }, role.ifBlank { null }).joinToString(" · "))
        }
    }

    private fun copyDeviceId() {
        val id = deviceLabel.text
        if (id.isBlank() || id == "尚未注册") return
        java.awt.Toolkit.getDefaultToolkit().systemClipboard.setContents(
            java.awt.datatransfer.StringSelection(id), null,
        )
        JOptionPane.showMessageDialog(this, "设备 ID 已复制，发到手机即可绑定", "提示", JOptionPane.INFORMATION_MESSAGE)
    }

    private fun revokeSelectedPhone(phoneList: javax.swing.JList<*>) {
        val selected = phoneList.selectedIndex
        if (selected < 0) {
            JOptionPane.showMessageDialog(this, "请先选中一台手机", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val phones = runCatching {
            NativeCore.call("net.cloud.list_phones").asList().map { it.asMap() }
        }.getOrDefault(emptyList())
        val phone = phones.getOrNull(selected) ?: return
        val phoneId = phone.str("phoneId").ifBlank { phone.str("phone_id") }
        if (phoneId.isBlank()) return
        if (JOptionPane.showConfirmDialog(
                this, "确定吊销手机 $phoneId？吊销后它需要重新绑定。", "吊销手机", JOptionPane.YES_NO_OPTION,
            ) != JOptionPane.YES_OPTION
        ) return
        runCatching { NativeCore.call("net.cloud.revoke_phone", linkedMapOf("phone_id" to phoneId)) }
        refreshBinding()
    }

    private fun forgetBinding() {
        if (JOptionPane.showConfirmDialog(
                this, "确定忘记本机的云端绑定？忘记后需要重新注册绑定。", "忘记绑定", JOptionPane.YES_NO_OPTION,
            ) != JOptionPane.YES_OPTION
        ) return
        runCatching { NativeCore.call("net.cloud.forget_binding") }
        refreshBinding()
    }

    // —— 系统工具页 ——
    private val autostartBox = JCheckBox("开机自动启动 Kotlin 桌面版", Autostart.isRegistered())
    private val updateResultLabel = Theme.label("", Theme.FG_DIM, Theme.FONT_SMALL)
    private val timeModifiedLabel = Theme.label("", Theme.FG_DIM, Theme.FONT_SMALL)
    private val targetTimeField = JTextField(16)
    private val networkTimeLabel = Theme.label("", Theme.FG_DIM, Theme.FONT_SMALL)

    /** 开机自启 + 自动更新检查 + 时间调试（对齐 Python core/autostart.py、update/、core/time_debug.py）。 */
    private fun buildSystemTab(): javax.swing.JComponent {
        refreshTimeState()
        val form = JPanel(GridBagLayout()).apply { background = Theme.BG_PANEL }
        form.border = BorderFactory.createCompoundBorder(
            BorderFactory.createLineBorder(Theme.BG_CELL_ALT),
            BorderFactory.createEmptyBorder(18, 18, 18, 18),
        )
        var row = 0
        form.add(Theme.section("开机自启动"), gbc(0, row, 2))
        if (!Autostart.isRegistered() && Autostart.command() == null) {
            row++
            form.add(Theme.label("当前从 classes 目录运行，仅打包为 jar 后可注册自启动", Theme.FG_WARN, Theme.FONT_SMALL), gbc(0, row, 2))
        }
        row++
        form.add(autostartBox, gbc(0, row, 2)); row++
        form.add(Theme.section("自动更新"), gbc(0, row, 2)); row++
        form.add(Theme.button("检查更新") { checkUpdate() }, gbc(0, row))
        form.add(Theme.button("清除下载任务") { clearPending() }, gbc(1, row)); row++
        form.add(updateResultLabel, gbc(0, row, 2)); row++
        form.add(Theme.section("时间调试（临时改系统时间测试提醒）"), gbc(0, row, 2)); row++
        form.add(timeModifiedLabel, gbc(0, row, 2)); row++
        form.add(networkTimeLabel, gbc(0, row, 2)); row++
        form.add(JLabel("目标时间（yyyy-MM-dd HH:mm:ss）"), gbc(0, row))
        form.add(targetTimeField, gbc(1, row)); row++
        form.add(Theme.button("修改系统时间") { setSystemTime() }, gbc(0, row))
        form.add(Theme.button("恢复北京时间") { restoreBeijingTime() }, gbc(1, row)); row++
        form.add(Theme.label("注意：改时间需要管理员权限，关窗后请务必恢复，核心会在启动时自动校正残留。", Theme.FG_DIM, Theme.FONT_SMALL), gbc(0, row, 2))
        return JScrollPane(form).apply {
            border = null
            verticalScrollBar.unitIncrement = 16
        }
    }

    private fun refreshTimeState() {
        val modified = runCatching { NativeCore.call("core.time.time_was_modified") == true }.getOrDefault(false)
        timeModifiedLabel.text = if (modified) "上次修改系统时间后未恢复（存在残留标记）" else "系统时间无残留修改标记"
        timeModifiedLabel.foreground = if (modified) Theme.FG_WARN else Theme.FG_OK
        val networkTime = runCatching { NativeCore.call("core.time.get_network_time")?.toString() }.getOrNull()
        networkTimeLabel.text = "网络北京时间：${networkTime?.take(19) ?: "获取失败"}"
    }

    private fun checkUpdate() {
        updateResultLabel.text = "正在检查更新…"
        Thread({
            val result = runCatching { NativeCore.call("update.check", linkedMapOf("force" to true)).asMap() }
            val versions = runCatching { NativeCore.call("update.local_versions").asMap() }
                .getOrDefault(emptyMap())
            SwingUtilities.invokeLater {
                result.fold(
                    onSuccess = { pending ->
                        if (pending.isEmpty()) {
                            updateResultLabel.text = "已是最新版本（引擎 ${versions.str("engine")} / 渲染 ${versions.str("render")}）"
                        } else {
                            updateResultLabel.foreground = Theme.FG_WARN
                            updateResultLabel.text = "发现新版本 ${pending.str("version")}（${pending.str("kind")}）：${pending.str("notes").take(80)}，请到官网下载安装。"
                        }
                    },
                    onFailure = {
                        updateResultLabel.foreground = Theme.FG_DANGER
                        updateResultLabel.text = "检查更新失败：${it.message}"
                    },
                )
            }
        }, "update-check").apply { isDaemon = true }.start()
    }

    private fun clearPending() {
        runCatching { NativeCore.call("update.clear_pending") }
        updateResultLabel.text = "已清除本地下载任务"
        updateResultLabel.foreground = Theme.FG_DIM
    }

    private fun setSystemTime() {
        val target = targetTimeField.text.trim()
        if (target.length < 19) {
            JOptionPane.showMessageDialog(this, "请输入完整时间，如 2027-01-02 09:30:00", "提示", JOptionPane.WARNING_MESSAGE)
            return
        }
        val (ok, message) = authPair("core.time.set_system_time", linkedMapOf("target" to target))
        JOptionPane.showMessageDialog(this, message, "修改系统时间", if (ok) JOptionPane.INFORMATION_MESSAGE else JOptionPane.WARNING_MESSAGE)
        refreshTimeState()
    }

    private fun restoreBeijingTime() {
        val (ok, message) = authPair("core.time.restore_beijing_time", emptyMap())
        JOptionPane.showMessageDialog(this, message, "恢复北京时间", if (ok) JOptionPane.INFORMATION_MESSAGE else JOptionPane.WARNING_MESSAGE)
        refreshTimeState()
    }

    private fun syncPersonalizationEnabled() {
        themeCombo.isEnabled = !followSystemBox.isSelected
        cellWField.isEnabled = !autoFitBox.isSelected
        cellHField.isEnabled = !autoFitBox.isSelected
        navCombo.isEnabled = !autoFitBox.isSelected
    }

    private fun savePersonalization() {
        val cellW = cellWField.text.trim().toIntOrNull() ?: prefs.cellW
        val cellH = cellHField.text.trim().toIntOrNull() ?: prefs.cellH
        val next = Prefs.Personalization(
            followSystem = followSystemBox.isSelected,
            themeMode = if (themeCombo.selectedIndex == 1) "dark" else "light",
            autoFit = autoFitBox.isSelected,
            cellW = cellW.coerceIn(40, 480),
            cellH = cellH.coerceIn(28, 320),
            nav = if (navCombo.selectedIndex == 1) "slide" else "paging",
            longTextMode = if (longTextCombo.selectedIndex == 1) "wrap" else "width",
        )
        runCatching {
            Prefs.save(next)
            prefs = next
            Theme.apply(Prefs.effectiveTheme(next))
            cellWField.text = next.cellW.toString()
            cellHField.text = next.cellH.toString()
        }.onSuccess {
            JOptionPane.showMessageDialog(this, "个性化设置已保存并应用", "提示", JOptionPane.INFORMATION_MESSAGE)
        }.onFailure {
            JOptionPane.showMessageDialog(this, "保存失败：${it.message}", "错误", JOptionPane.ERROR_MESSAGE)
        }
    }

    private fun gbc(x: Int, y: Int, width: Int = 1, fill: Boolean = false) = GridBagConstraints().apply {
        gridx = x
        gridy = y
        gridwidth = width
        anchor = GridBagConstraints.WEST
        insets = Insets(6, 6, 6, 6)
        this.fill = when {
            fill -> GridBagConstraints.BOTH
            width > 1 -> GridBagConstraints.HORIZONTAL
            else -> GridBagConstraints.NONE
        }
    }

    private fun save() {
        val port = portField.text.trim().toIntOrNull()
        if (port == null || port !in 1024..65535) {
            JOptionPane.showMessageDialog(this, "端口需在 1024–65535 之间", "提示", JOptionPane.WARNING_MESSAGE)
            return
        }
        val settings = DataStore.settings()
        settings["lan_port"] = port
        settings["lan_autostart"] = lanAutoBox.isSelected
        settings["floating_ball_hidden"] = !ballAutoBox.isSelected
        val cloudSettings = settings["cloud_api"].asMutableMap()
        cloudSettings["enabled"] = cloudBox.isSelected
        settings["cloud_api"] = cloudSettings
        val ballSettings = settings["floating_ball"].asMutableMap()
        ballSettings["skin"] = skinCombo.selectedIndex + 1
        settings["floating_ball"] = ballSettings
        DataStore.saveSettings(settings)
        if (LanServer.running && LanServer.port != port) {
            LanServer.stop()
            startLan()
        }
        JOptionPane.showMessageDialog(this, "设置已保存", "提示", JOptionPane.INFORMATION_MESSAGE)
        refreshStatus(true)
    }

    private fun startLan() {
        val error = LanServer.start(portField.text.trim().toIntOrNull() ?: LanServer.configuredPort())
        if (error != null) JOptionPane.showMessageDialog(this, error, "启动失败", JOptionPane.ERROR_MESSAGE)
    }

    private fun bindPhone() {
        val phoneId = phoneField.text.trim()
        if (phoneId.isBlank()) {
            JOptionPane.showMessageDialog(this, "请先填写手机设备 ID", "提示", JOptionPane.INFORMATION_MESSAGE)
            return
        }
        val message = CloudService.bindPhone(phoneId)
        JOptionPane.showMessageDialog(this, message, "云端绑定", JOptionPane.INFORMATION_MESSAGE)
    }

    private fun openDataDir() {
        runCatching { Desktop.getDesktop().open(DataStore.dataDir.toFile()) }.onFailure {
            JOptionPane.showMessageDialog(this, DataStore.dataDir.toString(), "数据目录", JOptionPane.INFORMATION_MESSAGE)
        }
    }

    fun tick() {
        if (System.currentTimeMillis() - lastStatusUpdate >= 1000) refreshStatus(false)
    }

    private fun refreshStatus(force: Boolean) {
        if (!force && System.currentTimeMillis() - lastStatusUpdate < 1000) return
        lastStatusUpdate = System.currentTimeMillis()
        val state = ScheduleService.state()
        val classes = allClasses().joinToString("、")
        statusArea.text = buildString {
            appendLine("Kotlin 桌面版 4.1.0.1（引擎 4.1.0）")
            appendLine("数据目录：${DataStore.dataDir}")
            appendLine("已识别班级：$classes")
            appendLine("课节状态：${ScheduleService.stateLine(state)}")
            appendLine("局域网服务：${if (LanServer.running) "运行中 · ${LanServer.url()}" else "未启动"}")
            appendLine("云端同步：${CloudService.status}")
            appendLine("手机端连接：同一 Wi-Fi 下打开上面的地址，或使用原安卓 App 自动发现")
            appendLine("数据文件：student_data.txt / group_data.txt / hygiene_data.txt / overrides.json")
            appendLine("兼容说明：与 Python 版共用同一份数据，手机端接口保持原样")
        }
        statusArea.caretPosition = 0
    }
}
