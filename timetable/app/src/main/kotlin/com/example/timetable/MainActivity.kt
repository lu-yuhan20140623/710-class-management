package com.example.timetable

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.app.Activity          // 新增
import android.app.AlertDialog       // 新增：填写电脑端地址
import android.content.Intent        // 新增：导出时选择保存目录
import android.util.Log              // 新增
import android.widget.EditText       // 新增
import android.widget.Toast          // 新增
import androidx.core.view.ViewCompat          // 新增：系统栏内边距
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.core.view.updatePadding
import org.json.JSONArray            // 新增：解析局域网 JSON
import org.json.JSONObject
import java.io.File                  // 新增
import java.net.HttpURLConnection     // 新增：SSE 长连接
import java.net.URL
import kotlin.math.min

// ============================================================================
// 三、MainActivity —— 顶部导航 + 三个 Tab
// ============================================================================

class MainActivity : Activity() {
    private lateinit var pageContainer: FrameLayout
    private lateinit var schedulePage: View
    private lateinit var scorePage: View
    private lateinit var hygienePage: View
    private lateinit var homeworkPage: View
    private lateinit var tabButtons: List<Button>
    private lateinit var classLabel: TextView
    private lateinit var statusLabel: TextView
    private lateinit var topBar: LinearLayout
    private var currentTab = 0

    private val uiHandler = Handler(Looper.getMainLooper())
    private var pendingSnapshot: JSONObject? = null
    private val renderPending = Runnable {
        pendingSnapshot?.let { renderSnapshot(it) }
    }

    private val prefs by lazy { getSharedPreferences("lan_config", MODE_PRIVATE) }
    private val manager by lazy {
        ConnectionManager(
            this,
            onSnapshot = { json -> runOnUiThread { applySnapshot(json) } },
            onStatus = { text, ok -> runOnUiThread { updateStatus(text, ok) } },
            onApproval = { id, title, detail ->
                runOnUiThread { askApproval(id, title, detail) }
            },
            onBindRequest = { item -> runOnUiThread { askBindRequest(item) } },
            onTeacherRequest = { item -> runOnUiThread { askTeacherRequest(item) } },
        )
    }

    companion object {
        private const val KEY_URL = "server_url"
        internal const val REQ_EXPORT_DIR = 1001
        val PRESET_SUBJECTS = listOf(
            "语文", "数学", "英语", "物理", "化学", "生物",
            "道德与法治", "历史", "地理", "体育", "音乐", "美术",
            "信息技术", "劳动", "心理健康", "班会", "综合实践",
        )
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        RelayLog.init(filesDir)
        requestWindowFeature(android.view.Window.FEATURE_NO_TITLE)
        // targetSdk 36 在 Android 15+ 默认 edge-to-edge，需自行处理系统栏内边距
        WindowCompat.setDecorFitsSystemWindows(window, false)
        try {
            val root = buildRoot()
            setContentView(root)
            applyWindowInsets(root)
            UpdateChecker.check(this, BuildConfig.VERSION_NAME)
        } catch (t: Throwable) {
            showCrash(t)
        }
    }

