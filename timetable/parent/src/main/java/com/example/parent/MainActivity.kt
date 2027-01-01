package com.example.parent

import android.app.Activity
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.ArrayAdapter
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs
import kotlin.math.max

/**
 * 家长端：班级 ID + 学生 + 密钥登录，
 * 只显示自己孩子与所属小组的课表、积分、卫生和排名。
 */
class MainActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())

    private lateinit var root: LinearLayout
    private lateinit var topBar: LinearLayout
    private lateinit var classLabel: TextView
    private lateinit var statusLabel: TextView
    private lateinit var tabsRow: LinearLayout
    private lateinit var pages: FrameLayout
    private lateinit var loginPage: ScrollView
    private lateinit var schedulePage: ScrollView
    private lateinit var scorePage: ScrollView
    private lateinit var hygienePage: ScrollView
    private var tabButtons: List<TextView> = emptyList()
    private var currentTab = 0

    @Volatile
    private var polling = false
    private var thread: Thread? = null
    // 快照推送长连接：收到事件只是唤醒轮询线程立刻拉一次
    private var streamThread: Thread? = null
    private var streamConn: java.net.HttpURLConnection? = null
    @Volatile
    private var streamGen = 0
    @Volatile
    private var streamOnline = false
    private var lastSnap: JSONObject? = null
    private var lastError = ""
    // 条件拉取：带上次的版本号，服务端未变化时不再下发整份密文
    @Volatile
    private var lastSnapAt = 0L
    private var lastSnapEtag = ""
    private var errorStreak = 0

    // 登录页控件
    private lateinit var inClass: EditText
    private lateinit var inKey: EditText
    private lateinit var inLan: EditText
    private lateinit var lanToggle: CheckBox
    private lateinit var studentSpinner: Spinner
    private lateinit var loginMsg: TextView
    private var students: JSONArray = JSONArray()

    companion object {
        private val DAYS = listOf("周一", "周二", "周三", "周四", "周五")
        private val SUBJECT_COLORS = mapOf(
            "语文" to "#E3F2FD", "数学" to "#E8EAF6", "英语" to "#FCE4EC",
            "物理" to "#E0F2F1", "化学" to "#FFF3E0", "生物" to "#E6F4EA",
            "道德与法治" to "#E8EAF6", "历史" to "#FFEBEE", "地理" to "#E0F2F1",
            "体育" to "#E8F5E9", "音乐" to "#FFF8E1", "美术" to "#F3E5F5",
            "信息技术" to "#E0F7FA", "劳动" to "#F1F8E9", "班会" to "#FFF3E0",
            "午间小练" to "#FFF8E1",
        )
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 核心加载失败只降级（加解密会抛错），不阻断界面启动
        runCatching { NativeCore.init(applicationContext) }
        requestWindowFeature(android.view.Window.FEATURE_NO_TITLE)
        root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.setBackgroundColor(Color.parseColor("#F5F6FA"))
        topBar = buildTopBar()
        root.addView(topBar)
        pages = FrameLayout(this)
        root.addView(pages, ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        loginPage = buildLoginPage()
        schedulePage = ScrollView(this)
        scorePage = ScrollView(this)
        hygienePage = ScrollView(this)
        listOf(loginPage, schedulePage, scorePage, hygienePage).forEach {
            pages.addView(it, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT))
        }
        setContentView(root)
        if (ParentStore.loggedIn(this)) {
            enterMain()
        } else {
            showLogin()
            updateStatus("请输入班级 ID 与密钥登录", false)
        }
    }

    override fun onDestroy() {
        polling = false
        stopStream()
        super.onDestroy()
    }

    // ---------------- 顶部栏 ----------------
    private fun buildTopBar(): LinearLayout {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#1B5E8C"))
            setPadding(dp(14), dp(12), dp(14), dp(8))
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        row.addView(tv("家长端", 18, "#FFFFFF", true))
        classLabel = tv("", 12, "#B0D4EA")
        classLabel.setSingleLine(true)
        row.addView(classLabel, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            .apply { marginStart = dp(8) })
        row.addView(tvButton("退出", "#FFFFFF") { logout() })
        bar.addView(row)
        statusLabel = tv("正在连接…", 11, "#FFE0B2")
        statusLabel.setPadding(0, dp(2), 0, dp(6))
        statusLabel.setOnClickListener { refreshNow() }
        bar.addView(statusLabel)
        tabsRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        listOf("📅 课表", "⭐ 积分", "🧹 卫生").forEachIndexed { index, name ->
            val tab = tv(name, 14, "#C0DBEE", false)
            tab.gravity = Gravity.CENTER
            tab.setPadding(0, dp(8), 0, dp(8))
            tab.setOnClickListener { selectTab(index) }
            tabsRow.addView(tab, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            tabButtons = tabButtons + tab
        }
        bar.addView(tabsRow)
        topBar = bar
        return bar
    }

    private fun selectTab(index: Int) {
        currentTab = index
        tabButtons.forEachIndexed { i, tab ->
            tab.setTextColor(Color.parseColor(if (i == index) "#FFD54F" else "#C0DBEE"))
            tab.typeface = if (i == index) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
            tab.setBackgroundColor(if (i == index) Color.parseColor("#14FFFFFF") else Color.TRANSPARENT)
        }
        schedulePage.visibility = if (index == 0) View.VISIBLE else View.GONE
        scorePage.visibility = if (index == 1) View.VISIBLE else View.GONE
        hygienePage.visibility = if (index == 2) View.VISIBLE else View.GONE
        lastSnap?.let { applySnapshot(it) }
    }

    // ---------------- 登录 ----------------
    private fun buildLoginPage(): ScrollView {
        val scroll = ScrollView(this)
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(24))
        }
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
            background = rounded("#FFFFFF", dp(14))
        }
        card.addView(tv("家长登录", 19, "#1B5E8C", true))
        card.addView(tv(
            "用班主任发的密钥登录：输入班级 ID → 选择自己的孩子 → 输入密钥。\n" +
                    "每个密钥只能登录一台设备，换手机请联系班主任解绑。", 12, "#707080"))
        inClass = edit("班级 ID，例如 7K2M9Q")
        card.addView(label("班级 ID"))
        card.addView(inClass)
        card.addView(Button(this).apply {
            text = "读取学生名单"
            isAllCaps = false
            setOnClickListener { loadStudents() }
        })
        card.addView(label("学生"))
        studentSpinner = Spinner(this)
        card.addView(studentSpinner)
        card.addView(label("密钥"))
        inKey = edit("如：K7F2-9QMD")
        card.addView(inKey)
        lanToggle = CheckBox(this).apply {
            text = "用教室局域网直连（电脑需在同一 Wi-Fi）"
            textSize = 12f
            setTextColor(Color.parseColor("#707080"))
            setOnCheckedChangeListener { _, checked ->
                inLan.visibility = if (checked) View.VISIBLE else View.GONE
            }
        }
        card.addView(lanToggle)
        inLan = edit("http://192.168.1.10:8765")
        inLan.visibility = View.GONE
        inLan.inputType = InputType.TYPE_TEXT_VARIATION_URI
        card.addView(inLan)
        card.addView(Button(this).apply {
            text = "登录"
            isAllCaps = false
            setTextColor(Color.WHITE)
            background = rounded("#1B5E8C", dp(10))
            setOnClickListener { doLogin() }
        })
        loginMsg = tv("", 12, "#707080")
        loginMsg.setPadding(0, dp(8), 0, 0)
        card.addView(loginMsg)
        box.addView(card)
        scroll.addView(box)
        return scroll
    }

    private fun loadStudents() {
        val classId = inClass.text.toString().trim()
        if (classId.isBlank()) {
            setLoginMsg("请先输入班级 ID")
            return
        }
        val lan = lanToggle.isChecked
        val lanBase = inLan.text.toString().trim()
        if (lan && lanBase.isBlank()) {
            setLoginMsg("请填写电脑地址，如 http://192.168.1.10:8765")
            return
        }
        setLoginMsg("正在读取名单…")
        Thread({
            try {
                val arr = if (lan) ParentApi.lanStudents(this, classId, lanBase)
                else ParentApi.lookup(this, classId).optJSONArray("students") ?: JSONArray()
                ui.post {
                    students = arr
                    val names = (0 until arr.length()).map { i ->
                        val o = arr.optJSONObject(i)
                        (o?.optString("name") ?: "") + "（" + (o?.optString("sid") ?: "") + "）"
                    }
                    studentSpinner.adapter = ArrayAdapter(
                        this, android.R.layout.simple_spinner_dropdown_item,
                        if (names.isEmpty()) listOf("这个班还没有学生名单") else names,
                    )
                    setLoginMsg(if (names.isEmpty()) "班级里还没有学生名单，请让班主任先同步" else "已读取 ${names.size} 名学生")
                }
            } catch (e: Exception) {
                ui.post { setLoginMsg("读取失败：${e.message ?: "网络异常"}") }
            }
        }, "parent-students").apply { isDaemon = true; start() }
    }

    private fun doLogin() {
        val classId = inClass.text.toString().trim()
        val key = inKey.text.toString().trim()
        val lan = lanToggle.isChecked
        val lanBase = inLan.text.toString().trim()
        if (classId.isBlank()) { setLoginMsg("请输入班级 ID"); return }
        if (key.isBlank()) { setLoginMsg("请输入密钥"); return }
        if (students.length() == 0) { setLoginMsg("请先读取名单并选择学生"); return }
        val index = studentSpinner.selectedItemPosition.coerceIn(0, students.length() - 1)
        val student = students.optJSONObject(index) ?: return
        val sid = student.optString("sid")
        if (sid.isBlank()) { setLoginMsg("请选择学生"); return }
        if (lan && lanBase.isBlank()) { setLoginMsg("请填写电脑地址"); return }
        setLoginMsg("正在登录…")
        Thread({
            try {
                if (lan) {
                    val res = ParentApi.loginLan(this, classId, sid, key, lanBase)
                    ui.post {
                        ParentStore.put(this, "mode", "lan")
                        ParentStore.put(this, "lan_base", lanBase)
                        ParentStore.put(this, "token", res.optString("token"))
                        applyLogin(res, classId, sid, lan = true)
                    }
                } else {
                    val res = ParentApi.loginCloud(this, classId, sid, key)
                    ui.post {
                        ParentStore.put(this, "mode", "cloud")
                        ParentStore.put(this, "device_id", res.optString("deviceId"))
                        ParentStore.put(this, "secret", res.optString("secret"))
                        ParentStore.put(this, "pc_id", res.optString("pcId"))
                        ParentStore.put(this, "pc_pub", res.optString("pcPub"))
                        applyLogin(res, classId, sid, lan = false)
                    }
                }
            } catch (e: ParentHttpError) {
                ui.post {
                    setLoginMsg(
                        if (e.code == 409) "这个密钥已经绑定了另一台设备，请联系班主任解绑"
                        else "登录失败：${e.message}"
                    )
                }
            } catch (e: Exception) {
                ui.post { setLoginMsg("登录失败：${e.message ?: "网络异常"}") }
            }
        }, "parent-login").apply { isDaemon = true; start() }
    }

    private fun applyLogin(res: JSONObject, classId: String, sid: String, lan: Boolean) {
        ParentStore.put(this, "class_id", res.optString("classId").ifBlank { classId })
        ParentStore.put(this, "class_name", res.optString("className"))
        ParentStore.put(this, "sid", sid)
        ParentStore.put(this, "student_name", res.optString("studentName"))
        if (!lan) ParentStore.put(this, "mode", "cloud")
        inKey.setText("")
        enterMain()
    }

    private fun enterMain() {
        classLabel.text = "· " + (ParentStore.className(this).ifBlank { ParentStore.classId(this) })
        loginPage.visibility = View.GONE
        topBar.visibility = View.VISIBLE
        tabsRow.visibility = View.VISIBLE
        selectTab(currentTab)
        startPolling()
        refreshNow()
    }

    private fun showLogin() {
        loginPage.visibility = View.VISIBLE
        schedulePage.visibility = View.GONE
        scorePage.visibility = View.GONE
        hygienePage.visibility = View.GONE
        topBar.visibility = View.VISIBLE
        tabsRow.visibility = View.GONE
        inClass.setText(ParentStore.classId(this))
        val base = ParentStore.lanBase(this)
        if (base.isNotBlank()) {
            inLan.setText(base)
            lanToggle.isChecked = ParentStore.mode(this) == "lan"
            inLan.visibility = if (lanToggle.isChecked) View.VISIBLE else View.GONE
        }
    }

    private fun logout() {
        polling = false
        thread = null
        stopStream()
        ParentStore.clearSession(this)
        lastSnap = null
        showLogin()
        updateStatus("请输入班级 ID 与密钥登录", false)
    }

    private fun refreshNow() {
        if (!ParentStore.loggedIn(this)) return
        if (!polling) startPolling()
    }

    private fun startPolling() {
        if (polling) return
        polling = true
        thread = Thread({
            while (polling) {
                var ok = true
                try {
                    val res = ParentApi.snapshot(this, lastSnapAt, lastSnapEtag)
                    if (res.unchanged) {
                        lastSnapAt = res.updatedAt
                        lastSnapEtag = res.etag
                        if (lastError != "waiting") {
                            lastError = ""
                            ui.post {
                                if (polling) updateStatus(
                                    "已是最新 · " + ParentStore.className(this), true
                                )
                            }
                        }
                    } else {
                        val snap = res.payload
                        if (snap != null) {
                            lastSnapAt = res.updatedAt
                            lastSnapEtag = res.etag
                            lastError = ""
                            ui.post {
                                if (polling) {
                                    lastSnap = snap
                                    applySnapshot(snap)
                                    updateStatus("已更新 · " + (snap.optString("class_name")
                                        .ifBlank { ParentStore.className(this) }) +
                                            " · " + if (ParentStore.mode(this) == "lan") "局域网" else "云端", true)
                                }
                            }
                        } else if (lastError != "waiting") {
                            lastError = "waiting"
                            ui.post { updateStatus("等待电脑上传数据…", false) }
                        }
                    }
                } catch (e: ParentHttpError) {
                    ok = false
                    ui.post {
                        if (e.code == 401) {
                            updateStatus("登录已失效，请重新登录", false)
                            logout()
                        } else {
                            updateStatus("连接失败：${e.message}", false)
                        }
                    }
                    if (e.code == 401) break
                } catch (e: Exception) {
                    ok = false
                    val msg = e.message ?: "网络异常"
                    if (msg != lastError) {
                        lastError = msg
                        ui.post { updateStatus("网络异常，稍后自动重试", false) }
                    }
                }
                // 正常 10 秒一轮（推送在线时只留 30 秒兜底）；连续失败按 10s→20s→40s 退避，最多 60 秒
                errorStreak = if (ok) 0 else (errorStreak + 1).coerceAtMost(3)
                val gap = when {
                    !ok -> (10_000L shl errorStreak).coerceAtMost(60_000L)
                    streamOnline -> 30_000L
                    else -> 10_000L
                }
                try { Thread.sleep(gap) } catch (_: InterruptedException) { if (!polling) break }
            }
        }, "parent-poll").apply { isDaemon = true; start() }
        startStream()
    }

    // ---------------- 快照推送 ----------------
    private fun startStream() {
        stopStream()
        val gen = streamGen
        streamThread = Thread({ streamLoop(gen) }, "parent-stream").apply {
            isDaemon = true
            start()
        }
    }

    /** 断线按 1s→2s→…→15s 退避重连，重连时带 since 补拉，断线期间的变化不会丢。 */
    private fun streamLoop(gen: Int) {
        var backoff = 1000L
        while (polling && gen == streamGen) {
            val url = ParentApi.streamUrl(this)
            if (url == null || ParentStore.deviceId(this).isBlank()) {
                if (!sleepQuiet(3000, gen)) return
                continue
            }
            var conn: java.net.HttpURLConnection? = null
            var online = false
            try {
                val query = if (lastSnapAt > 0L) "?since=$lastSnapAt" else ""
                conn = (java.net.URL(url + query).openConnection() as java.net.HttpURLConnection)
                streamConn = conn
                conn.requestMethod = "GET"
                conn.connectTimeout = 6000
                // 服务端 20 秒一次心跳，120 秒都没数据说明连接已死
                conn.readTimeout = 120_000
                conn.setRequestProperty("X-Device-Id", ParentStore.deviceId(this))
                conn.setRequestProperty("Authorization", "Bearer " + ParentStore.secret(this))
                conn.setRequestProperty("Accept", "text/event-stream")
                if (conn.responseCode !in 200..299) {
                    // 未授权等：交给轮询线程提示，过一会儿再试
                    if (!sleepQuiet(15_000, gen)) return
                    continue
                }
                online = true
                streamOnline = true
                backoff = 1000L
                val reader = conn.inputStream.bufferedReader()
                val data = StringBuilder()
                while (polling && gen == streamGen) {
                    val line = reader.readLine() ?: break
                    if (line.isEmpty()) {
                        if (data.isNotEmpty()) {
                            onStreamEvent(data.toString())
                            data.setLength(0)
                        }
                    } else if (line.startsWith("data:")) {
                        data.append(line.substring(5).trim())
                    }
                }
            } catch (_: Exception) {
                // 断线：下面统一退避重连
            } finally {
                try { conn?.disconnect() } catch (_: Exception) {}
                streamConn = null
                streamOnline = false
            }
            if (!polling || gen != streamGen) return
            val wait = if (online) 500L else backoff
            if (!sleepQuiet(wait + (0..800).random(), gen)) return
            if (!online) backoff = (backoff * 2).coerceAtMost(15_000L)
        }
    }

    private fun onStreamEvent(text: String) {
        val msg = try { JSONObject(text) } catch (_: Exception) { return }
        if (msg.optBoolean("hello")) return
        val phoneId = msg.optString("phoneId")
        if (phoneId.isNotEmpty() && phoneId != ParentStore.deviceId(this)) return
        val at = msg.optLong("updatedAt", 0L)
        // 版本号不比本地新就不用跑一轮
        if (at > 0L && at <= lastSnapAt) return
        thread?.interrupt()
    }

    private fun stopStream() {
        streamGen++
        streamThread?.interrupt()
        streamThread = null
        try { streamConn?.disconnect() } catch (_: Exception) {}
        streamConn = null
        streamOnline = false
    }

    private fun sleepQuiet(ms: Long, gen: Int): Boolean {
        return try {
            Thread.sleep(ms)
            polling && gen == streamGen
        } catch (_: InterruptedException) {
            polling && gen == streamGen
        }
    }

    private fun updateStatus(text: String, ok: Boolean) {
        statusLabel.text = text
        statusLabel.setTextColor(Color.parseColor(if (ok) "#B9F6CA" else "#FFE0B2"))
    }

    // ---------------- 渲染 ----------------
    private fun applySnapshot(snap: JSONObject) {
        val student = snap.optJSONObject("student") ?: JSONObject()
        val name = student.optString("name").ifBlank { ParentStore.studentName(this) }
        classLabel.text = "· " + snap.optString("class_name").ifBlank { ParentStore.className(this) }
        schedulePage.removeAllViews()
        schedulePage.addView(scheduleView(snap, student))
        scorePage.removeAllViews()
        scorePage.addView(scoreView(snap, student, name))
        hygienePage.removeAllViews()
        hygienePage.addView(hygieneView(snap, student, name))
    }

    private fun pageBox(): LinearLayout =
        LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(12), dp(12), dp(24))
        }

    private fun card(): LinearLayout =
        LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(14), dp(14), dp(14))
            background = rounded("#FFFFFF", dp(14))
        }

    private fun hero(name: String, group: String, extra: String): LinearLayout {
        val hero = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
            background = rounded("#1B5E8C", dp(16))
        }
        hero.addView(tv(group.ifBlank { "暂未分组" }, 12, "#B9DCEB"))
        hero.addView(tv(name.ifBlank { "我的孩子" }, 24, "#FFFFFF", true))
        if (extra.isNotBlank()) hero.addView(tv(extra, 12, "#CDE7F2"))
        return hero
    }

    private fun stateLine(snap: JSONObject): String {
        val state = snap.optJSONObject("state") ?: JSONObject()
        val next = state.optString("next_subject").ifBlank { state.optString("next_name") }
        val beforeLine = when {
            state.optBoolean("is_prebell") -> "预备铃中 · 下一节 $next"
            state.optBoolean("is_counting") -> "倒计时 ${state.optInt("seconds_to_prebell", 0).coerceAtLeast(0)} 秒 · 下一节 $next"
            else -> "上课前 · 下一节 $next"
        }
        return when (state.optString("state")) {
            "in_class" -> "正在上课 · " + state.optString("current_name") + " " +
                    state.optString("current_subject")
            "before_class" -> beforeLine
            "between_class" -> if (state.optBoolean("is_prebell") || state.optBoolean("is_counting")) beforeLine else "课间 · 下一节 $next"
            "after_school" -> "已放学"
            "weekend" -> "周末"
            "disabled" -> "暂停提醒"
            else -> "等待电脑端数据…"
        }
    }

    private fun scheduleView(snap: JSONObject, student: JSONObject): LinearLayout {
        val box = pageBox()
        val group = student.optString("group")
        val rank = student.optInt("group_rank", 0)
        val total = student.optInt("total", 0)
        box.addView(hero(student.optString("name"), group,
            (if (group.isNotBlank()) group + " · 小组第 " + rank + " 名" else "") +
                    " · 小组积分 " + if (total > 0) "+$total" else "$total"))

        if (currentTab == 0) {
            val card = card()
            card.addView(tv("本周课程表", 17, "#1B5E8C", true))
            card.addView(tv(stateLine(snap), 12, "#2E7D32"))
            card.addView(tv("点顶部状态可手动刷新", 11, "#909090"))
            box.addView(card)

            val grid = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(6), dp(6), dp(6), dp(6))
                background = rounded("#FFFFFF", dp(14))
            }
            val cells = HashMap<String, JSONObject>()
            listOf("schedule", "extra_schedule").forEach { key ->
                val arr = snap.optJSONArray(key) ?: JSONArray()
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    cells[o.optInt("day_index").toString() + "-" + o.optInt("period_id")] = o
                }
            }
            val periods = mutableListOf<JSONObject>()
            val main = snap.optJSONArray("periods") ?: JSONArray()
            for (i in 0 until main.length()) main.optJSONObject(i)?.let { periods.add(it) }
            val extra = snap.optJSONArray("extra_slots") ?: JSONArray()
            for (i in 0 until extra.length()) extra.optJSONObject(i)?.let { periods.add(it) }

            grid.addView(tableRow(null, true))
            periods.forEach { period ->
                grid.addView(tableRow(period, false) { day ->
                    val cell = cells["$day-${period.optInt("id")}"]
                    val subject = cell?.optString("subject").orEmpty()
                        .ifBlank { if (period.optString("name") == "午间小练")
                            (if (day == 2) "英语小练" else "数学小练") else period.optString("name") }
                    val state = snap.optJSONObject("state") ?: JSONObject()
                    val isNow = state.optString("state") == "in_class" &&
                            state.optInt("current_period", -1) == period.optInt("id") &&
                            dayOfWeek() - 1 == day
                    cellView(subject, cell?.optString("classroom").orEmpty(), isNow,
                        period.optString("name") != "课间" && period.optInt("id") >= 100)
                })
            }
            box.addView(grid)
        }
        return box
    }

    private fun tableRow(period: JSONObject?, header: Boolean, body: (Int) -> View = { View(this) }): LinearLayout {
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        if (header) {
            row.addView(cellView("节次", "", false, false, "#1B5E8C", "#FFFFFF"), weight(58))
            DAYS.forEach { day ->
                row.addView(cellView(day, "", false, false, "#1B5E8C", "#FFFFFF"), weight(1f))
            }
            return row
        }
        val p = period ?: return row
        row.addView(cellView(
            p.optString("name") + "\n" + p.optString("start") + "-" + p.optString("end"),
            "", false, false, "#ECEFF1", "#1B5E8C",
        ), weight(58))
        for (day in 0 until 5) {
            row.addView(body(day), weight(1f))
        }
        return row
    }

    private fun weight(widthDp: Int): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(dp(widthDp), ViewGroup.LayoutParams.WRAP_CONTENT)

    private fun weight(ratio: Float): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, ratio)

    private fun cellView(
        text: String, sub: String, now: Boolean, extra: Boolean,
        bg: String = "", fg: String = "",
    ): TextView {
        val view = TextView(this)
        view.text = if (sub.isBlank()) text else "$text\n$sub"
        view.gravity = Gravity.CENTER
        view.setTextColor(Color.parseColor(
            fg.ifBlank { if (text.isBlank() || text == "—") "#BDBDBD" else "#1A1A2E" }))
        view.textSize = 12f
        view.setTypeface(
            null,
            if (text.isBlank() || bg.isNotBlank()) Typeface.NORMAL else Typeface.BOLD,
        )
        view.setPadding(dp(2), dp(8), dp(2), dp(8))
        val background = when {
            bg.isNotBlank() -> bg
            now -> "#C8E6C9"
            extra -> "#FFF3E0"
            else -> SUBJECT_COLORS[text] ?: "#F7F9FC"
        }
        view.background = rounded(background, dp(6))
        val params = LinearLayout.LayoutParams(
            if (bg.isNotBlank()) ViewGroup.LayoutParams.WRAP_CONTENT else 0,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            if (bg.isNotBlank()) 0f else 1f,
        )
        params.setMargins(dp(1), dp(1), dp(1), dp(1))
        view.layoutParams = params
        return view
    }

    private fun scoreView(snap: JSONObject, student: JSONObject, name: String): LinearLayout {
        val box = pageBox()
        val group = student.optString("group")
        val rank = student.optInt("group_rank", 0)
        val total = student.optInt("total", 0)
        box.addView(hero(name, group,
            (if (group.isNotBlank()) "小组排名第 $rank 名" else "") + " · 我的积分 " +
                    if (total > 0) "+$total" else "$total"))

        val groups = snap.optJSONArray("groups") ?: JSONArray()
        val chart = card()
        chart.addView(tv("📊 小组积分排行", 14, "#1A1A2E", true))
        var maxAbs = 1
        for (i in 0 until groups.length()) {
            maxAbs = max(maxAbs, abs(groups.optJSONObject(i)?.optInt("total", 0) ?: 0))
        }
        for (i in 0 until groups.length()) {
            val g = groups.optJSONObject(i) ?: continue
            chart.addView(barRow(g.optString("name"), g.optInt("total", 0), maxAbs,
                g.optString("name") == group, false))
        }
        if (groups.length() == 0) chart.addView(tv("等待电脑端数据…", 12, "#707080"))
        box.addView(chart)

        val own = snap.optJSONObject("group")
        if (own != null) {
            val card = card()
            card.addView(tv(
                medal(own.optInt("rank")) + " " + own.optString("name") +
                        " · 组长 " + own.optString("leader"), 16, "#1B5E8C", true))
            card.addView(tv(
                "小组积分 " + if (own.optInt("total") >= 0) "+" + own.optInt("total")
                else own.optInt("total").toString(), 13, "#1A1A2E"))
            val members = own.optJSONArray("members") ?: JSONArray()
            if (members.length() > 0) {
                val names = (0 until members.length()).map { i ->
                    val m = members.optJSONObject(i)
                    (m?.optString("name") ?: "") + if (m?.optBoolean("leader") == true) "（组长）" else ""
                }
                card.addView(tv("成员：" + names.joinToString("、"), 12, "#707080"))
            }
            box.addView(card)

            val records = own.optJSONArray("records") ?: JSONArray()
            box.addView(recordsCard("小组积分记录", records, true))
        }
        return box
    }

    private fun hygieneView(snap: JSONObject, student: JSONObject, name: String): LinearLayout {
        val box = pageBox()
        val group = student.optString("group")
        box.addView(hero(name, group, "卫生情况"))
        val hygiene = snap.optJSONObject("hygiene") ?: JSONObject()
        val card = card()
        card.addView(tv("本组卫生扣分", 14, "#1A1A2E", true))
        card.addView(tv(
            "记录 " + hygiene.optInt("total_records") + " 条 · 累计扣分 " +
                    hygiene.optInt("total_deduct"), 13, "#C62828"))
        box.addView(card)

        val byGroup = hygiene.optJSONArray("by_group") ?: JSONArray()
        if (byGroup.length() > 0) {
            val chart = card()
            chart.addView(tv("📊 小组扣分排行（越多越差）", 14, "#1A1A2E", true))
            var maxAbs = 1
            for (i in 0 until byGroup.length()) {
                maxAbs = max(maxAbs, byGroup.optJSONArray(i)?.optInt(1, 0) ?: 0)
            }
            for (i in 0 until byGroup.length()) {
                val pair = byGroup.optJSONArray(i) ?: continue
                chart.addView(barRow(pair.optString(0), pair.optInt(1), maxAbs,
                    pair.optString(0) == group, true))
            }
            box.addView(chart)
        }
        box.addView(recordsCard("本组扣分记录", hygiene.optJSONArray("records") ?: JSONArray(), false))
        return box
    }

    private fun barRow(label: String, value: Int, maxAbs: Int, mine: Boolean, negative: Boolean): LinearLayout {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(5), 0, dp(5))
        }
        val name = tv(label, 12, if (mine) "#1B5E8C" else "#546E7A", mine)
        row.addView(name, LinearLayout.LayoutParams(dp(70), ViewGroup.LayoutParams.WRAP_CONTENT))
        val percent = if (maxAbs == 0) 0 else (abs(value) * 100 / maxAbs)
        val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = percent
            progressTintList = ColorStateList.valueOf(Color.parseColor(
                if (negative || value < 0) "#C62828" else "#2E7D32"))
        }
        row.addView(bar, LinearLayout.LayoutParams(0, dp(12), 1f))
        val text = if (negative) "-$value" else if (value >= 0) "+$value" else "$value"
        row.addView(tv(text, 12, if (negative || value < 0) "#C62828" else "#2E7D32", true))
        return row
    }

    private fun recordsCard(titleText: String, records: JSONArray, score: Boolean): LinearLayout {
        val card = card()
        card.addView(tv(titleText, 14, "#1A1A2E", true))
        if (records.length() == 0) {
            card.addView(tv("还没有记录", 12, "#707080"))
            return card
        }
        for (i in 0 until minOf(records.length(), 20)) {
            val r = records.optJSONObject(i) ?: continue
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(4), 0, dp(4))
            }
            row.addView(tv(r.optString("time"), 10, "#909090"))
            val who = if (score) r.optString("member") + " · " else ""
            row.addView(tv(who + r.optString("reason"), 12, "#1A1A2E"),
                LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            val delta = r.optInt("delta", r.optInt("score", 0))
            val value = if (score) delta else -abs(delta)
            row.addView(tv(
                if (value >= 0) "+$value" else "$value", 12,
                if (value >= 0) "#2E7D32" else "#C62828", true))
            card.addView(row)
        }
        return card
    }

    private fun medal(rank: Int): String = when (rank) {
        1 -> "🥇"
        2 -> "🥈"
        3 -> "🥉"
        else -> "$rank."
    }

    private fun dayOfWeek(): Int {
        val cal = java.util.Calendar.getInstance()
        val day = cal.get(java.util.Calendar.DAY_OF_WEEK)
        return if (day == 1) 7 else day - 1
    }

    // ---------------- 小工具 ----------------
    private fun label(text: String): TextView =
        tv(text, 12, "#707080").apply { setPadding(0, dp(12), 0, dp(2)) }

    private fun edit(hintText: String): EditText =
        EditText(this).apply {
            hint = hintText
            setSingleLine()
            textSize = 14f
            setTextColor(Color.parseColor("#1A1A2E"))
        }

    private fun tv(text: String, size: Int, color: String, bold: Boolean = false): TextView =
        TextView(this).apply {
            this.text = text
            textSize = size.toFloat()
            setTextColor(Color.parseColor(color))
            if (bold) typeface = Typeface.DEFAULT_BOLD
        }

    private fun tvButton(text: String, color: String, onClick: () -> Unit): TextView =
        tv(text, 13, color).apply {
            setPadding(dp(8), dp(4), dp(8), dp(4))
            setOnClickListener { onClick() }
        }

    private fun rounded(color: String, radius: Int): GradientDrawable =
        GradientDrawable().apply {
            setColor(Color.parseColor(color))
            cornerRadius = radius.toFloat()
        }

    private fun setLoginMsg(text: String) {
        if (::loginMsg.isInitialized) loginMsg.text = text
    }

    private fun dp(value: Int): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value.toFloat(),
            resources.displayMetrics).toInt()
}