    /** 系统栏内边距：内容不再被状态栏/导航栏遮挡（targetSdk 36 强制 edge-to-edge）。 */
    private fun applyWindowInsets(root: View) {
        // 状态栏压在蓝色标题栏上 → 用白色图标；导航栏压在浅色页面上 → 用深色图标
        WindowInsetsControllerCompat(window, root).apply {
            isAppearanceLightStatusBars = false
            isAppearanceLightNavigationBars = true
        }
        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or
                        WindowInsetsCompat.Type.displayCutout()
            )
            // 左右/底部留给页面，顶部让蓝色标题栏延伸到状态栏后面
            view.updatePadding(left = bars.left, right = bars.right, bottom = bars.bottom)
            topBar.updatePadding(top = dp2px(14) + bars.top)
            insets
        }
        ViewCompat.requestApplyInsets(root)
    }

    override fun onStart() {
        super.onStart()
        manager.start()
    }

    override fun onStop() {
        manager.stop()
        uiHandler.removeCallbacks(renderPending)
        super.onStop()
    }

    override fun onDestroy() {
        manager.stop()
        uiHandler.removeCallbacks(renderPending)
        super.onDestroy()
    }

    // 收到电脑端推送：200ms 防抖，避免连点加分导致界面狂闪
    private fun applySnapshot(json: JSONObject) {
        if (!::pageContainer.isInitialized) return
        pendingSnapshot = json
        uiHandler.removeCallbacks(renderPending)
        uiHandler.postDelayed(renderPending, 200)
    }

    private fun scrollYOf(view: View?): Int = (view as? ScrollView)?.scrollY ?: 0

    private fun restoreScroll(view: View?, y: Int) {
        if (y <= 0) return
        val scroll = view as? ScrollView ?: return
        scroll.post {
            if (scroll.isAttachedToWindow) scroll.scrollTo(0, y)
        }
    }

    private fun renderSnapshot(json: JSONObject) {
        if (!::pageContainer.isInitialized) return
        AppData.applySnapshot(json)
        classLabel.text = "  ·  ${AppData.className}"
        val via = manager.modeLabel
        updateStatus(
            "已连接 · ${AppData.className}" + if (via.isEmpty()) "" else " · $via",
            true
        )
        rebuildPages()
    }

    // 数据变化后重建页面（当前 Tab 与滚动位置均保持不变）
    private fun rebuildPages() {
        val index = currentTab
        val scrollTops = intArrayOf(
            scrollYOf(schedulePage), scrollYOf(scorePage), scrollYOf(hygienePage)
        )
        pageContainer.removeAllViews()
        schedulePage = buildSchedulePage(this)
        scorePage = buildScorePage(this)
        hygienePage = buildHygienePage(this)
        // 作业页是表单：保持同一个实例，避免刷新快照时清空正在填写的内容
        pageContainer.addView(schedulePage)
        pageContainer.addView(scorePage)
        pageContainer.addView(hygienePage)
        pageContainer.addView(homeworkPage)
        switchPage(index)
        restoreScroll(schedulePage, scrollTops[0])
        restoreScroll(scorePage, scrollTops[1])
        restoreScroll(hygienePage, scrollTops[2])
    }

    private fun askApproval(id: String, title: String, detail: String) {
        if (isFinishing) return
        // 换绑后旧手机在后端被降级为 sub：只读，不能再确认密钥重置
        if (ApiStore.role(this, ApiStore.activeId(this)) == "sub") {
            Toast.makeText(this, "该设备已降级为订阅，不能确认密钥重置", Toast.LENGTH_LONG).show()
            updateStatus("订阅（只读）· 不能确认密钥重置", false)
            return
        }
        val text = (if (title.isBlank()) "电脑端请求重置一个密钥" else title) +
                (if (detail.isBlank()) "" else "\n\n" + detail) +
                "\n\n只有你本人确认时才点击「同意」。"
        try {
            AlertDialog.Builder(this)
                .setTitle("电脑端请求确认")
                .setMessage(text)
                .setPositiveButton("同意") { _, _ ->
                    manager.postDecision(id, true)
                }
                .setNegativeButton("拒绝") { _, _ ->
                    manager.postDecision(id, false)
                }
                .setCancelable(false)
                .show()
        } catch (_: Throwable) {
        }
    }

    /** 电脑端发起绑定：手机上点「同意」后才生效，并切换为只订阅这台电脑。 */
    private fun askBindRequest(item: org.json.JSONObject) {
        if (isFinishing) return
        val pcId = item.optString("pcId")
        val rid = item.optString("requestId")
        if (pcId.isBlank() || rid.isBlank()) return
        val pcName = item.optString("pcName").ifBlank { pcId.take(8) }
        try {
            AlertDialog.Builder(this)
                .setTitle("电脑请求绑定")
                .setMessage("「$pcName」想把本机设为确认设备。\n\n" +
                        "同意后会取消订阅其他电脑，只同步这一台。")
                .setPositiveButton("同意") { _, _ -> decideBind(item, true) }
                .setNegativeButton("拒绝") { _, _ -> decideBind(item, false) }
                .setCancelable(false)
                .show()
        } catch (_: Throwable) {
        }
    }

    private fun decideBind(item: org.json.JSONObject, approve: Boolean) {
        val rid = item.optString("requestId")
        Thread({
            try {
                val res = ApiClient.decide(this, rid, approve)
                runOnUiThread {
                    if (approve && res.optString("status") == "approved") {
                        ApiStore.upsertPc(this, BoundPc(
                            res.optString("pcId"),
                            res.optString("pcName"),
                            res.optString("pcPub"),
                        ))
                        ApiStore.setActive(this, res.optString("pcId"))
                        manager.restart()
                        Toast.makeText(this, "已绑定，开始同步", Toast.LENGTH_SHORT).show()
                    } else {
                        Toast.makeText(this, "已拒绝该电脑的绑定", Toast.LENGTH_SHORT).show()
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    Toast.makeText(this, "绑定结果上报失败：${e.message}",
                        Toast.LENGTH_LONG).show()
                }
            }
        }, "api-bind-decide").apply { isDaemon = true; start() }
    }

    private var lastErrorText = ""

    private fun updateStatus(text: String, ok: Boolean) {
        if (!::statusLabel.isInitialized) return
        // 后端已把本机降级成订阅设备时，状态栏常驻「订阅（只读）」
        val sub = ApiStore.role(this, ApiStore.activeId(this)) == "sub"
        statusLabel.text =
            if (sub && !text.contains("订阅（只读）")) "$text · 订阅（只读）" else text
        statusLabel.setTextColor(
            Color.parseColor(if (ok) "#B9F6CA" else "#FFE0B2")
        )
        // 云同步报错时弹一次详情，避免状态栏截断后看不到原因
        if (!ok && text.startsWith("云同步异常") && text != lastErrorText) {
            lastErrorText = text
            showSyncError(text)
        }
    }

    private fun showSyncError(message: String) {
        if (isFinishing) return
        val tail = RelayLog.read().lines().filter { it.isNotBlank() }
            .takeLast(8).joinToString("\n")
        try {
            AlertDialog.Builder(this)
                .setTitle("云同步失败")
                .setMessage(message + "\n\n最近日志：\n" + tail)
                .setPositiveButton("知道了", null)
                .setNeutralButton("完整日志") { _, _ -> showRelayLog() }
                .show()
        } catch (_: Throwable) {
        }
    }

    // 连接设置：电脑地址（可选）+ Gitee 云同步
    private fun showSettingsDialog() {
        val cfg = manager.cloudConfig()
        val pad = dp2px(16)

        fun field(hintText: String, value: String): EditText = EditText(this).apply {
            hint = hintText
            setText(value)
            setSingleLine()
            setTextColor(Color.parseColor("#1A1A2E"))
            setPadding(pad, dp2px(6), pad, dp2px(6))
        }

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp2px(8), pad, 0)
        }
        val eLan = field("电脑地址（可留空）http://192.168.1.23:8765", manager.lanUrl())
        val eLanPc = field("局域网电脑 ID（首次连接需配对）", manager.lanPcId())
        val eRepo = field("Gitee 仓库 用户名/仓库名", "${cfg.owner}/${cfg.repo}")
        val eBranch = field("分支", cfg.branch)
        val eToken = field("Gitee 访问令牌", cfg.token)
        listOf(eLan, eLanPc, eRepo, eBranch, eToken).forEach { layout.addView(it) }
        layout.addView(Button(this).apply {
            text = "🔗 请求局域网连接"
            isAllCaps = false
            setOnClickListener {
                val url = normalizeUrl(eLan.text.toString())
                val pcId = eLanPc.text.toString().trim()
                manager.saveLanUrl(url)
                manager.saveLanPcId(pcId)
                Toast.makeText(this@MainActivity, "等待电脑端确认…", Toast.LENGTH_SHORT).show()
                updateStatus("等待电脑端确认…", false)
                manager.pairLan(pcId) { ok, msg ->
                    runOnUiThread {
                        updateStatus(msg, ok)
                        Toast.makeText(this@MainActivity, msg, Toast.LENGTH_LONG).show()
                    }
                }
            }
        })
        layout.addView(TextView(this).apply {
            text = "所有同步都必须先绑定电脑：\n" +
                    "· 手机端可输入电脑 ID 直接订阅它的数据与作业，可添加多台、随时切换；\n" +
                    "· 电脑端「手机绑定」里填本机设备 ID 后，本机成为重置密钥确认设备，修改需教师密钥。"
            setTextColor(Color.parseColor("#707080"))
            textSizeSp(11)
            setPadding(pad, dp2px(8), pad, 0)
        })
        layout.addView(Button(this).apply {
            text = "📱 云端绑定（官网后端）"
            isAllCaps = false
            setOnClickListener { showBindingDialog() }
        })

        AlertDialog.Builder(this)
            .setTitle("连接设置")
            .setView(ScrollView(this).apply { addView(layout) })
            .setPositiveButton("保存并连接") { _, _ ->
                val lan = normalizeUrl(eLan.text.toString())
                val repoRaw = eRepo.text.toString().trim().trim('/')
                if (repoRaw.isNotBlank() && !repoRaw.contains("/")) {
                    Toast.makeText(this, "仓库要填成 用户名/仓库名", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val cloud = CloudConfig(
                    owner = repoRaw.substringBefore("/", ""),
                    repo = repoRaw.substringAfter("/", ""),
                    branch = eBranch.text.toString().trim().ifEmpty { "master" },
                    token = eToken.text.toString().trim(),
                )
                manager.saveConfig(lan, cloud)
                manager.saveLanPcId(eLanPc.text.toString())
                manager.restart()
                updateStatus("连接中…", false)
            }
            .setNegativeButton("取消", null)
            .setNeutralButton("同步日志") { _, _ -> showRelayLog() }
            .show()
    }

    /** 云端绑定：显示本机设备 ID，由电脑端输入并发起，本机弹窗确认。 */
    private fun showBindingDialog() {
        val pad = dp2px(16)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp2px(8), pad, 0)
        }

        fun tip(text: String, color: String = "#707080", size: Int = 11) =
            TextView(this).apply {
                this.text = text
                setTextColor(Color.parseColor(color))
                textSizeSp(size)
                setPadding(pad, dp2px(6), pad, dp2px(2))
            }

        val eBase = EditText(this).apply {
            hint = "服务器地址"
            setText(ApiStore.base(this@MainActivity))
            setSingleLine()
            setTextColor(Color.parseColor("#1A1A2E"))
            setPadding(pad, dp2px(6), pad, dp2px(6))
        }
        val idView = TextView(this).apply {
            val id = ApiStore.deviceId(this@MainActivity)
            text = if (id.isBlank()) "正在注册…" else id
            setTextColor(Color.parseColor("#1A1A2E"))
            textSizeSp(13)
            setTextIsSelectable(true)
            setPadding(pad, dp2px(6), pad, dp2px(6))
        }
        val progress = tip("", "#1B5E8C", 12)
        val pcBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        if (ApiStore.deviceId(this).isBlank()) {
            // 打开设置时顺手把设备注册上，省得用户等
            Thread({
                try {
                    ApiClient.inbox(this)
                    runOnUiThread { idView.text = ApiStore.deviceId(this) }
                } catch (_: Exception) {
                    runOnUiThread { idView.text = "注册失败，请检查网络后重开设置" }
                }
            }, "api-register").apply { isDaemon = true; start() }
        }

        fun renderPcs() {
            pcBox.removeAllViews()
            val pcs = ApiStore.pcs(this)
            if (pcs.isEmpty()) {
                pcBox.addView(tip("还没有绑定任何电脑"))
                return
            }
            pcBox.addView(tip("接收谁的数据（点一下切换）"))
            val active = ApiStore.activeId(this)
            pcs.forEach { pc ->
                val label = pc.name.ifBlank { pc.id.take(8) }
                // 换绑后旧手机在后端是 sub：列表里标出「订阅（只读）」
                val sub = ApiStore.role(this, pc.id) == "sub"
                pcBox.addView(Button(this).apply {
                    text = (if (pc.id == active) "✓ $label" else label) +
                            if (sub) " · 订阅（只读）" else ""
                    isAllCaps = false
                    textSizeSp(13)
                    setOnClickListener {
                        ApiStore.setActive(this@MainActivity, pc.id)
                        manager.restart()
                        renderPcs()
                        progress.text = "已切换到「$label」"
                    }
                })
            }
        }

        layout.addView(tip("服务器地址"))
        layout.addView(eBase)
        layout.addView(tip("本机设备 ID（电脑端输入它后，本机成为该电脑的重置密钥确认设备）"))
        layout.addView(idView)
        layout.addView(Button(this).apply {
            text = "复制设备 ID"
            isAllCaps = false
            setOnClickListener {
                val id = ApiStore.deviceId(this@MainActivity)
                if (id.isBlank()) {
                    progress.text = "还没有注册成功，请检查网络"
                    return@setOnClickListener
                }
                val cm = getSystemService(CLIPBOARD_SERVICE) as android.content.ClipboardManager
                cm.setPrimaryClip(android.content.ClipData.newPlainText("deviceId", id))
                progress.text = "已复制，去电脑端粘贴即可"
            }
        })
        val ePcId = EditText(this).apply {
            hint = "输入电脑 ID（订阅它的数据与作业）"
            setSingleLine()
            setTextColor(Color.parseColor("#1A1A2E"))
            setPadding(pad, dp2px(6), pad, dp2px(6))
        }
        layout.addView(tip("添加电脑：输入电脑端「设置 → 手机绑定」里显示的电脑 ID，可添加多台并随时切换"))
        layout.addView(ePcId)
        layout.addView(Button(this).apply {
            text = "添加这台电脑"
            isAllCaps = false
            setOnClickListener {
                val pcId = ePcId.text.toString().trim()
                if (pcId.isBlank()) {
                    progress.text = "请先输入电脑 ID"
                    return@setOnClickListener
                }
                progress.text = "正在添加…"
                Thread({
                    try {
                        val res = ApiClient.subscribe(this@MainActivity, pcId)
                        val realId = res.optString("pcId").ifBlank { pcId }
                        runOnUiThread {
                            ApiStore.upsertPc(this@MainActivity, BoundPc(
                                realId,
                                res.optString("pcName"),
                                res.optString("pcPub"),
                            ))
                            ApiStore.setActive(this@MainActivity, realId)
                            ePcId.setText("")
                            progress.text = "已添加，开始接收它的数据与作业"
                            manager.restart()
                            renderPcs()
                        }
                    } catch (e: Exception) {
                        runOnUiThread { progress.text = "添加失败：${e.message}" }
                    }
                }, "api-subscribe").apply { isDaemon = true; start() }
            }
        })
        layout.addView(Button(this).apply {
            text = "保存服务器地址"
            isAllCaps = false
            setOnClickListener {
                ApiStore.setBase(
                    this@MainActivity,
                    eBase.text.toString().trim().trimEnd('/')
                        .ifBlank { ApiStore.DEFAULT_BASE })
                progress.text = "服务器地址已保存"
                manager.restart()
            }
        })
        layout.addView(progress)
        layout.addView(pcBox)
        layout.addView(Button(this).apply {
            text = "🏫 班级与成员（班级 ID / 审批 / 家长账号）"
            isAllCaps = false
            setOnClickListener { showClassDialog() }
        })

        renderPcs()
        AlertDialog.Builder(this)
            .setTitle("云端绑定")
            .setView(ScrollView(this).apply { addView(layout) })
            .setPositiveButton("关闭", null)
            .setNeutralButton("解绑当前") { _, _ ->
                val id = ApiStore.activeId(this)
                if (id.isNotBlank()) {
                    ApiStore.removePc(this, id)
                    manager.restart()
                    Toast.makeText(this, "已解绑", Toast.LENGTH_SHORT).show()
                }
            }
            .show()
    }

    // ---------------- 3.0.0 班级 / 班主任管理 ----------------
    private fun tipView(text: String, size: Int = 11, color: String = "#707080"): TextView =
        TextView(this).apply {
            this.text = text
            setTextColor(Color.parseColor(color))
            textSizeSp(size)
            setPadding(dp2px(16), dp2px(4), dp2px(16), dp2px(2))
        }

    /** 班主任收到老师的加入 / 改科目申请（有效期 1 小时）。 */
    private fun askTeacherRequest(item: org.json.JSONObject) {
        if (isFinishing) return
        val rid = item.optString("requestId")
        if (rid.isBlank()) return
        val join = item.optString("kind") != "subject"
        val who = item.optString("phoneName").ifBlank { "一台设备" }
        if (join) {
            val spinner = android.widget.Spinner(this).apply {
                adapter = android.widget.ArrayAdapter(
                    this@MainActivity, android.R.layout.simple_spinner_dropdown_item,
                    PRESET_SUBJECTS,
                )
            }
            val custom = EditText(this).apply { hint = "自定义学科（可选）" }
            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp2px(16), dp2px(8), dp2px(16), 0)
                addView(spinner)
                addView(custom)
            }
            AlertDialog.Builder(this)
                .setTitle("老师申请加入班级")
                .setMessage("$who 申请加入「${item.optString("className")}」。\n同意后请为该老师选择学科，申请 1 小时内有效。")
                .setView(box)
                .setPositiveButton("同意") { _, _ ->
                    val subject = custom.text.toString().trim()
                        .ifBlank { spinner.selectedItem?.toString() ?: "" }
                    if (subject.isBlank()) {
                        Toast.makeText(this, "请先选择学科", Toast.LENGTH_SHORT).show()
                        return@setPositiveButton
                    }
                    decideTeacher(rid, true, subject)
                }
                .setNegativeButton("拒绝") { _, _ -> decideTeacher(rid, false, "") }
                .setCancelable(false)
                .show()
        } else {
            AlertDialog.Builder(this)
                .setTitle("老师申请更换学科")
                .setMessage("$who 申请把学科改为「${item.optString("subject")}」。")
                .setPositiveButton("同意") { _, _ -> decideTeacher(rid, true, item.optString("subject")) }
                .setNegativeButton("拒绝") { _, _ -> decideTeacher(rid, false, "") }
                .setCancelable(false)
                .show()
        }
    }

    private fun decideTeacher(rid: String, approve: Boolean, subject: String) {
        Thread({
            try {
                ApiClient.decideTeacher(this, rid, approve, subject)
                runOnUiThread {
                    Toast.makeText(this, if (approve) "已同意" else "已拒绝", Toast.LENGTH_SHORT).show()
                    manager.restart()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    Toast.makeText(this, "审批失败：${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }, "teacher-decide").apply { isDaemon = true; start() }
    }

    private fun roleText(): String {
        val role = ApiStore.classRole(this)
        val subject = ApiStore.classSubject(this)
        return when (role) {
            "head" -> "班主任 · 学科 ${subject.ifBlank { "未设置" }}"
            "teacher" -> "任课老师 · 学科 ${subject.ifBlank { "未设置" }}"
            "parent" -> "家长"
            else -> "尚未加入班级"
        }
    }

    private fun showClassDialog() {
        val pad = dp2px(16)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp2px(8), pad, 0)
        }
        val eClass = EditText(this).apply {
            hint = "班级 ID（如 7K2M9Q）"
            setText(ApiStore.classId(this@MainActivity))
            setSingleLine()
            setTextColor(Color.parseColor("#1A1A2E"))
            setPadding(pad, dp2px(6), pad, dp2px(6))
        }
        val info = tipView("当前身份：${roleText()}", 12, "#1B5E8C")
        layout.addView(tipView("班级 ID 由电脑端生成，在电脑端「设置 → 手机绑定」里可以复制。"))
        layout.addView(eClass)
        layout.addView(info)
        layout.addView(Button(this).apply {
            text = "申请加入班级"
            isAllCaps = false
            setOnClickListener {
                val classId = eClass.text.toString().trim()
                if (classId.isBlank()) {
                    info.text = "请先输入班级 ID"
                    return@setOnClickListener
                }
                info.text = "正在提交…"
                Thread({
                    try {
                        val res = ApiClient.classJoin(this@MainActivity, classId)
                        runOnUiThread {
                            val pcId = res.optString("pcId")
                            if (pcId.isNotBlank()) {
                                ApiStore.upsertPc(
                                    this@MainActivity,
                                    BoundPc(pcId, res.optString("className"), res.optString("pcPub")),
                                )
                                ApiStore.setActive(this@MainActivity, pcId)
                            }
                            ApiStore.setClassInfo(
                                this@MainActivity,
                                res.optString("classId").ifBlank { classId },
                                res.optString("status"),
                                res.optString("subject"),
                                pcId,
                            )
                            info.text = when (res.optString("status")) {
                                "pending" -> "已提交，等待班主任批准（1 小时内）"
                                "head" -> "你是班主任，记得设置自己的学科"
                                else -> "已加入班级"
                            }
                            manager.restart()
                        }
                    } catch (e: Exception) {
                        runOnUiThread { info.text = "申请失败：${e.message}" }
                    }
                }, "class-join").apply { isDaemon = true; start() }
            }
        })
        layout.addView(Button(this).apply {
            text = "设置我的学科"
            isAllCaps = false
            setOnClickListener {
                showSubjectPicker("我的学科", ApiStore.classSubject(this@MainActivity)) { subject ->
                    val classId = ApiStore.classId(this@MainActivity)
                    if (classId.isBlank()) {
                        info.text = "请先加入班级"
                        return@showSubjectPicker
                    }
                    Thread({
                        try {
                            val res = ApiClient.setClassSubject(this@MainActivity, classId, subject)
                            runOnUiThread {
                                info.text = if (res.optString("status") == "pending")
                                    "已提交申请，等待班主任同意"
                                else "学科已保存：$subject"
                                manager.restart()
                            }
                        } catch (e: Exception) {
                            runOnUiThread { info.text = "保存失败：${e.message}" }
                        }
                    }, "class-subject").apply { isDaemon = true; start() }
                }
            }
        })
        layout.addView(Button(this).apply {
            text = "班主任管理（审批 / 老师 / 家长账号）"
            isAllCaps = false
            setOnClickListener {
                if (ApiStore.classRole(this@MainActivity) != "head") {
                    Toast.makeText(this@MainActivity, "只有班主任可以管理班级", Toast.LENGTH_SHORT).show()
                } else {
                    showClassManage()
                }
            }
        })
        AlertDialog.Builder(this)
            .setTitle("班级与成员")
            .setView(ScrollView(this).apply { addView(layout) })
            .setPositiveButton("关闭", null)
            .show()
    }

    private fun showSubjectPicker(title: String, current: String, onPick: (String) -> Unit) {
        val spinner = android.widget.Spinner(this).apply {
            val items = PRESET_SUBJECTS.toMutableList()
            if (current.isNotBlank() && !items.contains(current)) items.add(0, current)
            adapter = android.widget.ArrayAdapter(
                this@MainActivity, android.R.layout.simple_spinner_dropdown_item, items,
            )
        }
        val custom = EditText(this).apply {
            hint = "自定义学科（可留空）"
            setText(current)
            setSingleLine()
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp2px(16), dp2px(8), dp2px(16), 0)
            addView(spinner)
            addView(custom)
        }
        AlertDialog.Builder(this)
            .setTitle(title)
            .setView(box)
            .setPositiveButton("保存") { _, _ ->
                val subject = custom.text.toString().trim()
                    .ifBlank { spinner.selectedItem?.toString() ?: "" }
                if (subject.isNotBlank()) onPick(subject)
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun showClassManage() {
        val classId = ApiStore.classId(this)
        if (classId.isBlank()) {
            Toast.makeText(this, "班级 ID 还没生成，请先绑定电脑", Toast.LENGTH_LONG).show()
            return
        }
        Toast.makeText(this, "正在加载班级成员…", Toast.LENGTH_SHORT).show()
        Thread({
            var me: org.json.JSONObject? = null
            var parents: org.json.JSONArray? = null
            var students: org.json.JSONArray? = null
            var error = ""
            try {
                me = ApiClient.classMe(this, classId)
                parents = ApiClient.parents(this, classId)
                students = ApiClient.classLookup(this, classId).optJSONArray("students")
            } catch (e: Exception) {
                error = e.message ?: "网络异常"
            }
            runOnUiThread {
                if (error.isNotBlank()) {
                    Toast.makeText(this, "加载失败：$error", Toast.LENGTH_LONG).show()
                    return@runOnUiThread
                }
                buildManageDialog(
                    classId, me, parents ?: org.json.JSONArray(),
                    students ?: org.json.JSONArray(),
                )
            }
        }, "class-manage").apply { isDaemon = true; start() }
    }

    private fun buildManageDialog(
        classId: String,
        me: org.json.JSONObject?,
        parents: org.json.JSONArray,
        students: org.json.JSONArray,
    ) {
        val pad = dp2px(16)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp2px(8), pad, dp2px(8))
        }
        layout.addView(
            tipView(
                "班级 ID：$classId · 我的学科：${me?.optString("subject").orEmpty().ifBlank { "未设置" }}",
                12, "#1B5E8C",
            )
        )

        layout.addView(tipView("老师（长按可移除）", 13, "#1A1A2E"))
        val teachers = me?.optJSONArray("teachers") ?: org.json.JSONArray()
        if (teachers.length() == 0) {
            layout.addView(tipView("还没有其他老师"))
        } else {
            for (i in 0 until teachers.length()) {
                val t = teachers.optJSONObject(i) ?: continue
                val phoneId = t.optString("phoneId")
                val name = t.optString("name").ifBlank { "老师" }
                val subject = t.optString("subject")
                layout.addView(Button(this).apply {
                    text = "$name · ${subject.ifBlank { "未设学科" }}（点此改学科）"
                    isAllCaps = false
                    textSizeSp(12)
                    setOnClickListener {
                        showSubjectPicker("修改 $name 的学科", subject) { picked ->
                            Thread({
                                try {
                                    ApiClient.setTeacherSubject(
                                        this@MainActivity, classId, phoneId, picked,
                                    )
                                    runOnUiThread { showClassManage() }
                                } catch (e: Exception) {
                                    runOnUiThread {
                                        Toast.makeText(
                                            this@MainActivity, "修改失败：${e.message}",
                                            Toast.LENGTH_LONG,
                                        ).show()
                                    }
                                }
                            }, "teacher-subject").apply { isDaemon = true; start() }
                        }
                    }
                    setOnLongClickListener {
                        AlertDialog.Builder(this@MainActivity)
                            .setTitle("移除老师")
                            .setMessage("确定把「$name」移出班级？")
                            .setPositiveButton("移除") { _, _ ->
                                Thread({
                                    try {
                                        ApiClient.removeTeacher(this@MainActivity, classId, phoneId)
                                        runOnUiThread { showClassManage() }
                                    } catch (e: Exception) {
                                        runOnUiThread {
                                            Toast.makeText(
                                                this@MainActivity, "移除失败：${e.message}",
                                                Toast.LENGTH_LONG,
                                            ).show()
                                        }
                                    }
                                }, "teacher-remove").apply { isDaemon = true; start() }
                            }
                            .setNegativeButton("取消", null)
                            .show()
                        true
                    }
                })
            }
        }

        layout.addView(tipView("家长账号（每个密钥只能登录一台设备）", 13, "#1A1A2E"))
        if (parents.length() == 0) {
            layout.addView(tipView("还没有家长账号，在下面选择学生生成密钥"))
        } else {
            for (i in 0 until parents.length()) {
                val a = parents.optJSONObject(i) ?: continue
                val accountId = a.optString("accountId")
                val who = (a.optString("studentName").ifBlank { a.optString("sid") }) +
                        " · " + a.optString("name").ifBlank { "家长" }
                layout.addView(
                    tipView(
                        "$who\n密钥：${a.optString("key")}" +
                                if (a.optBoolean("bound")) " · 已绑定设备" else " · 未登录",
                        12, "#33566e",
                    )
                )
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                if (a.optBoolean("bound")) {
                    row.addView(Button(this).apply {
                        text = "解绑"
                        isAllCaps = false
                        textSizeSp(11)
                        setOnClickListener {
                            Thread({
                                try {
                                    ApiClient.unbindParent(this@MainActivity, classId, accountId)
                                    runOnUiThread { showClassManage() }
                                } catch (e: Exception) {
                                    runOnUiThread {
                                        Toast.makeText(
                                            this@MainActivity, "解绑失败：${e.message}",
                                            Toast.LENGTH_LONG,
                                        ).show()
                                    }
                                }
                            }, "parent-unbind").apply { isDaemon = true; start() }
                        }
                    })
                }
                row.addView(Button(this).apply {
                    text = "删除"
                    isAllCaps = false
                    textSizeSp(11)
                    setTextColor(Color.parseColor("#C62828"))
                    setOnClickListener {
                        Thread({
                            try {
                                ApiClient.deleteParent(this@MainActivity, classId, accountId)
                                runOnUiThread { showClassManage() }
                            } catch (e: Exception) {
                                runOnUiThread {
                                    Toast.makeText(
                                        this@MainActivity, "删除失败：${e.message}",
                                        Toast.LENGTH_LONG,
                                    ).show()
                                }
                            }
                        }, "parent-delete").apply { isDaemon = true; start() }
                    }
                })
                layout.addView(row)
            }
        }

        layout.addView(tipView("新增家长账号", 13, "#1A1A2E"))
        val names = ArrayList<String>()
        val sids = ArrayList<String>()
        for (i in 0 until students.length()) {
            val s = students.optJSONObject(i) ?: continue
            sids.add(s.optString("sid"))
            names.add(s.optString("name") + "（" + s.optString("sid") + "）")
        }
        val spinner = android.widget.Spinner(this).apply {
            adapter = android.widget.ArrayAdapter(
                this@MainActivity, android.R.layout.simple_spinner_dropdown_item,
                if (names.isEmpty()) listOf("暂无学生名单") else names,
            )
        }
        val nameBox = EditText(this).apply { hint = "备注，如：爸爸 / 妈妈" }
        layout.addView(spinner)
        layout.addView(nameBox)
        layout.addView(Button(this).apply {
            text = "生成家长密钥"
            isAllCaps = false
            setOnClickListener {
                if (sids.isEmpty()) {
                    Toast.makeText(
                        this@MainActivity, "还没有学生名单，请先在电脑端维护学生",
                        Toast.LENGTH_LONG,
                    ).show()
                    return@setOnClickListener
                }
                val index = spinner.selectedItemPosition.coerceIn(0, sids.size - 1)
                val account = org.json.JSONObject()
                    .put("sid", sids[index])
                    .put("name", nameBox.text.toString().trim())
                Thread({
                    try {
                        val created = ApiClient.createParents(
                            this@MainActivity, classId, org.json.JSONArray().put(account),
                        )
                        val first = created.optJSONObject(0)
                        runOnUiThread {
                            if (first != null) {
                                AlertDialog.Builder(this@MainActivity)
                                    .setTitle("家长密钥已生成")
                                    .setMessage(
                                        "学生：${first.optString("studentName")}\n密钥：${first.optString("key")}" +
                                                "\n\n把密钥发给家长：家长端输入班级 ID、选择这个学生、再输入密钥。"
                                    )
                                    .setPositiveButton("知道了") { _, _ -> showClassManage() }
                                    .show()
                            }
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            Toast.makeText(
                                this@MainActivity, "生成失败：${e.message}", Toast.LENGTH_LONG,
                            ).show()
                        }
                    }
                }, "parent-create").apply { isDaemon = true; start() }
            }
        })

        AlertDialog.Builder(this)
            .setTitle("班主任管理")
            .setView(ScrollView(this).apply { addView(layout) })
            .setPositiveButton("关闭", null)
            .show()
    }

    /** 云同步诊断日志：只读展示，方便排查“写入失败”这类问题。 */
    private fun showRelayLog() {
        val tv = TextView(this).apply {
            text = RelayLog.read()
            textSizeSp(10)
            setTextIsSelectable(true)
            setTextColor(Color.parseColor("#1A1A2E"))
            setPadding(dp2px(12), dp2px(8), dp2px(12), dp2px(8))
        }
        val scroll = ScrollView(this).apply { addView(tv) }
        AlertDialog.Builder(this)
            .setTitle("云同步日志")
            .setView(scroll)
            .setPositiveButton("关闭", null)
            .setNeutralButton("清空") { _, _ -> RelayLog.clear() }
            .show()
    }

    private fun normalizeUrl(raw: String): String {
        var url = raw.trim()
        if (url.isEmpty()) return ""
        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            url = "http://$url"
        }
        url = url.trimEnd('/')
        // 只填了 IP 没填端口时，补上电脑端默认端口
        if (!url.substringAfter("://").contains(":")) {
            url = "$url:8765"
        }
        return url
    }

    // 把崩溃信息显示在屏幕上，防止直接闪退
    private fun showCrash(t: Throwable) {
        val msg = android.util.Log.getStackTraceString(t)
        // 顺便存一份到本地文件
        try {
            val file = java.io.File(filesDir, "crash.txt")
            file.writeText(msg)
        } catch (e: Exception) {
        }

        val tv = TextView(this).apply {
            text = msg
            setTextColor(android.graphics.Color.RED)
            textSize = 10f
            setPadding(20, 100, 20, 20)
            setTextIsSelectable(true) // 允许长按复制报错文本
        }
        // 用 ScrollView 包裹，防止报错太长看不全
        val scroll = ScrollView(this).apply { addView(tv) }
        setContentView(scroll)
    }
    private fun buildRoot(): View {
        val ctx = this
        val root = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#F5F6FA"))
        }

        topBar = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(Color.parseColor("#1B5E8C"))
            setPadding(ctx.dp2px(16), ctx.dp2px(14), ctx.dp2px(16), ctx.dp2px(6))
            elevation = ctx.dp2px(4).toFloat()
        }
        topBar.addView(TextView(ctx).apply {
            text = "课程表管理"; setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD; textSizeSp(20)
        })
        classLabel = TextView(ctx).apply {
            text = "  ·  ${AppData.className}"
            setTextColor(Color.parseColor("#B0D4EA")); textSizeSp(13)
        }
        topBar.addView(classLabel)
        statusLabel = TextView(ctx).apply {
            text = "未连接"
            setTextColor(Color.parseColor("#FFE0B2")); textSizeSp(11)
            gravity = Gravity.END
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(ctx.dp2px(8), 0, 0, 0)
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { showSettingsDialog() }
        }
        topBar.addView(statusLabel)
        topBar.addView(TextView(ctx).apply {
            text = "⇩ 导出"; setTextColor(Color.WHITE); textSizeSp(13)
            setPadding(ctx.dp2px(10), 0, 0, 0)
            setOnClickListener { startExportFlow(this@MainActivity) }
        })
        root.addView(topBar)

        val tabBar = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(Color.parseColor("#1B5E8C"))
            setPadding(0, 0, 0, ctx.dp2px(10))
        }
        tabButtons = listOf(
            makeTabButton("📅 课表", 0),
            makeTabButton("⭐ 积分", 1),
            makeTabButton("🧹 卫生", 2),
            makeTabButton("📝 作业", 3),
        )
        tabButtons.forEach { tabBar.addView(it) }
        root.addView(tabBar)

        pageContainer = FrameLayout(ctx).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        root.addView(pageContainer)

        schedulePage = buildSchedulePage(ctx)
        scorePage    = buildScorePage(ctx)
        hygienePage  = buildHygienePage(ctx)
        homeworkPage = buildHomeworkPage(ctx)
        pageContainer.addView(schedulePage)
        pageContainer.addView(scorePage)
        pageContainer.addView(hygienePage)
        pageContainer.addView(homeworkPage)

        switchPage(0)
        return root
    }

    private fun makeTabButton(text: String, index: Int): Button {
        val ctx = this
        return Button(ctx).apply {
            this.text = text; tag = index; setTextColor(Color.WHITE)
            textSizeSp(14); typeface = Typeface.DEFAULT_BOLD
            setPadding(ctx.dp2px(8), ctx.dp2px(8), ctx.dp2px(8), ctx.dp2px(8))
            setBackgroundColor(Color.TRANSPARENT); background = null
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { switchPage(index) }; isAllCaps = false
        }
    }

    private fun switchPage(index: Int) {
        currentTab = index
        schedulePage.visibility = if (index == 0) View.VISIBLE else View.GONE
        scorePage.visibility    = if (index == 1) View.VISIBLE else View.GONE
        hygienePage.visibility  = if (index == 2) View.VISIBLE else View.GONE
        homeworkPage.visibility = if (index == 3) View.VISIBLE else View.GONE
        tabButtons.forEachIndexed { i, btn ->
            val selected = i == index
            btn.setTextColor(if (selected) Color.parseColor("#FFD54F") else Color.parseColor("#C0DBEE"))
            btn.typeface = if (selected) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
        }
    }

    // 导出：系统文件选择器返回目标目录
    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == HomeworkPicker.REQ_IMAGES && resultCode == Activity.RESULT_OK) {
            val uris = ArrayList<android.net.Uri>()
            val clip = data?.clipData
            if (clip != null) {
                for (i in 0 until clip.itemCount) {
                    clip.getItemAt(i)?.uri?.let { uris.add(it) }
                }
            } else {
                data?.data?.let { uris.add(it) }
            }
            HomeworkPicker.onPicked?.invoke(uris)
            return
        }
        if (requestCode == REQ_EXPORT_DIR && resultCode == Activity.RESULT_OK) {
            val uri = data?.data ?: return
            try {
                contentResolver.takePersistableUriPermission(
                    uri,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                )
            } catch (_: Throwable) {
            }
            runExport(this, uri)
        }
    }
}
